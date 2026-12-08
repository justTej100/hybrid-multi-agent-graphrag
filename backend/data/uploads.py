from __future__ import annotations

"""Uploads that have started but are not confirmed. A book exists only once its PDF has arrived."""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from data import memory
from data.connection import connect, execute, fetch_all, fetch_one, using_postgres
from data.exercises import want, want_in_memory
from data.pages import set_pages

# An upload may be confirmed for a day. Its file is only cleared away a day after that.
CONFIRM_HOURS = 24
FORGET_HOURS = 48


async def create_upload(
    upload_id: str, title: str, description: str | None, shared: bool, storage_path: str, manual_for: str | None = None
) -> None:
    if not using_postgres():
        memory.uploads[upload_id] = {
            'id': upload_id,
            'title': title,
            'description': description,
            'shared': shared,
            'storage_path': storage_path,
            'manual_for': manual_for,
            'created_at': datetime.now(timezone.utc),
        }
        return
    await asyncio.to_thread(
        execute,
        """
        INSERT INTO pending_uploads (id, title, description, shared, storage_path, manual_for)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (upload_id, title, description, shared, storage_path, manual_for),
    )


async def get_upload(upload_id: str) -> dict[str, Any] | None:
    """An upload that can still be confirmed."""
    if not using_postgres():
        upload = memory.uploads.get(upload_id)
        limit = datetime.now(timezone.utc) - timedelta(hours=CONFIRM_HOURS)
        return upload if upload and upload['created_at'] > limit else None
    return await asyncio.to_thread(
        fetch_one,
        """
        SELECT id::text AS id, storage_path, manual_for::text AS manual_for FROM pending_uploads
        WHERE id = %s AND created_at > NOW() - make_interval(hours => %s)
        """,
        (upload_id, CONFIRM_HOURS),
    )


def _confirm(upload_id: str, page_count: int, skipped: list[int], solutions: list[int]) -> bool:
    with connect() as conn:
        book = conn.execute(
            """
            WITH arrived AS (DELETE FROM pending_uploads WHERE id = %s RETURNING *)
            INSERT INTO documents (id, title, description, shared, storage_path, manual_for, total_pages, status)
            SELECT id, title, description, shared, storage_path, manual_for, %s::int, 'processing' FROM arrived
            RETURNING manual_for::text AS manual_for
            """,
            (upload_id, page_count),
        ).fetchone()
        if book is None:
            return False
        left_out, solved = set(skipped), set(solutions)
        if book['manual_for']:
            solved = set(range(1, page_count + 1)) - left_out
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO ingestion_pages (document_id, page_number, embed_status, graph_status, is_solutions)
                VALUES (%s, %s, %s, %s, %s)
                """,
                [
                    (upload_id, number, state, state, number in solved)
                    for number in range(1, page_count + 1)
                    for state in ['skipped' if number in left_out | solved else 'pending']
                ],
            )
        want(conn, book['manual_for'] or upload_id)
    return True


async def confirm_upload(upload_id: str, page_count: int, skipped: list[int], solutions: list[int] | None = None) -> bool:
    """Turn the upload into a queued book with the same id. False if it was already confirmed or never existed.

    `solutions` are pages with printed solutions. In a solution manual that is every page not skipped.
    """
    if using_postgres():
        return await asyncio.to_thread(_confirm, upload_id, page_count, skipped, solutions or [])
    upload = memory.uploads.pop(upload_id, None)
    if upload is None:
        return False
    memory.documents[upload_id] = {
        **{key: upload[key] for key in ('id', 'title', 'description', 'shared', 'storage_path', 'manual_for')},
        'status': 'processing',
        'total_pages': page_count,
        'has_scan_warning': False,
        'error_message': None,
        'ingest_note': None,
        'ingest_tries': 0,
        'flashcards_open': False,
        'uploaded_at': datetime.now(timezone.utc),
    }
    want_in_memory(upload['manual_for'] or upload_id)
    return await set_pages(upload_id, page_count, skipped, solutions=solutions)


async def stale_uploads() -> list[dict[str, Any]]:
    """Uploads nobody confirmed. Their files can be deleted."""
    if not using_postgres():
        limit = datetime.now(timezone.utc) - timedelta(hours=FORGET_HOURS)
        return [upload for upload in memory.uploads.values() if upload['created_at'] < limit]
    return await asyncio.to_thread(
        fetch_all,
        """
        SELECT id::text AS id, storage_path FROM pending_uploads
        WHERE created_at < NOW() - make_interval(hours => %s)
        """,
        (FORGET_HOURS,),
    )


async def forget_upload(upload_id: str) -> None:
    if not using_postgres():
        memory.uploads.pop(upload_id, None)
        return
    await asyncio.to_thread(execute, 'DELETE FROM pending_uploads WHERE id = %s', (upload_id,))
