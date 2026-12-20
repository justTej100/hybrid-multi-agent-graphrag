from __future__ import annotations

import asyncio
import hashlib
import json
import re
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response

from api.copies import has_copy
from api.ip_limit import limit_public_graph
from api.routers.auth import get_session_email, is_admin_email
from data.chunks import chunks_on
from data.documents import list_documents
from extraction.relevant import MOST, figures_for, may_open
from knowledge_graph.service import get_kg_adapter
from maths import window

router = APIRouter(tags=['Graph'])

FRONTEND_DIST = Path(__file__).resolve().parents[3] / 'frontend' / 'dist'

EXCERPT_CHARS = 320
MAX_EXCERPTS = 6

KEEP_SECONDS = 60
_kept: tuple[float, bytes, str] | None = None
_loading = threading.Lock()


def _wants_html(request: Request) -> bool:
    accept = request.headers.get('accept', '')
    return accept.startswith('text/html')


def forget_graph() -> None:
    global _kept
    _kept = None


def _written(graph: dict) -> tuple[bytes, str]:
    body = json.dumps(graph, ensure_ascii=False, separators=(',', ':')).encode()
    return body, f'"{hashlib.sha256(body).hexdigest()[:32]}"'


def _load_graph() -> tuple[bytes, str]:
    global _kept
    adapter = get_kg_adapter()
    if adapter is None:
        return _written({'enabled': False, 'nodes': [], 'edges': [], 'totals': {'entities': 0, 'edges': 0}})
    with _loading:
        if _kept is None or time.monotonic() - _kept[0] > KEEP_SECONDS:
            _kept = (time.monotonic(), *_written({'enabled': True, **adapter.list_graph()}))
        return _kept[1:]


async def _graph_answer(request: Request) -> Response:
    body, tag = await asyncio.to_thread(_load_graph)
    headers = {'Cache-Control': 'no-cache', 'ETag': tag}
    if has_copy(request, tag):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type='application/json', headers=headers)


@router.get('/graph/data')
async def graph_data(request: Request) -> Response:
    return await _graph_answer(request)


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
    return await _graph_answer(request)


def excerpt(text: str, term: str, limit: int = EXCERPT_CHARS) -> str:
    clean = re.sub(r'\s+', ' ', text or '').strip()
    if len(clean) <= limit:
        return clean
    match = re.search(re.escape(term), clean, re.IGNORECASE) if term else None
    if match is None:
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
    start, end = window(clean, start, end)
    snippet = clean[start:end].strip()
    return ('… ' if start > 0 else '') + snippet + (' …' if end < len(clean) else '')


def _spread_mentions(mentions: list[dict], limit: int) -> list[dict]:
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

    can_open = {book_id: may_open(doc, admin=admin, signed_in=bool(email)) for book_id, doc in documents.items()}

    excerpts: list[dict] = []
    pages: list[tuple[str, int, str]] = []
    shown = _spread_mentions(mentions, MAX_EXCERPTS)
    chunks = await chunks_on((mention['book_id'], mention['page_number']) for mention in shown)
    for mention in shown:
        text = ' '.join(chunk['text'] for chunk in chunks.get((mention['book_id'], mention['page_number']), ()))
        if not text.strip():
            continue
        document = documents[mention['book_id']]
        if can_open[mention['book_id']] and detail['name'].lower() in text.lower():
            pages.append((mention['book_id'], mention['page_number'], text))
        excerpts.append(
            {
                'book_id': mention['book_id'],
                'book_title': document.get('title'),
                'page_number': mention['page_number'],
                'text': excerpt(text, detail['name']),
                'can_open_pdf': can_open[mention['book_id']],
            }
        )

    name = detail['name'].lower()
    figures = [
        figure
        for found in await figures_for(pages)
        for figure in found
        if figure['kind'] != 'equation' and name in (figure['caption'] or '').lower()
    ][:MOST]

    titles = {book_id: doc.get('title') for book_id, doc in documents.items()}
    books = sorted({m['book_id'] for m in mentions})
    return {
        'key': detail['key'],
        'name': detail['name'],
        'type': detail['type'],
        'description': detail['description'],
        'books': [{'id': book_id, 'title': titles.get(book_id), 'can_open_pdf': can_open[book_id]} for book_id in books],
        'mention_count': len(mentions),
        'excerpts': excerpts,
        **({'figures': figures} if figures else {}),
        'links': [link for link in detail['links'] if not link.get('book_id') or link['book_id'] in documents],
    }
