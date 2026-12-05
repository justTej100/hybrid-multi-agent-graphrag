from __future__ import annotations

"""A careful guess at how many tokens bge-base-en-v1.5 makes of a text.

The model reads 512 tokens and silently ignores the rest. Its real tokenizer
would be one more package and a download, so this counts high instead:
WordPiece keeps common words whole and cuts rare words, numbers and symbols into
small pieces. Plain prose comes out well above the true count.
"""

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
        elif _MIXED_CASE.match(piece) and not piece.isupper():  # getUserName: joined words cut into short pieces
            total += (len(piece) + 1) // 2
        else:
            total += (len(piece) + 2) // 3
    return total
