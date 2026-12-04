from __future__ import annotations

"""Removes running headers, footers, watermarks and page numbers from a book's text.

Without this the same line would sit in every chunk. The rules are careful
because a real heading can be the same as a running footer: a line goes only if
it is at the very top or bottom of its page and also turns up there on many
other pages. The result depends on nothing but the PDF, so a run that resumes
gets exactly the same text as the one before.
"""

import math
import re
from collections import Counter

FIRST_LINES = 2
LAST_LINES = 4
# "Many pages": this share of the book, but never fewer than MIN_PAGES.
SHARE = 0.02
MIN_PAGES = 5

_ROMAN = r'[ivxlc]+'
_PAGE_NUMBER = re.compile(rf'^[|\s\-\u2013\u2014]*(?:\d{{1,4}}|{_ROMAN[:-1]}{{2,}})?[|\s\-\u2013\u2014]*$', re.IGNORECASE)
_ROMAN_BY_BAR = re.compile(rf'^{_ROMAN}(?=\s*\|)|(?<=\|)\s*{_ROMAN}$', re.IGNORECASE)


def _normal(line: str) -> str:
    """The line with page numbers and spacing levelled out, so "Exercises | 31" equals "Exercises | 207"."""
    line = _ROMAN_BY_BAR.sub('#', ' '.join(line.split()))
    return re.sub(r'\d+', '#', line).replace('| #', '|#').replace('# |', '#|').casefold()


def _edges(lines: list[str]) -> list[int]:
    """Where the first and last few non-empty lines of a page are."""
    filled = [index for index, line in enumerate(lines) if line.strip()]
    return sorted(set(filled[:FIRST_LINES] + filled[-LAST_LINES:]))


def strip_page_furniture(pages: list[dict]) -> list[dict]:
    """The same pages ({'text': ..., and anything else}) without repeated edge lines and bare page numbers.

    Needs the whole book at once to see what repeats. The input is not changed.
    """
    split = [(page.get('text') or '').split('\n') for page in pages]
    edges = [_edges(lines) for lines in split]
    seen: Counter[str] = Counter()
    for lines, places in zip(split, edges):
        seen.update({_normal(lines[index]) for index in places})
    many = max(MIN_PAGES, math.ceil(len(pages) * SHARE))

    def is_furniture(line: str) -> bool:
        if _PAGE_NUMBER.match(line):
            return True
        # Code books end many pages with "}" or "end". Too short to tell apart, so it stays.
        return seen[_normal(line)] >= many and sum(char.isalpha() for char in line) > 3

    result = []
    for page, lines, places in zip(pages, split, edges):
        drop = {index for index in places if is_furniture(lines[index])}
        kept = [line for index, line in enumerate(lines) if index not in drop]
        result.append({**page, 'text': '\n'.join(kept).strip('\n') if drop else page.get('text') or ''})
    return result
