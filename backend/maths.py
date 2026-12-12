from __future__ import annotations

"""Finding formulas in stored text, and never cutting one in half.

Text written by extraction/ marks LaTeX with \\( ... \\) in a sentence and \\[ ... \\] on
its own line. Dollar signs are never used, so an amount of money is never a formula.
"""

import re

SPAN = re.compile(r'\\\((?:(?!\\\().)+?\\\)|\\\[(?:(?!\\\[).)+?\\\]', re.DOTALL)


def missing(page_number: int, what: str = 'equation') -> str:
    """What stands in the text for an equation, or a table, that could not be read for certain."""
    return f'[{what}, see page {page_number}]'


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


# For the agents. No braces, because prompts are templates.
RULE = (
    'Formulas in the excerpts are LaTeX between \\( and \\) or \\[ and \\]. Copy a formula exactly, with those marks, and write '
    'your own the same way. Never use dollar signs for maths. "[equation, see page N]" and "[table, see page N]" stand for something that '
    'could not be read: point the student to that page and never guess what it says.'
)

# What JSON makes of a backslash that a model forgot to double: \\frac arrives as a form feed and "rac".
_EATEN = [('\f', r'\f'), ('\b', r'\b'), ('\v', r'\v'), ('\r', r'\r'), ('\t', r'\t')]
_EATEN_N = re.compile(r'\n(?=(?:abla|eq|eg|u|ot|otin|i|e|exists|mid|parallel|leq|geq)(?![A-Za-z]))')


def mend(text: str) -> str:
    """Put back the backslashes that structured answers lose inside formulas."""

    def fix(match: re.Match[str]) -> str:
        formula = match.group()
        for eaten, written in _EATEN:
            formula = re.sub(re.escape(eaten) + r'(?=[A-Za-z])', lambda _: written, formula)
        return _EATEN_N.sub(lambda _: '\\n', formula)

    return SPAN.sub(fix, text)
