"""Draft benchmark questions from your own books, and review them.

A question drafted from a passage already knows its gold page(s), so the slow
part left for you is checking the wording. Drafts are saved with
`reviewed: false` and are skipped by `run` until you approve them.

Caveat: a question written while looking at a passage tends to share its
vocabulary, which flatters keyword and embedding search. The prompts ask the
model to paraphrase, but rewording the questions yourself is better.
"""

from __future__ import annotations

import json
import random
import re
from typing import Callable

from evaluation.dataset import GoldRef, Question

SINGLE_PROMPT = """You are writing study questions for a statistics textbook.

Read the passage and write ONE question about the underlying concept that the passage explains.

Rules:
- Paraphrase. Do not reuse any run of four or more consecutive words from the passage.
- Do not mention "the passage", "the text", a page, a chapter, or an author.
- The question must be answerable from this passage.
- Ask about ideas (why, how, what is the difference), not about exact numbers or wording.

Passage:
{a}

Return only JSON: {{"question": "..."}}"""

PAIR_PROMPT = """You are writing study questions for statistics textbooks.

Below are two passages, A and B. Write ONE question whose full answer needs information from BOTH.

Rules:
- Paraphrase. Do not reuse any run of four or more consecutive words from either passage.
- Do not mention "passage", "text", pages, chapters, or authors.
- If the passages are not meaningfully connected, set "needs_both" to false.

Passage A:
{a}

Passage B:
{b}

Return only JSON: {{"question": "...", "needs_both": true}}"""


def _parse_json(text: str) -> dict:
    cleaned = re.sub(r'^```(?:json)?\s*|\s*```$', '', (text or '').strip(), flags=re.IGNORECASE).strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find('{'), cleaned.rfind('}')
        if start == -1 or end <= start:
            return {}
        try:
            data = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            return {}
    return data if isinstance(data, dict) else {}


def _usable(text: str, min_chars: int) -> bool:
    """Skip indexes, reference lists, and tables of numbers."""
    stripped = text.strip()
    if len(stripped) < min_chars:
        return False
    letters = sum(ch.isalpha() for ch in stripped)
    return letters / len(stripped) >= 0.6 and '....' not in stripped


async def _ask(llm, prompt: str) -> dict:
    from langchain_core.messages import HumanMessage

    reply = await llm.ainvoke([HumanMessage(content=prompt)])
    content = reply.content
    if isinstance(content, list):
        content = ' '.join(str(part.get('text', part)) if isinstance(part, dict) else str(part) for part in content)
    return _parse_json(str(content))


async def generate_questions(
    llm,
    *,
    per_type: dict[str, int],
    existing: list[Question],
    seed: int = 0,
    min_chars: int = 500,
    min_page_gap: int = 20,
    progress: Callable[[str], None] = lambda message: None,
) -> list[Question]:
    """Draft questions. `per_type` maps single-fact / cross-chapter / cross-book to a count."""
    from data.chunks import list_chunks
    from data.documents import list_documents
    from retrieval import search_chunks

    rng = random.Random(seed)
    documents = [d for d in await list_documents() if d.get('status') == 'ready']
    if not documents:
        raise RuntimeError('No ready books in the library. Upload and process at least one first.')
    titles = {str(d['id']): str(d.get('title') or d['id']) for d in documents}
    chunks_by_doc = {doc_id: [c for c in await list_chunks(doc_id) if _usable(c['text'], min_chars)] for doc_id in titles}
    chunks_by_doc = {doc_id: chunks for doc_id, chunks in chunks_by_doc.items() if chunks}
    if not chunks_by_doc:
        raise RuntimeError('No chunks long enough to write questions from.')

    taken = {question.question.lower() for question in existing}
    used_ids = {question.id for question in existing}
    drafts: list[Question] = []

    def new_id(prefix: str) -> str:
        number = 1
        while f'{prefix}-{number:03d}' in used_ids:
            number += 1
        used_ids.add(f'{prefix}-{number:03d}')
        return f'{prefix}-{number:03d}'

    def gold_from(chunks: list[dict]) -> list[GoldRef]:
        refs: dict[str, set[int]] = {}
        for chunk in chunks:
            refs.setdefault(titles[chunk['document_id']], set()).add(chunk['page_number'])
        return [GoldRef(book, sorted(pages)) for book, pages in refs.items()]

    def passage(chunk: dict) -> str:
        return chunk['text'].strip()[:1500]

    # ---------------------------------------------------------------- single-fact
    wanted = per_type.get('single-fact', 0)
    pool = [chunk for chunks in chunks_by_doc.values() for chunk in chunks]
    rng.shuffle(pool)
    for chunk in pool:
        if sum(1 for q in drafts if q.type == 'single-fact') >= wanted:
            break
        data = await _ask(llm, SINGLE_PROMPT.format(a=passage(chunk)))
        text = str(data.get('question') or '').strip()
        if not text or text.lower() in taken:
            continue
        taken.add(text.lower())
        drafts.append(
            Question(
                id=new_id('g-single'),
                question=text,
                type='single-fact',
                gold=gold_from([chunk]),
                reviewed=False,
                source={'passages': [passage(chunk)[:600]]},
            )
        )
        progress(f'single-fact: {text}')

    # ------------------------------------------------------- cross-chapter / book
    async def paired(kind: str) -> None:
        count_wanted = per_type.get(kind, 0)
        if not count_wanted:
            return
        starts = [chunk for chunks in chunks_by_doc.values() for chunk in chunks]
        rng.shuffle(starts)
        for first in starts:
            if sum(1 for q in drafts if q.type == kind) >= count_wanted:
                break
            if kind == 'cross-book':
                allowed = [doc_id for doc_id in chunks_by_doc if doc_id != first['document_id']]
            else:
                allowed = [first['document_id']]
            if not allowed:
                continue
            candidates = await search_chunks(first['text'][:800], allowed, limit=40)
            partner = None
            for candidate in candidates:
                if not _usable(candidate.get('text') or '', min_chars):
                    continue
                if kind == 'cross-chapter' and abs(int(candidate['page_number']) - first['page_number']) < min_page_gap:
                    continue
                partner = {
                    'chunk_id': candidate['chunk_id'],
                    'document_id': str(candidate['document_id']),
                    'page_number': int(candidate['page_number']),
                    'text': candidate.get('text') or '',
                }
                break
            if partner is None:
                continue
            data = await _ask(llm, PAIR_PROMPT.format(a=passage(first), b=passage(partner)))
            text = str(data.get('question') or '').strip()
            if not text or data.get('needs_both') is not True or text.lower() in taken:
                continue
            taken.add(text.lower())
            drafts.append(
                Question(
                    id=new_id(f'g-{kind.split("-")[1]}'),
                    question=text,
                    type=kind,
                    gold=gold_from([first, partner]),
                    reviewed=False,
                    source={'passages': [passage(first)[:600], passage(partner)[:600]]},
                )
            )
            progress(f'{kind}: {text}')

    await paired('cross-chapter')
    await paired('cross-book')
    return drafts


def review_questions(
    questions: list[Question],
    ask: Callable[[str], str] = input,
    show: Callable[[str], None] = print,
) -> tuple[list[Question], int]:
    """Walk through unreviewed drafts. Returns (questions, number approved).

    k = keep as is, e = edit the wording, d = delete, s = skip for now, q = stop.
    """
    approved = 0
    kept: list[Question] = []
    pending = [q for q in questions if not q.reviewed]
    for position, question in enumerate(questions):
        if question.reviewed:
            kept.append(question)
            continue
        index = pending.index(question) + 1
        show(f'\n[{index}/{len(pending)}] {question.id}  ({question.type})')
        show(f'Q: {question.question}')
        for ref in question.gold:
            show(f'   gold: {ref.book} pages {ref.pages}')
        for number, text in enumerate(question.source.get('passages', []), start=1):
            show(f'   passage {number}: {text[:300].strip()}...')
        while True:
            choice = ask('[k]eep  [e]dit  [d]elete  [s]kip  [q]uit > ').strip().lower()[:1]
            if choice in {'k', 'e', 'd', 's', 'q'}:
                break
        if choice == 'q':
            kept.extend(questions[position:])
            return kept, approved
        if choice == 'd':
            continue
        if choice == 'e':
            new_text = ask('New wording: ').strip()
            if new_text:
                question.question = new_text
            choice = 'k'
        if choice == 'k':
            question.reviewed = True
            approved += 1
        kept.append(question)
    return kept, approved
