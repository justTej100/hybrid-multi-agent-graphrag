from __future__ import annotations

"""Books: title, status, sharing and where the PDF is stored."""

import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from data import figures, graph, memory
from data.connection import as_uuid, connect, execute, fetch_all, fetch_one, using_postgres
from data.exercises import forget_in_memory, forget_solutions, want, want_in_memory

_UPDATABLE = {
    'status',
    'error_message',
    'storage_path',
    'total_pages',
    'has_scan_warning',
    'description',
    'flashcards_open',
    'shared',
    'title',
}


def _normalize(row: dict[str, Any]) -> dict[str, Any]:
    document = dict(row)
    document['id'] = str(document['id'])
    document.setdefault('description', None)
    document.setdefault('has_scan_warning', False)
    document.setdefault('flashcards_open', False)
    document.setdefault('shared', False)
    document.setdefault('error_message', None)
    document.setdefault('ingest_note', None)
    document['manual_for'] = str(document['manual_for']) if document.get('manual_for') else None
    return document


async def create_document(
    title: str,
    description: str | None = None,
    status: str = 'processing',
    total_pages: int = 0,
    storage_path: str = '',
) -> str:
    if not using_postgres():
        document_id = str(uuid4())
        memory.documents[document_id] = {
            'id': document_id,
            'title': title,
            'description': description,
            'status': status,
            'total_pages': total_pages,
            'storage_path': storage_path,
            'has_scan_warning': False,
            'error_message': None,
            'ingest_note': None,
            'ingest_tries': 0,
            'flashcards_open': False,
            'shared': False,
            'manual_for': None,
            'uploaded_at': datetime.now(timezone.utc),
        }
        return document_id
    row = await asyncio.to_thread(
        fetch_one,
        """
        INSERT INTO documents (title, description, storage_path, total_pages, status)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (title, description, storage_path, total_pages, status),
    )
    return str(row['id'])


async def get_document(document_id: str) -> dict[str, Any] | None:
    if not using_postgres():
        return memory.documents.get(str(document_id))
    key = as_uuid(document_id)
    if key is None:
        return None
    row = await asyncio.to_thread(fetch_one, 'SELECT * FROM documents WHERE id = %s', (key,))
    return _normalize(row) if row else None


async def list_documents() -> list[dict[str, Any]]:
    if not using_postgres():
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        return sorted(memory.documents.values(), key=lambda row: row.get('uploaded_at') or oldest, reverse=True)
    rows = await asyncio.to_thread(fetch_all, 'SELECT * FROM documents ORDER BY uploaded_at DESC')
    return [_normalize(row) for row in rows]


async def _update(document_id: str, **fields: Any) -> None:
    """Change some columns. Does nothing when the book no longer exists."""
    fields = {key: value for key, value in fields.items() if key in _UPDATABLE}
    if not fields:
        return
    if not using_postgres():
        document = memory.documents.get(str(document_id))
        if document is not None:
            document.update(fields)
        return
    assignments = ', '.join(f'{key} = %s' for key in fields)
    await asyncio.to_thread(
        execute, f'UPDATE documents SET {assignments} WHERE id = %s', (*fields.values(), document_id)
    )


async def set_document_shared(document_id: str, shared: bool) -> dict[str, Any] | None:
    """Allow or forbid guests from opening this book's PDF."""
    if await get_document(document_id) is None:
        return None
    await _update(document_id, shared=bool(shared))
    return await get_document(document_id)


async def update_document_status(
    document_id: str,
    status: str,
    error_message: str | None = None,
    storage_path: str | None = None,
    total_pages: int | None = None,
    has_scan_warning: bool | None = None,
) -> None:
    optional = {
        'error_message': error_message,
        'storage_path': storage_path,
        'total_pages': total_pages,
        'has_scan_warning': has_scan_warning,
    }
    await _update(document_id, status=status, **{key: value for key, value in optional.items() if value is not None})


def _delete_in_postgres(document_id: str) -> None:
    # Chunks, vectors, mentions, edges, exercises and subscriptions go with the row (ON DELETE CASCADE).
    with connect() as conn:
        row = conn.execute('SELECT manual_for FROM documents WHERE id = %s FOR UPDATE', (document_id,)).fetchone()
        if row and row['manual_for']:
            want(conn, row['manual_for'])
            forget_solutions(conn, document_id)
        conn.execute('DELETE FROM documents WHERE id = %s', (document_id,))
        graph.delete_unused_entities(conn)


async def delete_document(document_id: str) -> None:
    """Remove a book and everything made from it."""
    document_id = str(document_id)
    store = graph.get_store()
    if using_postgres():
        await asyncio.to_thread(_delete_in_postgres, document_id)
        return
    if store is not None:
        store.delete_book(document_id)
    forget_in_memory(document_id)
    figures.forget_in_memory(document_id)
    book = memory.documents.pop(document_id, None)
    if book and book.get('manual_for'):
        want_in_memory(book['manual_for'])
    memory.pages.pop(document_id, None)
    memory.chunks[:] = [chunk for chunk in memory.chunks if str(chunk['document_id']) != document_id]
    for entry in [entry for entry in memory.subscriptions if entry[1] == document_id]:
        memory.subscriptions.discard(entry)


async def get_scope_document_ids(scope: dict | None) -> list[str]:
    """Document ids a query is allowed to retrieve. Only ready documents qualify, and never a solution manual."""
    documents = await list_documents()
    ready = [str(document['id']) for document in documents if document.get('status') == 'ready' and not document.get('manual_for')]
    if not scope or scope.get('type', 'library') == 'library':
        return ready
    document_id = scope.get('document_id')
    if document_id and str(document_id) in ready:
        return [str(document_id)]
    return []
