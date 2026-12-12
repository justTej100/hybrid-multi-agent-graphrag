from __future__ import annotations

"""Finding formulas in stored text, and never cutting one in half.

Text written by extraction/ marks LaTeX with \\( ... \\) in a sentence and \\[ ... \\] on
its own line. Dollar signs are never used, so an amount of money is never a formula.
"""

import re

SPAN = re.compile(r'\\\((?:(?!\\\().)+?\\\)|\\\[(?:(?!\\\[).)+?\\\]', re.DOTALL)


def missing(page_number: int) -> str:
    """What stands in the text for an equation that could not be read for certain."""
    return f'[equation, see page {page_number}]'


def without_maths(text: str) -> str:
    """The text with formulas taken out, for rules that only understand words."""
    return SPAN.sub(' ', text)


def window(text: str, start: int, end: int) -> tuple[int, int]:
    """The same range, made smaller where it would start or end inside a formula."""
    for match in SPAN.finditer(text):
        if match.start() < start < match.end():
            start = match.end()
        if match.start() < end < match.end():
            end = match.start()
    return start, max(start, end)


def shorten(text: str, limit: int) -> str:
    """The first `limit` characters, or a few less when a formula would be cut."""
    if len(text) <= limit:
        return text
    return text[: window(text, 0, limit)[1]]
