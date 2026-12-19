from __future__ import annotations

import re

_PIECES = re.compile(r'[^\W\d_]+|\d|[^\w\s]|_')
_MIXED_CASE = re.compile(r'[^\W\d_][^\W\d_]*[A-Z]')


def estimate_tokens(text: str) -> int:
    total = 0
    for piece in _PIECES.findall(text):
        if len(piece) == 1:
            total += 1
        elif not piece.isascii():
            total += len(piece)
        elif _MIXED_CASE.match(piece) and not piece.isupper():
            total += (len(piece) + 1) // 2
        else:
            total += (len(piece) + 2) // 3
    return total
