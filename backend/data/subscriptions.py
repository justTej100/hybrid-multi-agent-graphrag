from __future__ import annotations

from typing import Any

from data import memory
from data.connection import as_uuid, borrow, get_pool
from data.documents import get_document, list_documents


async def set_flashcards_open(document_id: str, enabled: bool) -> dict | None:
    pool = await get_pool()
    if pool is None:
        doc = await get_document(document_id)
        if not doc:
            return None
        doc['flashcards_open'] = bool(enabled)
        return dict(doc)
    if as_uuid(document_id) is None:
        return None
    async with borrow(pool) as conn:
        row = await conn.fetchrow(
            """
            UPDATE documents
            SET flashcards_open = $2
            WHERE id = $1::uuid
            RETURNING id::text, title, description, status, total_pages, storage_path,
                      uploaded_at, has_scan_warning, error_message, flashcards_open
            """,
            document_id,
            enabled,
        )
    return dict(row) if row else None


async def subscribe(email: str, document_id: str) -> None:
    key = email.strip().lower()
    doc = await get_document(document_id)
    if not doc:
        raise ValueError('Document not found.')
    if doc.get('status') != 'ready':
        raise ValueError('Textbook is not ready yet.')
    if not doc.get('flashcards_open'):
        raise ValueError('Flashcard signup is not open for this textbook.')

    pool = await get_pool()
    if pool is None:
        memory.subscriptions.add((key, document_id))
        return
    async with borrow(pool) as conn:
        await conn.execute(
            """
            INSERT INTO flashcard_subscriptions (email, document_id)
            VALUES ($1, $2::uuid)
            ON CONFLICT DO NOTHING
            """,
            key,
            document_id,
        )


async def unsubscribe(email: str, document_id: str) -> None:
    key = email.strip().lower()
    pool = await get_pool()
    if pool is None:
        memory.subscriptions.discard((key, document_id))
        return
    if as_uuid(document_id) is None:
        return
    async with borrow(pool) as conn:
        await conn.execute(
            """
            DELETE FROM flashcard_subscriptions
            WHERE email = $1 AND document_id = $2::uuid
            """,
            key,
            document_id,
        )


async def list_subscriber_emails(document_id: str) -> list[str]:
    pool = await get_pool()
    if pool is None:
        return sorted(email for email, doc_id in memory.subscriptions if doc_id == document_id)
    async with borrow(pool) as conn:
        rows = await conn.fetch(
            """
            SELECT email FROM flashcard_subscriptions
            WHERE document_id = $1::uuid
            ORDER BY email
            """,
            document_id,
        )
    return [row['email'] for row in rows]


async def _signups(document_ids: list[str], email: str) -> dict[str, tuple[int, bool]]:
    pool = await get_pool()
    if pool is None:
        found: dict[str, tuple[int, bool]] = {}
        for subscriber, document_id in memory.subscriptions:
            count, subscribed = found.get(document_id, (0, False))
            found[document_id] = (count + 1, subscribed or subscriber.lower() == email)
        return found
    async with borrow(pool) as conn:
        rows = await conn.fetch(
            """
            SELECT document_id::text AS id, COUNT(*) AS subscribers, BOOL_OR(LOWER(email) = $2) AS subscribed
            FROM flashcard_subscriptions
            WHERE document_id = ANY($1::uuid[])
            GROUP BY document_id
            """,
            document_ids,
            email,
        )
    return {row['id']: (row['subscribers'], row['subscribed']) for row in rows}


async def list_flashcard_offers(email: str | None) -> list[dict[str, Any]]:
    docs = [doc for doc in await list_documents() if doc.get('status') == 'ready' and doc.get('flashcards_open')]
    if not docs:
        return []
    signups = await _signups([doc['id'] for doc in docs], (email or '').strip().lower())
    return [
        {
            'document_id': doc['id'],
            'title': doc['title'],
            'description': doc.get('description'),
            'subscribed': signups.get(doc['id'], (0, False))[1],
            'subscriber_count': signups.get(doc['id'], (0, False))[0],
        }
        for doc in docs
    ]
