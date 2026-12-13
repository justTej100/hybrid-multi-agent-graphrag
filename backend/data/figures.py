from __future__ import annotations

"""What the slow reader made of each page, and the pictures it cut out. The image files are in extraction/images.py.

A page has a row in page_readings once a worker found that it needs the reader: 'read' with
its new text, or 'plain' as long as it has its ordinary text. While `missed` is set the page
is still to be read. Pages without equations, figures or tables have no row. Saving follows
the rules of the queue (data/pages.py): only the worker that holds the page may do it.
"""

import asyncio
from typing import Any

from data import memory
from data.connection import connect, fetch_all, fetch_one, using_postgres
from data.pages import Claim, EmbeddedPage, _Memory, _Postgres

# A page is brought back by itself for this many runs without a working reader. After that it
# waits for a run that has one, or for the admin.
MAX_MISSED = 3
_COLUMNS = 'id::text AS id, document_id::text AS document_id, page_number, position, kind, caption, storage_path, width, height, bytes'


def public(row: dict[str, Any]) -> dict[str, Any]:
    """What the browser gets to know about a figure."""
    return {key: row[key] for key in ('id', 'kind', 'caption', 'page_number', 'document_id', 'width', 'height')}


# ---------------------------------------------------------------- saving


def _holds(conn, claim: Claim) -> bool:
    if not conn.execute('SELECT 1 FROM documents WHERE id = %s FOR KEY SHARE', (claim.document_id,)).fetchone():
        return False
    held = conn.execute(
        'SELECT 1 FROM ingestion_pages WHERE document_id = %s AND page_number = %s AND lease_token = %s FOR UPDATE',
        (claim.document_id, claim.page_number, claim.token),
    )
    return held.fetchone() is not None


def _save_reading(claim: Claim, text: str | None, figures: list[dict]) -> list[str] | None:
    key = (claim.document_id, claim.page_number)
    with connect() as conn:
        if not _holds(conn, claim):
            return None
        conn.execute(
            """
            INSERT INTO page_readings (document_id, page_number, outcome, content) VALUES (%s, %s, %s, %s)
            ON CONFLICT (document_id, page_number)
            DO UPDATE SET outcome = EXCLUDED.outcome, content = EXCLUDED.content, created_at = NOW(), missed = NULL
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
    memory.unread.pop(key, None)
    old = [row for row in memory.figures if (row['document_id'], row['page_number']) == key]
    memory.figures[:] = [row for row in memory.figures if row not in old] + [dict(row) for row in figures]
    return [row['storage_path'] for row in old]


def _not_read(claim: Claim, missed: bool) -> None:
    with connect() as conn:
        if _holds(conn, claim):
            conn.execute(
                """
                INSERT INTO page_readings AS r (document_id, page_number, outcome, missed)
                VALUES (%(book)s, %(page)s, 'plain', CASE WHEN %(missed)s::boolean THEN 1 END)
                ON CONFLICT (document_id, page_number)
                DO UPDATE SET missed = CASE WHEN %(missed)s::boolean THEN COALESCE(r.missed, 0) + 1 END
                """,
                {'book': claim.document_id, 'page': claim.page_number, 'missed': missed},
            )


async def not_read(claim: Claim, missed: bool) -> None:
    """The page keeps the text and figures it has. `missed`: no reader was working, so it is still to be read."""
    if using_postgres():
        await asyncio.to_thread(_not_read, claim, missed)
    elif _Memory._held(claim) is not None:
        key = (claim.document_id, claim.page_number)
        memory.readings.setdefault(key, None)
        count = memory.unread.pop(key, 0)
        if missed:
            memory.unread[key] = count + 1


async def was_the_reader(claims: list[Claim]) -> None:
    """These pages were settled as failed, but it turned out that the reader was broken. They are still to be read."""
    keys = [(claim.document_id, claim.page_number) for claim in claims]
    if not using_postgres():
        memory.unread.update({key: 1 for key in keys if key in memory.readings and key not in memory.unread})
        return
    books, numbers = zip(*keys)
    await asyncio.to_thread(
        _run_sql,
        """
        UPDATE page_readings SET missed = 1
        WHERE missed IS NULL AND (document_id, page_number) IN (SELECT * FROM unnest(%s::uuid[], %s::int[]))
        """,
        (list(books), list(numbers)),
    )


def _run_sql(sql: str, values: tuple | dict) -> int:
    with connect() as conn:
        return conn.execute(sql, values).rowcount


# ---------------------------------------------------------------- pages still to be read


def _sync_unread(document_id: str, found: list[int]) -> set[int]:
    with connect() as conn:
        if not conn.execute('SELECT 1 FROM documents WHERE id = %s FOR KEY SHARE', (document_id,)).fetchone():
            return set()
        conn.execute(
            """
            INSERT INTO page_readings (document_id, page_number, outcome, missed)
            SELECT document_id, page_number, 'plain', 0 FROM ingestion_pages
            WHERE document_id = %s AND embed_status = 'pending' AND page_number = ANY(%s::int[])
            ON CONFLICT DO NOTHING
            """,
            (document_id, found),
        )
        conn.execute(
            'UPDATE page_readings SET missed = NULL WHERE document_id = %s AND missed IS NOT NULL AND NOT (page_number = ANY(%s::int[]))',
            (document_id, found),
        )
        rows = conn.execute(
            'SELECT page_number FROM page_readings WHERE document_id = %s AND missed IS NULL', (document_id,)
        ).fetchall()
    return {row['page_number'] for row in rows}


async def sync_unread(document_id: str, found: list[int]) -> set[int]:
    """Note which waiting pages need the reader (`found` is what it looks for now), so the admin can see them.
    Returns the pages that are settled already."""
    if using_postgres():
        return await asyncio.to_thread(_sync_unread, document_id, found)
    for number, row in memory.pages.get(document_id, {}).items():
        key = (document_id, number)
        if number not in found:
            memory.unread.pop(key, None)
        elif row['embed_status'] == 'pending' and key not in memory.readings:
            memory.readings[key], memory.unread[key] = None, 0
    return {page for book, page in memory.readings if book == document_id and (book, page) not in memory.unread}


# A page of a finished book that is still to be read. The first %s: also after MAX_MISSED runs.
_UNREAD = f"""
    r.document_id = p.document_id AND r.page_number = p.page_number AND d.id = p.document_id
    AND r.missed IS NOT NULL AND p.embed_status = 'done' AND d.status = 'ready' AND d.manual_for IS NULL
    AND (%s::boolean OR r.missed < {MAX_MISSED})
"""


def _unread_in_memory(always: bool) -> list[dict[str, Any]]:
    found = []
    for (book, page), missed in memory.unread.items():
        document, row = memory.documents.get(book), memory.pages.get(book, {}).get(page)
        ready = document and document['status'] == 'ready' and not document.get('manual_for')
        if ready and row and row['embed_status'] == 'done' and (always or missed < MAX_MISSED):
            found.append(row)
    return found


async def has_unread() -> bool:
    """Whether pages of finished books are worth a run of their own, because the reader was missing before."""
    if not using_postgres():
        return bool(_unread_in_memory(False))
    sql = f'SELECT EXISTS (SELECT 1 FROM ingestion_pages p, page_readings r, documents d WHERE {_UNREAD}) AS found'
    return bool((await asyncio.to_thread(fetch_one, sql, (False,)))['found'])


async def requeue_unread(always: bool) -> int:
    """Queue pages of finished books that are still to be read. `always`: also those missed too often to try by themselves."""
    if using_postgres():
        sql = f"UPDATE ingestion_pages p SET embed_status = 'pending', embed_tries = 0 FROM page_readings r, documents d WHERE {_UNREAD}"
        return await asyncio.to_thread(_run_sql, sql, (always,))
    rows = _unread_in_memory(always)
    for row in rows:
        row.update(embed_status='pending', embed_tries=0)
    return len(rows)


# ---------------------------------------------------------------- reading


async def readings(document_id: str) -> dict[int, str | None]:
    """Every page of this book that needs the reader: its text, or None where it has its ordinary text."""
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
    """Per book, for the admin: its pages with equations, figures or tables, each counted once, and its figures.

    pages_read: read. pages_waiting: still to be read. pages_missed: the same, but the reader was not working
    in an earlier run. pages_plain: the reader failed on the page itself. All other pages never needed it.
    """
    if using_postgres():
        rows = await asyncio.to_thread(
            fetch_all,
            """
            SELECT r.document_id::text AS document_id, r.pages_read, r.pages_waiting, r.pages_missed, r.pages_plain,
                   COALESCE(f.figures, 0) AS figures, COALESCE(f.bytes, 0)::bigint AS bytes
            FROM (
                SELECT document_id, COUNT(*) FILTER (WHERE missed IS NULL AND outcome = 'read') AS pages_read,
                       COUNT(*) FILTER (WHERE missed = 0) AS pages_waiting,
                       COUNT(*) FILTER (WHERE missed > 0) AS pages_missed,
                       COUNT(*) FILTER (WHERE missed IS NULL AND outcome = 'plain') AS pages_plain
                FROM page_readings GROUP BY document_id
            ) r
            LEFT JOIN (SELECT document_id, COUNT(*) AS figures, SUM(bytes) AS bytes FROM figures GROUP BY document_id) f
                ON f.document_id = r.document_id
            """,
        )
        return {row.pop('document_id'): row for row in rows}
    found: dict[str, dict[str, int]] = {}
    names = ('pages_read', 'pages_waiting', 'pages_missed', 'pages_plain', 'figures', 'bytes')
    for key, text in memory.readings.items():
        row = found.setdefault(key[0], dict.fromkeys(names, 0))
        missed = memory.unread.get(key)
        settled = 'pages_plain' if text is None else 'pages_read'
        row[settled if missed is None else 'pages_missed' if missed else 'pages_waiting'] += 1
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
        memory.unread.pop((document_id, number), None)
    return [row['storage_path'] for row in gone]


def forget_in_memory(document_id: str) -> None:
    memory.figures[:] = [row for row in memory.figures if row['document_id'] != document_id]
    for key in [key for key in memory.readings if key[0] == document_id]:
        del memory.readings[key]
        memory.unread.pop(key, None)


def _read_again(document_id: str, only_failed: bool) -> int:
    with connect() as conn:
        book = conn.execute('SELECT total_pages FROM documents WHERE id = %s FOR NO KEY UPDATE', (document_id,)).fetchone()
        if book is None:
            return 0
        asked = conn.execute(
            """
            UPDATE page_readings SET missed = 0
            WHERE document_id = %s AND (NOT %s::boolean OR outcome = 'plain' OR missed IS NOT NULL)
            RETURNING page_number
            """,
            (document_id, only_failed),
        ).fetchall()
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
              AND (NOT %s::boolean OR page_number = ANY(%s::int[]))
            """,
            (document_id, only_failed, [row['page_number'] for row in asked]),
        )
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM ingestion_pages WHERE document_id = %s AND embed_status = 'pending'", (document_id,)
        ).fetchone()
    return int(row['n'])


async def read_again(document_id: str, only_failed: bool = False) -> int:
    """Queue every studied page of a book once more, or only those the reader did not manage. Returns how many pages wait.

    The old text, vectors and figures stay in use until a page's new ones are saved, even when reading fails, and
    the concept graph is left alone, so no model is paid to read the book a second time.
    """
    if using_postgres():
        return await asyncio.to_thread(_read_again, document_id, only_failed)
    book = memory.documents.get(document_id)
    if book is None:
        return 0
    mine = [key for key in memory.readings if key[0] == document_id]
    asked = [key for key in mine if not only_failed or memory.readings[key] is None or key in memory.unread]
    memory.unread.update(dict.fromkeys(asked, 0))
    rows = memory.pages.get(document_id)
    if not rows:
        _Memory().set_pages(document_id, book['total_pages'], [], None, [])
        rows = memory.pages.get(document_id, {})
        for row in rows.values():
            row['graph_status'] = 'done'
    for number, row in rows.items():
        if row['embed_status'] in ('done', 'failed') and (not only_failed or (document_id, number) in asked):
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
