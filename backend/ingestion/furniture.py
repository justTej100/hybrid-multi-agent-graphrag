from __future__ import annotations

"""Removes running headers, footers, watermarks and page numbers from a book's text.

Without this the same line would sit in every chunk. The rules are careful
because a real heading can be the same as a running footer: a line goes only if
it is at the very top or bottom of its page and also turns up there on many
other pages. The top and the bottom are counted apart, and a chapter heading
keeps its number and its first appearance. The result depends on nothing but the PDF, so a run that resumes
gets exactly the same text as the one before.
"""

import math
import re
from collections import Counter
from collections.abc import Callable

FIRST_LINES = 2
LAST_LINES = 4
# "Many pages": this share of the book, but never fewer than MIN_PAGES.
SHARE = 0.02
MIN_PAGES = 5

_ROMAN = r'[ivxlc]+'
_PAGE_NUMBER = re.compile(rf'^[|\s\-\u2013\u2014]*(?:\d{{1,4}}|{_ROMAN[:-1]}{{2,}})?[|\s\-\u2013\u2014]*$', re.IGNORECASE)
_ROMAN_BY_BAR = re.compile(rf'^{_ROMAN}(?=\s*\|)|(?<=\|)\s*{_ROMAN}$', re.IGNORECASE)

# "Chapter 3" or "Part II: Storage", but not "Exercises | 31" or "Chapter 3 Storage 87": those carry a page number.
_HEADING = re.compile(
    r'^(?:chapter|part|unit|section|lesson|module|appendix|exercises?|problems?|solutions?|answers?)\s+'
    r'(?:\d+(?:\.\d+)*|[ivxlc]+|[a-z])(?:\s*[:.\u2013\u2014-])?(?:\s+[^|]*[^|\d\s])?$',
    re.IGNORECASE,
)


def _is_heading(line: str) -> bool:
    return bool(_HEADING.match(' '.join(line.split())))


def _normal(line: str) -> str:
    """The line with page numbers and spacing levelled out, so "Exercises | 31" equals "Exercises | 207".

    A heading keeps its digits. Otherwise the openings of chapters 1 to 12 would look like one line repeated 12 times.
    """
    if _is_heading(line):
        return ' '.join(line.split()).casefold()
    line = _ROMAN_BY_BAR.sub('#', ' '.join(line.split()))
    return re.sub(r'\d+', '#', line).replace('| #', '|#').replace('# |', '#|').casefold()


def _edges(lines: list[str]) -> tuple[list[int], list[int]]:
    """Where the first and the last few non-empty lines of a page are. On a short page a line can be both."""
    filled = [index for index, line in enumerate(lines) if line.strip()]
    return filled[:FIRST_LINES], filled[-LAST_LINES:]


def strip_page_furniture(pages: list[dict], spare: Callable[[list[str], int, bool], bool] | None = None) -> list[dict]:
    """The same pages ({'text': ..., and anything else}) without repeated edge lines and bare page numbers.

    Needs the whole book at once to see what repeats. The input is not changed. `spare` can save a
    line that repeats: it gets the lines of the page, the line's index and whether it is near the top.
    """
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
        # Code books end many pages with "}" or "end". Too short to tell apart, so it stays.
        return _normal(line) in repeated[side] and sum(char.isalpha() for char in line) > 3

    result = []
    headings_met: set[str] = set()
    for page, lines, places in zip(pages, split, edges):
        # The first "Chapter 3" is the heading itself. Only the ones after it are a running header.
        headings = {index for side in places for index in side if _is_heading(lines[index])}
        first = {index for index in headings if _normal(lines[index]) not in headings_met}
        headings_met |= {_normal(lines[index]) for index in headings}
        drop = {index for side in (0, 1) for index in places[side] if is_furniture(lines[index], side)} - first
        if spare is not None:
            drop = {index for index in drop if not spare(lines, index, index in places[0])}
        kept = [line for index, line in enumerate(lines) if index not in drop]
        result.append({**page, 'text': '\n'.join(kept).strip('\n') if drop else page.get('text') or ''})
    return result
