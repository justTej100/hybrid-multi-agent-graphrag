from __future__ import annotations

NOT_COVERED = "Your books don't cover this."
NOT_RELIABLE = {
    'quiz': 'No reliable questions could be made from your books. Try a narrower topic.',
    'flashcards': 'No reliable flashcards could be made from your books. Try a narrower topic.',
}

import re
from urllib.parse import quote

PAGE_CITATION_PATTERN = re.compile(r'\[p(\d+)\]')
BOOK_CITATION_PATTERN = re.compile(r'\[(b\d+)\s*p(\d+)\]', re.IGNORECASE)
LEGACY_CITATION_PATTERN = re.compile(r'\[p(\d+):s(\d+)\]')


def assign_book_labels(chunks: list[dict]) -> dict[str, str]:
    labels: dict[str, str] = {}
    seen: set[str] = set()
    for chunk in chunks or []:
        document_id = str(chunk.get('document_id') or '')
        if not document_id or document_id in seen:
            continue
        seen.add(document_id)
        labels[f'b{len(labels) + 1}'] = document_id
    return labels


def citation_tag(label: str | None, page: int) -> str:
    return f'[{label} p{page}]' if label else f'[p{page}]'


def strip_citation_tags(text: str) -> str:
    cleaned = LEGACY_CITATION_PATTERN.sub('', text or '')
    cleaned = BOOK_CITATION_PATTERN.sub('', cleaned)
    cleaned = PAGE_CITATION_PATTERN.sub('', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def is_citation_only(text: str, *, min_words: int = 18) -> bool:
    prose = strip_citation_tags(text)
    if not prose or prose.lower() in {'references:', 'references', 'refs:'}:
        return True
    return len(prose.split()) < min_words


def extract_citation_refs(text: str) -> list[tuple[str | None, int]]:
    found: list[tuple[int, str | None, int]] = []
    for match in BOOK_CITATION_PATTERN.finditer(text or ''):
        found.append((match.start(), match.group(1).lower(), int(match.group(2))))
    for pattern in (PAGE_CITATION_PATTERN, LEGACY_CITATION_PATTERN):
        for match in pattern.finditer(text or ''):
            found.append((match.start(), None, int(match.group(1))))
    refs: list[tuple[str | None, int]] = []
    seen: set[tuple[str | None, int]] = set()
    for _, label, page in sorted(found):
        if (label, page) not in seen:
            seen.add((label, page))
            refs.append((label, page))
    return refs


def parse_citation_tag(tag: str) -> tuple[str | None, int] | None:
    refs = extract_citation_refs(tag)
    return refs[0] if refs else None


def resolve_document_id(page: int, sources: list[dict], label: str | None = None) -> str | None:
    if label:
        for source in sources:
            if str(source.get('book_label') or '').lower() == label.lower():
                return source.get('document_id')
        return None
    for source in sources:
        try:
            if int(source.get('page_number', -1)) == page:
                return source.get('document_id')
        except (TypeError, ValueError):
            continue
    if sources:
        return sources[0].get('document_id')
    return None


def pdf_href(document_id: str, page: int) -> str:
    return f'/pdf/{quote(document_id, safe="")}?page={page}'


def says_not_covered(text: str) -> bool:
    opening = re.sub(r'[^a-z ]', '', text.replace('\u2019', "'").lower()).strip()
    return opening.startswith(re.sub(r'[^a-z ]', '', NOT_COVERED.lower()))
