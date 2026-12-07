"""Question files: what is asked, and which book pages answer it.

File format (JSON):

    {"questions": [
      {
        "id": "q001",
        "question": "Why does ridge regression shrink coefficients but never to exactly zero?",
        "type": "single-fact",                      # single-fact | cross-chapter | cross-book | unanswerable
        "hops": 1,                                  # facts that must be combined; optional
        "gold": [{"book": "ESL", "pages": [64, 65]}],
        "reviewed": true,
        "notes": ""
      }
    ]}

`book` is a document id or a title (case-insensitive; a unique fragment is enough).
Pages are the PDF page numbers the app stores and cites.
`hops` defaults to 1 for single-fact and 2 for the cross types. Set it when a
cross-chapter question can be answered from either place, or needs three facts.
An unanswerable question has no `gold`: the right answer is that the books do
not cover it. Only `python -m evaluation answers` uses those.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

UNANSWERABLE = 'unanswerable'
TYPES = ('single-fact', 'cross-chapter', 'cross-book', UNANSWERABLE)


class DatasetError(ValueError):
    """The question file is malformed or refers to a book that is not in the library."""


@dataclass
class GoldRef:
    book: str
    pages: list[int]


@dataclass
class Question:
    id: str
    question: str
    type: str
    gold: list[GoldRef]
    reviewed: bool = False
    notes: str = ''
    source: dict = field(default_factory=dict)
    hops: int = 0  # facts to combine; follows from the type when not given, and stays 0 when unanswerable

    def __post_init__(self) -> None:
        if not self.hops and self.answerable:
            self.hops = 1 if self.type == 'single-fact' else 2

    @property
    def answerable(self) -> bool:
        return self.type != UNANSWERABLE

    @property
    def hop_group(self) -> str:
        return 'multi-hop' if self.hops > 1 else 'single-hop'

    def to_dict(self) -> dict:
        data = asdict(self)
        if not data['source']:
            data.pop('source')
        return data


def _parse_question(raw: dict, index: int) -> Question:
    where = f'question #{index + 1}'
    if not isinstance(raw, dict):
        raise DatasetError(f'{where} must be an object.')
    qid = str(raw.get('id') or '').strip()
    if not qid:
        raise DatasetError(f'{where} has no "id".')
    where = f'question {qid!r}'
    text = str(raw.get('question') or '').strip()
    if not text:
        raise DatasetError(f'{where} has no "question" text.')
    qtype = str(raw.get('type') or '').strip()
    if qtype not in TYPES:
        raise DatasetError(f'{where} has type {qtype!r}; use one of {", ".join(TYPES)}.')

    gold: list[GoldRef] = []
    for ref in raw.get('gold') or []:
        book = str(ref.get('book') or '').strip()
        pages = ref.get('pages')
        if not book or not isinstance(pages, list) or not pages:
            raise DatasetError(f'{where} has a gold entry without "book" and a non-empty "pages" list.')
        try:
            page_numbers = sorted({int(page) for page in pages})
        except (TypeError, ValueError):
            raise DatasetError(f'{where} has a non-numeric page in gold.') from None
        if any(page < 1 for page in page_numbers):
            raise DatasetError(f'{where} has a page below 1; pages start at 1.')
        gold.append(GoldRef(book, page_numbers))
    if qtype == UNANSWERABLE:
        if gold or raw.get('hops'):
            raise DatasetError(f'{where} is unanswerable, so it cannot have "gold" pages or "hops".')
    elif not gold:
        raise DatasetError(f'{where} has no "gold" pages.')
    if qtype == 'cross-book' and len({ref.book.lower() for ref in gold}) < 2:
        raise DatasetError(f'{where} is cross-book but its gold names only one book.')

    hops = raw.get('hops') or 0
    if not isinstance(hops, int) or isinstance(hops, bool) or hops < 0:
        raise DatasetError(f'{where} needs a whole number for "hops".')

    return Question(
        id=qid,
        question=text,
        type=qtype,
        gold=gold,
        reviewed=bool(raw.get('reviewed', False)),
        notes=str(raw.get('notes') or ''),
        source=raw.get('source') if isinstance(raw.get('source'), dict) else {},
        hops=hops,
    )


def load_questions(path: str | Path) -> list[Question]:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise DatasetError(f'No question file at {path}.') from None
    except json.JSONDecodeError as exc:
        raise DatasetError(f'{path} is not valid JSON: {exc}') from None
    items = data.get('questions') if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise DatasetError(f'{path} must hold a list of questions or {{"questions": [...]}}.')
    questions = [_parse_question(item, index) for index, item in enumerate(items)]
    seen: set[str] = set()
    for question in questions:
        if question.id in seen:
            raise DatasetError(f'Duplicate question id {question.id!r}.')
        seen.add(question.id)
    return questions


def save_questions(path: str | Path, questions: list[Question]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {'questions': [question.to_dict() for question in questions]}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def resolve_book(book: str, documents: list[dict]) -> str:
    """Map a gold `book` (id or title) to a document id."""
    wanted = book.strip().lower()
    for document in documents:
        if str(document['id']).lower() == wanted:
            return str(document['id'])
    exact = [d for d in documents if str(d.get('title') or '').strip().lower() == wanted]
    if len(exact) == 1:
        return str(exact[0]['id'])
    fragment = [d for d in documents if wanted in str(d.get('title') or '').lower()]
    if len(fragment) == 1:
        return str(fragment[0]['id'])
    titles = ', '.join(repr(d.get('title')) for d in documents) or 'none'
    if len(exact) > 1 or len(fragment) > 1:
        raise DatasetError(f'Book {book!r} matches more than one title. Library: {titles}.')
    raise DatasetError(f'Book {book!r} is not in the library. Library: {titles}.')


def resolve_gold(question: Question, documents: list[dict]) -> set[tuple[str, int]]:
    """Gold as a set of (document_id, page_number)."""
    gold: set[tuple[str, int]] = set()
    for ref in question.gold:
        document_id = resolve_book(ref.book, documents)
        gold.update((document_id, page) for page in ref.pages)
    return gold
