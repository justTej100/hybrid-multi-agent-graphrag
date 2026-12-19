from __future__ import annotations

import re

SPAN = re.compile(r'\\\((?:(?!\\\().)+?\\\)|\\\[(?:(?!\\\[).)+?\\\]', re.DOTALL)


def missing(page_number: int, what: str = 'equation') -> str:
    return f'[{what}, see page {page_number}]'


def window(text: str, start: int, end: int) -> tuple[int, int]:
    for match in SPAN.finditer(text):
        if match.start() < start < match.end():
            start = match.end()
        if match.start() < end < match.end():
            end = match.start()
    return start, max(start, end)


def shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: window(text, 0, limit)[1]]


RULE = (
    'Formulas in the excerpts are LaTeX between \\( and \\) or \\[ and \\]. Copy a formula exactly, with those marks, and write '
    'your own the same way. Never use dollar signs for maths. "[equation, see page N]" and "[table, see page N]" stand for something that '
    'could not be read: point the student to that page and never guess what it says.'
)

_EATEN = [('\f', r'\f'), ('\b', r'\b'), ('\v', r'\v'), ('\r', r'\r'), ('\t', r'\t')]
_EATEN_N = re.compile(r'\n(?=(?:abla|eq|eg|u|ot|otin|i|e|exists|mid|parallel|leq|geq)(?![A-Za-z]))')


def mend(text: str) -> str:
    def fix(match: re.Match[str]) -> str:
        formula = match.group()
        for eaten, written in _EATEN:
            formula = re.sub(re.escape(eaten) + r'(?=[A-Za-z])', lambda _: written, formula)
        return _EATEN_N.sub(lambda _: '\\n', formula)

    return SPAN.sub(fix, text)
