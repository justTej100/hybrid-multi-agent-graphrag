from __future__ import annotations

"""Which figures of a page belong to a piece of its text, and who may see them."""

import re

from data.figures import figures_on, public
from maths import missing

_LABEL = re.compile(r'\b(figure|fig\.|table)\s*(\d+(?:[-.\u2013]\d+)*)', re.IGNORECASE)
MOST = 3  # per piece of text


def may_open(document: dict | None, *, admin: bool, signed_in: bool = True) -> bool:
    """The owner always, other signed-in people only for shared books. Stricter than the PDF route in one point:
    a shared solution manual opens there for anyone who has its address, but nothing of it is shown elsewhere."""
    return bool(document and (admin or (signed_in and document.get('shared') and not document.get('manual_for'))))


def _labels(text: str) -> set[tuple[str, str]]:
    return {(name.lower()[0], number.replace('\u2013', '-')) for name, number in _LABEL.findall(text)}


def _squeezed(text: str) -> str:
    return re.sub(r'\W+', '', text).lower()


def belongs(figure: dict, text: str) -> bool:
    """Whether this text is about the figure: it has its label or caption, or a gap where the equation was."""
    if figure['kind'] == 'equation':
        return missing(figure['page_number']) in text
    if figure['kind'] == 'table' and missing(figure['page_number'], 'table') in text:
        return True
    caption = figure['caption'] or ''
    labels = _labels(caption[:40])
    if labels:
        return bool(labels & _labels(text))
    start = _squeezed(caption)[:40]
    return not start or start in _squeezed(text)


async def figures_for(pieces: list[tuple[str, int, str]]) -> list[list[dict]]:
    """For each (book, page, text): the figures to show with it. Pass only books the reader may open."""
    found = await figures_on({(book, page) for book, page, _ in pieces})
    return [
        [public(figure) for figure in found.get((book, page), []) if belongs(figure, text)][:MOST] for book, page, text in pieces
    ]
