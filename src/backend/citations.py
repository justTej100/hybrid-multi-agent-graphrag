"""Citation parsing and link generation for page-level citation tags.

Two forms exist. With one book in play a tag is `[p12]`. When excerpts come
from several books, a page number alone is ambiguous (page 42 exists in every
book), so each book gets a short label and the tag is `[b2 p42]`.

Used by ResponseAgent (to label excerpts), EvalAgent (to check citations),
the Gmail flashcard emails, and tests. Legacy [pN:sM] sentence tags are still
parsed for backward compatibility.
"""

from __future__ import annotations

import re
from urllib.parse import quote

# Primary formats: [p12] and [b2 p12]. Legacy [p12:s4] still parsed for old messages.
PAGE_CITATION_PATTERN = re.compile(r'\[p(\d+)\]')
BOOK_CITATION_PATTERN = re.compile(r'\[(b\d+)\s*p(\d+)\]', re.IGNORECASE)
LEGACY_CITATION_PATTERN = re.compile(r'\[p(\d+):s(\d+)\]')


def assign_book_labels(chunks: list[dict]) -> dict[str, str]:
    """Map 'b1', 'b2', ... to document ids in order of first appearance.

    Deterministic for a given chunk list, so the agent that writes the context
    and the agent that checks the answer arrive at the same labels.
    """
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
    """Remove page citation tags and collapse whitespace."""
    cleaned = LEGACY_CITATION_PATTERN.sub('', text or '')
    cleaned = BOOK_CITATION_PATTERN.sub('', cleaned)
    cleaned = PAGE_CITATION_PATTERN.sub('', cleaned)
    return re.sub(r'\s+', ' ', cleaned).strip()


def is_citation_only(text: str, *, min_words: int = 18) -> bool:
    """True when the model returned mostly citation tags with no real explanation."""
    prose = strip_citation_tags(text)
    if not prose or prose.lower() in {'references:', 'references', 'refs:'}:
        return True
    return len(prose.split()) < min_words


def extract_citation_refs(text: str) -> list[tuple[str | None, int]]:
    """Ordered unique (book label or None, page) pairs from every tag form."""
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


def extract_page_citations(text: str) -> list[int]:
    """Return ordered unique page numbers from every tag form."""
    pages: list[int] = []
    seen: set[int] = set()
    for _, page in extract_citation_refs(text):
        if page not in seen:
            seen.add(page)
            pages.append(page)
    return pages


def parse_citation_tag(tag: str) -> tuple[str | None, int] | None:
    """Parse one tag such as '[p3]', '[b2 p3]' or '[p3:s1]'."""
    refs = extract_citation_refs(tag)
    return refs[0] if refs else None


# Backward-compatible alias
def extract_citations(text: str) -> list[tuple[int, int]]:
    """Legacy API — returns (page, 0) pairs for page-only citations."""
    return [(page, 0) for page in extract_page_citations(text)]


def resolve_document_id(page: int, sources: list[dict], sentence: int = 0, label: str | None = None) -> str | None:
    """Pick the document a citation points to among the retrieved sources.

    With a book label the match is exact. Without one, a page found in a single
    book resolves to it; a page found in several books falls back to the first,
    which is why labelled tags exist.
    """
    del sentence  # page-level citations only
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
    """Build a viewer URL for one page."""
    return f'/pdf/{quote(document_id, safe="")}?page={page}'


def linkify_citations(text: str, sources: list[dict]) -> str:
    """Turn citation tags into markdown links to the PDF viewer."""
    if not text or not sources:
        return text

    def link(label: str | None, page: int, original: str) -> str:
        document_id = resolve_document_id(page, sources, label=label)
        if not document_id:
            return original
        return f'{citation_tag(label, page)}({pdf_href(document_id, page)})'

    text = LEGACY_CITATION_PATTERN.sub(lambda m: link(None, int(m.group(1)), m.group(0)), text)
    text = BOOK_CITATION_PATTERN.sub(lambda m: link(m.group(1).lower(), int(m.group(2)), m.group(0)), text)
    return PAGE_CITATION_PATTERN.sub(lambda m: link(None, int(m.group(1)), m.group(0)), text)


def citation_links(pages: list[int], sources: list[dict]) -> list[dict]:
    """Build structured page citation metadata for UI chips."""
    links: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for page in pages:
        document_id = resolve_document_id(page, sources)
        if not document_id:
            continue
        key = (document_id, page)
        if key in seen:
            continue
        seen.add(key)
        title = next((s.get('document_title') for s in sources if s.get('document_id') == document_id), 'Textbook')
        links.append(
            {
                'document_id': document_id,
                'document_title': title,
                'page': page,
                'label': f'{title} · p{page}',
                'href': pdf_href(document_id, page),
            }
        )
    return links
