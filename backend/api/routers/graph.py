from __future__ import annotations

"""Public, read-only view of the knowledge graph.

Anyone can browse it, signed in or not. /graph serves the SPA to a browser
navigation. The app reads /graph/data. (/graph still answers JSON to a
non-HTML Accept header, for older clients.)

Excerpts are kept short (EXCERPT_CHARS) and capped per concept, because the
graph is public and the books may not be yours to republish. Opening the full
PDF needs a sign-in and still follows the per-book sharing setting.
"""

import asyncio
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from api.ip_limit import limit_public_graph
from api.routers.auth import get_session_email, is_admin_email
from data.chunks import get_page_chunks
from data.documents import list_documents
from knowledge_graph.service import get_kg_adapter

router = APIRouter(tags=['Graph'])

FRONTEND_DIST = Path(__file__).resolve().parents[3] / 'frontend' / 'dist'

EXCERPT_CHARS = 320
MAX_EXCERPTS = 6


def _wants_html(request: Request) -> bool:
    accept = request.headers.get('accept', '')
    return accept.startswith('text/html')


def _load_graph() -> dict:
    adapter = get_kg_adapter()
    if adapter is None:
        return {'enabled': False, 'nodes': [], 'edges': [], 'totals': {'entities': 0, 'edges': 0}}
    graph = adapter.list_graph()
    return {'enabled': True, **graph}


@router.get('/graph/data')
async def graph_data() -> dict:
    """The graph as JSON. A path of its own, so a browser never serves the cached page in its place."""
    try:
        return await asyncio.to_thread(_load_graph)
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Knowledge graph is unavailable.') from exc


@router.get('/graph')
async def graph(request: Request):
    if _wants_html(request):
        index = FRONTEND_DIST / 'index.html'
        if not index.is_file():
            raise HTTPException(
                status_code=503,
                detail='Frontend not built. Run: cd frontend && npm install && npm run build',
            )
        return FileResponse(index)
    try:
        return await asyncio.to_thread(_load_graph)
    except Exception as exc:
        raise HTTPException(status_code=503, detail='Knowledge graph is unavailable.') from exc


def excerpt(text: str, term: str, limit: int = EXCERPT_CHARS) -> str:
    """A short window of `text` around the first mention of `term`, cut at word boundaries."""
    clean = re.sub(r'\s+', ' ', text or '').strip()
    if len(clean) <= limit:
        return clean
    match = re.search(re.escape(term), clean, re.IGNORECASE) if term else None
    if match is None:
        # Try the term without a trailing plural "s" ("confidence intervals" -> "confidence interval").
        stem = term[:-1] if term.endswith('s') else ''
        match = re.search(re.escape(stem), clean, re.IGNORECASE) if stem else None
    centre = match.start() if match else 0
    start = max(0, centre - limit // 3)
    end = min(len(clean), start + limit)
    start = max(0, end - limit)
    if start > 0:
        space = clean.find(' ', start)
        start = space + 1 if 0 <= space < centre else start
    if end < len(clean):
        space = clean.rfind(' ', start, end)
        end = space if space > start else end
    snippet = clean[start:end].strip()
    return ('… ' if start > 0 else '') + snippet + (' …' if end < len(clean) else '')


def _spread_mentions(mentions: list[dict], limit: int) -> list[dict]:
    """Pick up to `limit` mentions, taking one per book in turn so every book is represented."""
    by_book: dict[str, list[dict]] = {}
    for mention in mentions:
        by_book.setdefault(mention['book_id'], []).append(mention)
    picked: list[dict] = []
    while len(picked) < limit and any(by_book.values()):
        for book_id in list(by_book):
            if by_book[book_id] and len(picked) < limit:
                picked.append(by_book[book_id].pop(0))
    return picked


@router.get('/graph/concepts/{key}', dependencies=[Depends(limit_public_graph)])
async def concept(key: str, request: Request) -> dict:
    """One concept: what it is, short excerpts from the pages that mention it, and its links."""
    adapter = get_kg_adapter()
    if adapter is None:
        raise HTTPException(status_code=404, detail='The knowledge graph is not configured.')
    detail = await asyncio.to_thread(adapter.concept, key)
    if detail is None:
        raise HTTPException(status_code=404, detail='Concept not found.')

    documents = {str(doc['id']): doc for doc in await list_documents()}
    email = get_session_email(request)
    admin = is_admin_email(email)
    mentions = [m for m in detail['mentions'] if m['book_id'] in documents]

    # The PDF route needs a sign-in, and guests may open only shared books.
    may_open = {book_id: bool(admin or (email and doc.get('shared'))) for book_id, doc in documents.items()}

    excerpts: list[dict] = []
    for mention in _spread_mentions(mentions, MAX_EXCERPTS):
        chunks = await get_page_chunks(mention['book_id'], mention['page_number'])
        text = ' '.join(chunk.get('text') or '' for chunk in chunks)
        if not text.strip():
            continue
        document = documents[mention['book_id']]
        excerpts.append(
            {
                'book_id': mention['book_id'],
                'book_title': document.get('title'),
                'page_number': mention['page_number'],
                'text': excerpt(text, detail['name']),
                'can_open_pdf': may_open[mention['book_id']],
            }
        )

    titles = {book_id: doc.get('title') for book_id, doc in documents.items()}
    books = sorted({m['book_id'] for m in mentions})
    return {
        'key': detail['key'],
        'name': detail['name'],
        'type': detail['type'],
        'description': detail['description'],
        'books': [{'id': book_id, 'title': titles.get(book_id), 'can_open_pdf': may_open[book_id]} for book_id in books],
        'mention_count': len(mentions),
        'excerpts': excerpts,
        'links': [link for link in detail['links'] if not link.get('book_id') or link['book_id'] in documents],
    }
