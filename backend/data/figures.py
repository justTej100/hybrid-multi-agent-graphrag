from __future__ import annotations

"""What the slow reader made of each page, and the pictures it cut out. The image files are in extraction/images.py.

A page has a row in page_readings once it was tried: 'read' with its new text, or
'plain' when that failed and the page kept its ordinary text. Saving follows the
rules of the queue (data/pages.py): only the worker that holds the page may do it.
"""

import asyncio
from typing import Any

from data import memory
from data.connection import connect, fetch_all, fetch_one, using_postgres
from data.pages import Claim, EmbeddedPage, _Memory, _Postgres

_COLUMNS = 'id::text AS id, document_id::text AS document_id, page_number, position, kind, caption, storage_path, width, height, bytes'


def public(row: dict[str, Any]) -> dict[str, Any]:
    """What the browser gets to know about a figure."""
    return {key: row[key] for key in ('id', 'kind', 'caption', 'page_number', 'document_id', 'width', 'height')}


# ---------------------------------------------------------------- saving


def _save_reading(claim: Claim, text: str | None, figures: list[dict]) -> list[str] | None:
    key = (claim.document_id, claim.page_number)
    with connect() as conn:
        if not conn.execute('SELECT 1 FROM documents WHERE id = %s FOR KEY SHARE', key[:1]).fetchone():
            return None
        held = conn.execute(
            'SELECT 1 FROM ingestion_pages WHERE document_id = %s AND page_number = %s AND lease_token = %s FOR UPDATE',
            (*key, claim.token),
        )
        if not held.fetchone():
            return None
        conn.execute(
            """
            INSERT INTO page_readings (document_id, page_number, outcome, content) VALUES (%s, %s, %s, %s)
            ON CONFLICT (document_id, page_number)
            DO UPDATE SET outcome = EXCLUDED.outcome, content = EXCLUDED.content, created_at = NOW()
            """,
            (*key, 'plain' if text is None else 'read', text or ''),
        )
        old = conn.execute('DELETE FROM figures WHERE document_id = %s AND page_number = %s RETURNING storage_path', key)
        paths = [row['storage_path'] for row in old.fetchall()]
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO figures (id, document_id, page_number, position, kind, caption, storage_path, width, height, bytes)
                VALUES (%(id)s, %(document_id)s, %(page_number)s, %(position)s, %(kind)s, %(caption)s, %(storage_path)s,
                        %(width)s, %(height)s, %(bytes)s)
                """,
                figures,
            )
    return paths


async def save_reading(claim: Claim, text: str | None, figures: list[dict]) -> list[str] | None:
    """Keep a page's text (None: it stays as it was) and figures. Returns the files of the figures they
    replace, or None when the page is no longer this worker's, in which case nothing was saved."""
    if using_postgres():
        return await asyncio.to_thread(_save_reading, claim, text, figures)
    if _Memory._held(claim) is None:
        return None
    key = (claim.document_id, claim.page_number)
    memory.readings[key] = text
    old = [row for row in memory.figures if (row['document_id'], row['page_number']) == key]
    memory.figures[:] = [row for row in memory.figures if row not in old] + [dict(row) for row in figures]
    return [row['storage_path'] for row in old]


# ---------------------------------------------------------------- reading


async def readings(document_id: str) -> dict[int, str | None]:
    """Every page of this book that was tried: its text, or None where the ordinary text was kept."""
    if not using_postgres():
        return {page: text for (book, page), text in memory.readings.items() if book == document_id}
    rows = await asyncio.to_thread(
        fetch_all, 'SELECT page_number, outcome, content FROM page_readings WHERE document_id = %s', (document_id,)
    )
    return {row['page_number']: row['content'] if row['outcome'] == 'read' else None for row in rows}


async def figures_on(pages: set[tuple[str, int]]) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """The figures of these (book, page) pairs, in the order they are on the page."""
    if not pages:
        return {}
    if using_postgres():
        books, numbers = zip(*sorted(pages))
        rows = await asyncio.to_thread(
            fetch_all,
            f"""
            SELECT {_COLUMNS} FROM figures
            WHERE (document_id, page_number) IN (SELECT * FROM unnest(%s::uuid[], %s::int[]))
            ORDER BY document_id, page_number, position
            """,
            (list(books), list(numbers)),
        )
    else:
        rows = [row for row in memory.figures if (row['document_id'], row['page_number']) in pages]
    found: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for row in rows:
        found.setdefault((row['document_id'], row['page_number']), []).append(row)
    return found


async def get_figure(document_id: str, figure_id: str) -> dict[str, Any] | None:
    if not using_postgres():
        return next((row for row in memory.figures if row['id'] == figure_id and row['document_id'] == document_id), None)
    return await asyncio.to_thread(
        fetch_one, f'SELECT {_COLUMNS} FROM figures WHERE id = %s AND document_id = %s', (figure_id, document_id)
    )


async def reading_counts() -> dict[str, dict[str, int]]:
    """Per book, for the admin: pages read slowly, pages that kept plain text, figures, and the space these take."""
    if using_postgres():
        rows = await asyncio.to_thread(
            fetch_all,
            """
            SELECT r.document_id::text AS document_id, r.pages_read, r.pages_plain,
                   COALESCE(f.figures, 0) AS figures, COALESCE(f.bytes, 0)::bigint AS bytes
            FROM (
                SELECT document_id, COUNT(*) FILTER (WHERE outcome = 'read') AS pages_read,
                       COUNT(*) FILTER (WHERE outcome = 'plain') AS pages_plain
                FROM page_readings GROUP BY document_id
            ) r
            LEFT JOIN (SELECT document_id, COUNT(*) AS figures, SUM(bytes) AS bytes FROM figures GROUP BY document_id) f
                ON f.document_id = r.document_id
            """,
        )
        return {row.pop('document_id'): row for row in rows}
    found: dict[str, dict[str, int]] = {}
    for (book, _), text in memory.readings.items():
        row = found.setdefault(book, {'pages_read': 0, 'pages_plain': 0, 'figures': 0, 'bytes': 0})
        row['pages_plain' if text is None else 'pages_read'] += 1
    for figure in memory.figures:
        found[figure['document_id']]['figures'] += 1
        found[figure['document_id']]['bytes'] += figure['bytes']
    return found


# ---------------------------------------------------------------- pages left out, and reading again


def _forget_left_out(document_id: str) -> list[str]:
    left_out = "SELECT page_number FROM ingestion_pages WHERE document_id = %s AND embed_status = 'skipped'"
    with connect() as conn:
        conn.execute(
            f'DELETE FROM page_readings WHERE document_id = %s AND page_number IN ({left_out})', (document_id, document_id)
        )
        rows = conn.execute(
            f'DELETE FROM figures WHERE document_id = %s AND page_number IN ({left_out}) RETURNING storage_path',
            (document_id, document_id),
        ).fetchall()
    return [row['storage_path'] for row in rows]


async def forget_left_out(document_id: str) -> list[str]:
    """Drop what was read on pages that are skipped now. Returns the files to delete."""
    if using_postgres():
        return await asyncio.to_thread(_forget_left_out, document_id)
    pages = {number for number, row in memory.pages.get(document_id, {}).items() if row['embed_status'] == 'skipped'}
    gone = [row for row in memory.figures if row['document_id'] == document_id and row['page_number'] in pages]
    memory.figures[:] = [row for row in memory.figures if row not in gone]
    for number in pages:
        memory.readings.pop((document_id, number), None)
    return [row['storage_path'] for row in gone]


def forget_in_memory(document_id: str) -> None:
    memory.figures[:] = [row for row in memory.figures if row['document_id'] != document_id]
    for key in [key for key in memory.readings if key[0] == document_id]:
        del memory.readings[key]


def _read_again(document_id: str) -> int:
    with connect() as conn:
        book = conn.execute('SELECT total_pages FROM documents WHERE id = %s FOR NO KEY UPDATE', (document_id,)).fetchone()
        if book is None:
            return 0
        conn.execute('DELETE FROM page_readings WHERE document_id = %s', (document_id,))
        # Books from before the queue have no rows yet. Their graph stays as it is.
        conn.execute(
            """
            INSERT INTO ingestion_pages (document_id, page_number, embed_status, graph_status)
            SELECT %s::uuid, n, 'pending', 'done' FROM generate_series(1, %s::int) AS n
            WHERE NOT EXISTS (SELECT 1 FROM ingestion_pages WHERE document_id = %s)
            """,
            (document_id, book['total_pages'], document_id),
        )
        conn.execute(
            """
            UPDATE ingestion_pages SET embed_status = 'pending', embed_tries = 0
            WHERE document_id = %s AND embed_status IN ('done', 'failed')
            """,
            (document_id,),
        )
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM ingestion_pages WHERE document_id = %s AND embed_status = 'pending'", (document_id,)
        ).fetchone()
    return int(row['n'])


async def read_again(document_id: str) -> int:
    """Queue every studied page of a book once more. Returns how many pages wait.

    The old text, vectors and figures stay in use until a page's new ones are saved, and
    the concept graph is left alone, so no model is paid to read the book a second time.
    """
    if using_postgres():
        return await asyncio.to_thread(_read_again, document_id)
    book = memory.documents.get(document_id)
    if book is None:
        return 0
    for key in [key for key in memory.readings if key[0] == document_id]:
        del memory.readings[key]
    rows = memory.pages.get(document_id)
    if not rows:
        _Memory().set_pages(document_id, book['total_pages'], [], None, [])
        rows = memory.pages.get(document_id, {})
        for row in rows.values():
            row['graph_status'] = 'done'
    for row in rows.values():
        if row['embed_status'] in ('done', 'failed'):
            row.update(embed_status='pending', embed_tries=0)
    return sum(row['embed_status'] == 'pending' for row in rows.values())


# ---------------------------------------------------------------- pages that came out the same


def _keep_if_same(page: EmbeddedPage, model: str) -> bool:
    claim = page.claim
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT c.chunk_id, c.content FROM chunks c
            JOIN chunk_embeddings v ON v.chunk_id = c.chunk_id AND v.model = %s
            WHERE c.document_id = %s AND c.page_number = %s
            """,
            (model, claim.document_id, claim.page_number),
        ).fetchall()
        if not rows or {row['chunk_id']: row['content'] for row in rows} != _contents(page):
            return False
        return _Postgres._finish(conn, claim, "embed_status = 'done'")


def _contents(page: EmbeddedPage) -> dict[str, str]:
    return {chunk['chunk_id']: chunk['content'] for chunk in page.chunks}


async def keep_if_same(page: EmbeddedPage, model: str) -> bool:
    """Finish a page whose stored chunks and vectors are already right, without embedding it again."""
    if using_postgres():
        return await asyncio.to_thread(_keep_if_same, page, model)
    claim = page.claim
    stored = {
        chunk['chunk_id']: chunk['content']
        for chunk in memory.chunks
        if (chunk['document_id'], chunk['page_number']) == (claim.document_id, claim.page_number)
    }
    row = _Memory._held(claim)
    if row is None or not stored or stored != _contents(page):
        return False
    row.update(embed_status='done', last_error=None, lease_token=None, lease_until=None)
    return True
