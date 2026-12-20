from __future__ import annotations

import re

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ingestion.tokens import estimate_tokens
from maths import SPAN, missing

MAX_CHUNK_TOKENS = 480
OVERLAP_TOKENS = 60

_TABLE = re.compile(r'^\|.*\|\n\|(?: --- \|)+(?:\n\|.*\|)*', re.MULTILINE)
_FIRST = 0x100000
_STAND_IN = re.compile(f'[{chr(_FIRST)}-{chr(0x10FFFF)}]')


def _table_parts(table: str, chunk_size: int) -> list[str]:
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

    if not _STAND_IN.search(text):
        text = SPAN.sub(formula, _TABLE.sub(table, text))

    def restore(piece: str) -> str:
        return _STAND_IN.sub(lambda match: whole[ord(match[0]) - _FIRST], piece) if whole else piece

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
