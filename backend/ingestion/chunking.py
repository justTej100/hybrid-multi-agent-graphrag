from __future__ import annotations

import re

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ingestion.tokens import estimate_tokens
from maths import SPAN, missing

# The embedding model reads 512 tokens, two of them its own. The gap is for the estimate being off.
MAX_CHUNK_TOKENS = 480
OVERLAP_TOKENS = 60

_TABLE = re.compile(r'^\|.*\|\n\|(?: --- \|)+(?:\n\|.*\|)*', re.MULTILINE)
# Stand-ins come from here, a range no book uses. One stand-in is one character, which no splitter can cut.
_FIRST = 0x100000


def _table_parts(table: str, chunk_size: int) -> list[str]:
    """The table in pieces that fit a chunk. Each piece repeats the header, so it can be read by itself."""

    def fits(text: str) -> bool:
        return len(text) <= chunk_size and estimate_tokens(text) <= MAX_CHUNK_TOKENS

    if fits(table):
        return [table]
    first, rule, *rows = table.split('\n')
    header = f'{first}\n{rule}'
    parts, current = [], header
    for row in rows:
        if current != header and not fits(f'{current}\n{row}'):
            parts.append(current)
            current = header
        current += f'\n{row}'
    parts.append(current)
    return parts if all(fits(part) for part in parts) else []


def _split(text: str, page_number: int, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Overlapping pieces of a page. An equation is never cut, and neither is a table that fits in one piece."""
    whole: list[str] = []

    def stand_in(piece: str) -> str:
        whole.append(piece)
        return chr(_FIRST + len(whole) - 1)

    def table(match: re.Match[str]) -> str:
        parts = _table_parts(match.group(), chunk_size)
        return '\n'.join(map(stand_in, parts)) if parts else match.group()

    def formula(match: re.Match[str]) -> str:
        fits = len(match.group()) <= chunk_size and estimate_tokens(match.group()) <= MAX_CHUNK_TOKENS
        return stand_in(match.group()) if fits else missing(page_number)

    if not any(ord(char) >= _FIRST for char in text):
        text = SPAN.sub(formula, _TABLE.sub(table, text))

    def restore(piece: str) -> str:
        return ''.join(whole[ord(char) - _FIRST] if ord(char) >= _FIRST and whole else char for char in piece)

    # Prose of this size fits the embedding model. Code, tables and formulas can
    # need more tokens than it reads, so those chunks are split again.
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size, chunk_overlap=chunk_overlap, length_function=lambda piece: len(restore(piece))
    )
    dense = RecursiveCharacterTextSplitter(
        chunk_size=MAX_CHUNK_TOKENS,
        chunk_overlap=OVERLAP_TOKENS,
        length_function=lambda piece: estimate_tokens(restore(piece)),
    )
    return [
        restore(part)
        for chunk in splitter.split_text(text)
        for part in (dense.split_text(chunk) if estimate_tokens(restore(chunk)) > MAX_CHUNK_TOKENS else [chunk])
    ]


def chunk_pages(pages: list[dict], chunk_size: int = 1200, chunk_overlap: int = 200) -> list[dict]:
    """Split each page into overlapping chunks. The same page always gives the same chunk ids."""
    return [
        {
            'chunk_id': f"{page['document_id']}_p{page['page_number']}_c{index}",
            'document_id': page['document_id'],
            'page_number': page['page_number'],
            'content': content,
        }
        for page in pages
        for index, content in enumerate(_split(page['text'], page['page_number'], chunk_size, chunk_overlap))
    ]
