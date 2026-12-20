from __future__ import annotations

from fastapi import Request


def has_copy(request: Request, tag: str) -> bool:
    return tag in request.headers.get('if-none-match', '')
