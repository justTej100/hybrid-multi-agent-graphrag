from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable

FIRST_LINES = 2
LAST_LINES = 4
SHARE = 0.02
MIN_PAGES = 5

_ROMAN = r'[ivxlc]+'
_PAGE_NUMBER = re.compile(rf'^[|\s\-\u2013\u2014]*(?:\d{{1,4}}|{_ROMAN[:-1]}{{2,}})?[|\s\-\u2013\u2014]*$', re.IGNORECASE)
_ROMAN_BY_BAR = re.compile(rf'^{_ROMAN}(?=\s*\|)|(?<=\|)\s*{_ROMAN}$', re.IGNORECASE)

_HEADING = re.compile(
    r'^(?:chapter|part|unit|section|lesson|module|appendix|exercises?|problems?|solutions?|answers?)\s+'
    r'(?:\d+(?:\.\d+)*|[ivxlc]+|[a-z])(?:\s*[:.\u2013\u2014-])?(?:\s+[^|]*[^|\d\s])?$',
    re.IGNORECASE,
)


def _is_heading(line: str) -> bool:
    return bool(_HEADING.match(' '.join(line.split())))


def _normal(line: str) -> str:
    if _is_heading(line):
        return ' '.join(line.split()).casefold()
    line = _ROMAN_BY_BAR.sub('#', ' '.join(line.split()))
    return re.sub(r'\d+', '#', line).replace('| #', '|#').replace('# |', '#|').casefold()


def _edges(lines: list[str]) -> tuple[list[int], list[int]]:
    filled = [index for index, line in enumerate(lines) if line.strip()]
    return filled[:FIRST_LINES], filled[-LAST_LINES:]


def strip_page_furniture(pages: list[dict], spare: Callable[[list[str], int, bool], bool] | None = None) -> list[dict]:
    split = [(page.get('text') or '').split('\n') for page in pages]
    edges = [_edges(lines) for lines in split]
    many = max(MIN_PAGES, math.ceil(len(pages) * SHARE))
    repeated: list[set[str]] = []
    for side in (0, 1):
        seen: Counter[str] = Counter()
        for lines, places in zip(split, edges):
            seen.update({_normal(lines[index]) for index in places[side]})
        repeated.append({line for line, count in seen.items() if count >= many})

    def is_furniture(line: str, side: int) -> bool:
        if _PAGE_NUMBER.match(line):
            return True
        return _normal(line) in repeated[side] and sum(char.isalpha() for char in line) > 3

    result = []
    headings_met: set[str] = set()
    for page, lines, places in zip(pages, split, edges):
        headings = {index for side in places for index in side if _is_heading(lines[index])}
        first = {index for index in headings if _normal(lines[index]) not in headings_met}
        headings_met |= {_normal(lines[index]) for index in headings}
        drop = {index for side in (0, 1) for index in places[side] if is_furniture(lines[index], side)} - first
        if spare is not None:
            drop = {index for index in drop if not spare(lines, index, index in places[0])}
        kept = [line for index, line in enumerate(lines) if index not in drop]
        result.append({**page, 'text': '\n'.join(kept).strip('\n') if drop else page.get('text') or ''})
    return result
