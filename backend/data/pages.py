from __future__ import annotations

"""The ingestion queue: one row per page of every book, saying what is done and what is left.

Postgres is the queue. A worker claims pages with FOR UPDATE SKIP LOCKED, so two
workers never get the same one, and holds them on a lease. Each result is saved
in the same transaction that marks its page finished, and only while the lease
is still the worker's own. So a page is never half done, a crashed worker's
pages come back when the lease runs out, and work on a deleted or skipped page
is thrown away instead of bringing it back.

Two stages: 'embed' (chunks and vectors) and then 'graph' (concepts). A book is
ready to study once no page is waiting for the first.

Lock order, to avoid deadlocks: the document row, then page rows, then the graph, then exercises.
"""

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from data import exercises, graph, memory
from data.chunks import insert_chunks, remember_chunks
from data.connection import connect, fetch_all, fetch_one, using_postgres

MAX_TRIES = 3
CRASHED = 'The worker stopped while it was on this page'
ALL_FAILED = 'No page of this book could be processed.'
NOTHING_TO_DO = 'Every page is skipped, so there is nothing to study.'
STAGES = ('embed', 'graph')


@dataclass(frozen=True)
class Claim:
    """One page this worker holds."""

    document_id: str
    page_number: int
    token: str


@dataclass
class EmbeddedPage:
    claim: Claim
    chunks: list[dict[str, Any]] = field(default_factory=list)
    vectors: list[list[float]] = field(default_factory=list)


def _waiting(stage: str) -> str:
    """SQL: page p still needs this stage."""
    if stage == 'embed':
        return "p.embed_status = 'pending'"
    return "p.embed_status = 'done' AND p.graph_status = 'pending'"


def _due(stage: str) -> str:
    """SQL: page p still needs this stage and has tries left."""
    return f'{_waiting(stage)} AND p.{stage}_tries < {MAX_TRIES}'


# ---------------------------------------------------------------- Postgres


class _Postgres:
    def claim(self, stage: str, limit: int, seconds: float, skip: list[str]) -> list[Claim]:
        token = str(uuid.uuid4())
        rows = fetch_all(
            f"""
            WITH picked AS (
                SELECT p.document_id, p.page_number
                FROM ingestion_pages p
                JOIN documents d ON d.id = p.document_id
                WHERE {_due(stage)}
                  AND d.status <> 'error'
                  AND (p.lease_until IS NULL OR p.lease_until <= NOW())
                  AND NOT (p.document_id = ANY(%(skip)s::uuid[]))
                ORDER BY d.status = 'ready', d.uploaded_at, p.document_id, p.page_number
                LIMIT %(limit)s
                FOR UPDATE OF p SKIP LOCKED
            )
            UPDATE ingestion_pages p
            SET lease_token = %(token)s::uuid,
                lease_until = NOW() + make_interval(secs => %(seconds)s),
                {stage}_tries = p.{stage}_tries + 1
            FROM picked
            WHERE p.document_id = picked.document_id AND p.page_number = picked.page_number
            RETURNING p.document_id, p.page_number
            """,
            {'skip': skip, 'limit': limit, 'token': token, 'seconds': float(seconds)},
        )
        return sorted(
            (Claim(str(row['document_id']), row['page_number'], token) for row in rows),
            key=lambda claim: (claim.document_id, claim.page_number),
        )

    def seconds_until_due(self, stage: str, skip: list[str]) -> float | None:
        row = fetch_one(
            f"""
            SELECT EXTRACT(EPOCH FROM MIN(p.lease_until) - NOW())::float8 AS seconds
            FROM ingestion_pages p
            JOIN documents d ON d.id = p.document_id
            WHERE {_waiting(stage)} AND d.status <> 'error' AND p.lease_until > NOW()
              AND NOT (p.document_id = ANY(%s::uuid[]))
            """,
            (skip,),
        )
        return row['seconds']

    @staticmethod
    def _finish(conn, claim: Claim, changes: str, values: tuple = ()) -> bool:
        """Mark the page finished if this worker still holds it and the book still exists."""
        if not conn.execute('SELECT 1 FROM documents WHERE id = %s FOR KEY SHARE', (claim.document_id,)).fetchone():
            return False
        updated = conn.execute(
            f"""
            UPDATE ingestion_pages
            SET {changes}, last_error = NULL, lease_token = NULL, lease_until = NULL
            WHERE document_id = %s AND page_number = %s AND lease_token = %s
            """,
            (*values, claim.document_id, claim.page_number, claim.token),
        )
        return updated.rowcount == 1

    def save_embedded(self, pages: list[EmbeddedPage], model: str | None) -> int:
        saved = 0
        with connect() as conn:
            for page in sorted(pages, key=lambda page: (page.claim.document_id, page.claim.page_number)):
                # A blank page has nothing for the graph either.
                changes = "embed_status = 'done'" + ('' if page.chunks else ", graph_status = 'done'")
                if not self._finish(conn, page.claim, changes):
                    continue
                conn.execute(
                    'DELETE FROM chunks WHERE document_id = %s AND page_number = %s',
                    (page.claim.document_id, page.claim.page_number),
                )
                if page.chunks:
                    insert_chunks(conn, page.claim.document_id, page.chunks, page.vectors, model or '')
                saved += 1
        return saved

    def save_graph(self, claim: Claim, entities: list[dict], edges: list[dict], builder: str) -> bool:
        with connect() as conn:
            if not self._finish(conn, claim, "graph_status = 'done', graph_builder = %s", (builder,)):
                return False
            graph.write_page(conn, claim.document_id, claim.page_number, entities, edges)
        return True

    def fail(self, claim: Claim, stage: str, message: str, wait: float) -> None:
        with connect() as conn:
            conn.execute(
                f"""
                UPDATE ingestion_pages
                SET last_error = %s,
                    {stage}_status = CASE WHEN {stage}_tries >= {MAX_TRIES} THEN 'failed' ELSE 'pending' END,
                    lease_token = NULL,
                    lease_until = NOW() + make_interval(secs => %s::float8 * {stage}_tries * {stage}_tries)
                WHERE document_id = %s AND page_number = %s AND lease_token = %s
                """,
                (message, float(wait), claim.document_id, claim.page_number, claim.token),
            )

    def release(self, claims: list[Claim], stage: str) -> None:
        with connect() as conn, conn.cursor() as cur:
            cur.executemany(
                f"""
                UPDATE ingestion_pages
                SET {stage}_tries = GREATEST({stage}_tries - 1, 0), lease_token = NULL, lease_until = NULL
                WHERE document_id = %s AND page_number = %s AND lease_token = %s
                """,
                [(claim.document_id, claim.page_number, claim.token) for claim in claims],
            )

    def settle(self) -> None:
        with connect() as conn:
            for stage in STAGES:
                conn.execute(
                    f"""
                    UPDATE ingestion_pages
                    SET {stage}_status = 'failed', lease_token = NULL, last_error = COALESCE(last_error, %s)
                    WHERE {stage}_status = 'pending' AND {stage}_tries >= {MAX_TRIES}
                      AND (lease_until IS NULL OR lease_until <= NOW())
                    """,
                    (CRASHED,),
                )
        with connect() as conn:
            conn.execute(
                """
                UPDATE documents d
                SET status = CASE WHEN p.done > 0 OR p.is_manual THEN 'ready' ELSE 'error' END,
                    error_message = CASE WHEN p.done > 0 OR p.is_manual THEN NULL WHEN p.failed > 0 THEN %s ELSE %s END
                FROM (
                    SELECT document_id,
                           -- A solution manual has nothing to embed. It is ready as it is.
                           BOOL_OR(is_solutions) AND EXISTS (
                               SELECT 1 FROM documents m WHERE m.id = document_id AND m.manual_for IS NOT NULL
                           ) AS is_manual,
                           COUNT(*) FILTER (WHERE embed_status = 'pending') AS waiting,
                           COUNT(*) FILTER (WHERE embed_status = 'done') AS done,
                           COUNT(*) FILTER (WHERE embed_status = 'failed') AS failed
                    FROM ingestion_pages GROUP BY document_id
                ) p
                WHERE p.document_id = d.id AND d.status = 'processing' AND p.waiting = 0
                """,
                (ALL_FAILED, NOTHING_TO_DO),
            )

    def graph_not_built(self) -> int:
        with connect() as conn:
            return conn.execute(
                """
                UPDATE ingestion_pages SET graph_status = 'not_built'
                WHERE embed_status = 'done' AND graph_status = 'pending' AND lease_token IS NULL
                """
            ).rowcount

    def has_waiting(self) -> bool:
        row = fetch_one(
            f"""
            SELECT EXISTS (
                SELECT 1 FROM ingestion_pages p JOIN documents d ON d.id = p.document_id
                WHERE d.status <> 'error' AND (({_waiting('embed')}) OR ({_waiting('graph')}))
            ) AS waiting
            """
        )
        return bool(row['waiting'])

    def books_to_open(self) -> list[str]:
        rows = fetch_all(
            """
            SELECT d.id::text AS id FROM documents d
            WHERE d.status = 'processing' AND d.storage_path <> ''
              AND NOT EXISTS (SELECT 1 FROM ingestion_pages p WHERE p.document_id = d.id)
            ORDER BY d.uploaded_at
            """
        )
        return [row['id'] for row in rows]

    def set_pages(
        self, document_id: str, count: int, skipped: list[int], scan_warning: bool | None, solutions: list[int]
    ) -> bool:
        with connect() as conn:
            found = conn.execute(
                """
                UPDATE documents
                SET total_pages = %s, has_scan_warning = COALESCE(%s::boolean, has_scan_warning)
                WHERE id = %s RETURNING manual_for
                """,
                (count, scan_warning, document_id),
            ).fetchone()
            if found is None:
                return False
            if found['manual_for']:
                solutions = [number for number in range(1, count + 1) if number not in skipped]
            conn.execute(
                'DELETE FROM ingestion_pages WHERE document_id = %s AND page_number > %s', (document_id, count)
            )
            conn.execute(
                """
                INSERT INTO ingestion_pages (document_id, page_number, embed_status, graph_status, is_solutions)
                SELECT %(id)s::uuid, n, s.state, s.state, n = ANY(%(solutions)s::int[])
                FROM generate_series(1, %(count)s::int) AS n,
                     LATERAL (SELECT CASE WHEN n = ANY(%(left_out)s::int[]) THEN 'skipped' ELSE 'pending' END AS state) s
                ON CONFLICT DO NOTHING
                """,
                {'id': document_id, 'count': count, 'left_out': [*skipped, *solutions], 'solutions': solutions},
            )
        return True

    def book_failed(self, document_id: str, message: str, final: bool) -> None:
        with connect() as conn:
            book = conn.execute(
                'SELECT status, ingest_tries FROM documents WHERE id = %s FOR NO KEY UPDATE', (document_id,)
            ).fetchone()
            if book is None:
                return
            tries = book['ingest_tries'] + 1
            give_up = final or tries >= MAX_TRIES
            if give_up and book['status'] == 'ready':
                for stage in STAGES:
                    conn.execute(
                        f"""
                        UPDATE ingestion_pages p
                        SET {stage}_status = 'failed', last_error = %s, lease_token = NULL, lease_until = NULL
                        WHERE p.document_id = %s AND {_waiting(stage)}
                        """,
                        (message, document_id),
                    )
                conn.execute('UPDATE documents SET ingest_tries = 0 WHERE id = %s', (document_id,))
                return
            conn.execute(
                'UPDATE documents SET ingest_tries = %s, error_message = %s, status = %s WHERE id = %s',
                (tries, message, 'error' if give_up else book['status'], document_id),
            )

    def set_note(self, note: str | None, stage: str | None) -> None:
        with connect() as conn:
            if stage is None:
                conn.execute('UPDATE documents SET ingest_note = %s WHERE ingest_note IS NOT NULL', (note,))
                return
            conn.execute(
                f"""
                UPDATE documents d SET ingest_note = %s
                WHERE d.status <> 'error'
                  AND EXISTS (SELECT 1 FROM ingestion_pages p WHERE p.document_id = d.id AND {_waiting(stage)})
                """,
                (note,),
            )

    def requeue(self, document_id: str, failed: bool) -> bool:
        with connect() as conn:
            found = conn.execute(
                """
                UPDATE documents
                SET ingest_note = NULL,
                    ingest_tries = CASE WHEN %(failed)s::boolean THEN 0 ELSE ingest_tries END,
                    error_message = CASE WHEN %(failed)s::boolean THEN NULL ELSE error_message END,
                    status = CASE WHEN %(failed)s::boolean AND status = 'error' THEN 'processing' ELSE status END
                WHERE id = %(id)s
                """,
                {'failed': failed, 'id': document_id},
            )
            if not found.rowcount:
                return False
            # Stop waiting between tries, and build a graph that had no key last time.
            conn.execute(
                """
                UPDATE ingestion_pages
                SET lease_until = CASE WHEN lease_token IS NULL THEN NULL ELSE lease_until END,
                    graph_status = CASE WHEN graph_status = 'not_built' THEN 'pending' ELSE graph_status END
                WHERE document_id = %s
                """,
                (document_id,),
            )
            for stage in STAGES if failed else ():
                conn.execute(
                    f"""
                    UPDATE ingestion_pages
                    SET {stage}_status = 'pending', {stage}_tries = 0, last_error = NULL,
                        lease_token = NULL, lease_until = NULL
                    WHERE document_id = %s AND {stage}_status = 'failed'
                    """,
                    (document_id,),
                )
        return True

    def set_skipped(self, document_id: str, skipped: list[int], solutions: list[int]) -> None:
        with connect() as conn:
            book = conn.execute(
                'SELECT manual_for FROM documents WHERE id = %s FOR NO KEY UPDATE', (document_id,)
            ).fetchone()
            if book is None:
                return
            if book['manual_for']:
                rows = conn.execute('SELECT page_number FROM ingestion_pages WHERE document_id = %s', (document_id,))
                solutions = [row['page_number'] for row in rows if row['page_number'] not in skipped]
            conn.execute(
                'UPDATE ingestion_pages SET is_solutions = page_number = ANY(%s::int[]) WHERE document_id = %s',
                (solutions, document_id),
            )
            skipped = [*skipped, *solutions]
            conn.execute(
                """
                UPDATE ingestion_pages
                SET embed_status = 'pending', graph_status = 'pending', embed_tries = 0, graph_tries = 0
                WHERE document_id = %s AND embed_status = 'skipped' AND NOT (page_number = ANY(%s::int[]))
                """,
                (document_id, skipped),
            )
            # Clearing the lease makes a worker that is on the page right now throw its result away.
            left_out = conn.execute(
                """
                UPDATE ingestion_pages
                SET embed_status = 'skipped', graph_status = 'skipped', graph_builder = NULL, last_error = NULL,
                    lease_token = NULL, lease_until = NULL
                WHERE document_id = %s AND embed_status <> 'skipped' AND page_number = ANY(%s::int[])
                RETURNING page_number
                """,
                (document_id, skipped),
            ).fetchall()
            pages = [row['page_number'] for row in left_out]
            if pages:
                conn.execute(
                    'DELETE FROM chunks WHERE document_id = %s AND page_number = ANY(%s::int[])', (document_id, pages)
                )
                graph.delete_pages(conn, document_id, pages)
            # settle() decides again whether the book is ready, unless it can already be studied.
            conn.execute(
                """
                UPDATE documents d SET status = 'processing', error_message = NULL
                WHERE d.id = %s AND NOT (d.status = 'ready' AND EXISTS (
                    SELECT 1 FROM ingestion_pages p WHERE p.document_id = d.id AND p.embed_status = 'done'))
                """,
                (document_id,),
            )
            exercises.want(conn, book['manual_for'] or document_id)

    def notable(self, document_id: str | None) -> list[dict[str, Any]]:
        return fetch_all(
            """
            SELECT document_id::text AS document_id, page_number, embed_status, graph_status, is_solutions, last_error
            FROM ingestion_pages
            WHERE (%(id)s::uuid IS NULL OR document_id = %(id)s::uuid)
              AND (embed_status IN ('failed', 'skipped') OR graph_status = 'failed')
            ORDER BY document_id, page_number
            """,
            {'id': document_id},
        )

    def counts(self) -> list[dict[str, Any]]:
        return fetch_all(
            """
            SELECT document_id::text AS document_id,
                   COUNT(*) FILTER (WHERE embed_status <> 'skipped') AS pages,
                   COUNT(*) FILTER (WHERE embed_status = 'skipped' AND NOT is_solutions) AS skipped,
                   COUNT(*) FILTER (WHERE is_solutions) AS solutions,
                   COUNT(*) FILTER (WHERE embed_status = 'done') AS embedded,
                   COUNT(*) FILTER (WHERE embed_status = 'pending') AS embed_left,
                   COUNT(*) FILTER (WHERE embed_status = 'done' AND graph_status = 'done') AS graph_built,
                   COUNT(*) FILTER (WHERE embed_status = 'done' AND graph_status = 'pending') AS graph_left,
                   COUNT(*) FILTER (WHERE graph_status = 'not_built') AS graph_not_built,
                   COUNT(*) FILTER (WHERE graph_builder = 'free') AS graph_free,
                   COUNT(*) FILTER (WHERE embed_status = 'failed' OR graph_status = 'failed') AS failed,
                   COALESCE(BOOL_OR(lease_token IS NOT NULL AND lease_until > NOW()), false) AS active
            FROM ingestion_pages
            GROUP BY document_id
            """
        )


# ---------------------------------------------------------------- memory


class _Memory:
    """The same queue without a database, for one process. Mirrors _Postgres method for method."""

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _books(stage: str, skip: list[str]):
        """Every page still waiting for this stage: books nobody can study yet first, then the oldest."""
        for book in sorted(memory.documents.values(), key=lambda book: (book['status'] == 'ready', book['uploaded_at'])):
            if book['status'] == 'error' or book['id'] in skip:
                continue
            for number, row in sorted(memory.pages.get(book['id'], {}).items()):
                if row[f'{stage}_status'] == 'pending' and (stage == 'embed' or row['embed_status'] == 'done'):
                    yield book['id'], number, row

    def claim(self, stage: str, limit: int, seconds: float, skip: list[str]) -> list[Claim]:
        now, token, claims = self._now(), str(uuid.uuid4()), []
        for document_id, number, row in self._books(stage, skip):
            if len(claims) >= limit:
                break
            if row[f'{stage}_tries'] >= MAX_TRIES or (row['lease_until'] and row['lease_until'] > now):
                continue
            row.update(lease_token=token, lease_until=now + timedelta(seconds=seconds))
            row[f'{stage}_tries'] += 1
            claims.append(Claim(document_id, number, token))
        return claims

    def seconds_until_due(self, stage: str, skip: list[str]) -> float | None:
        now = self._now()
        times = [row['lease_until'] for *_, row in self._books(stage, skip) if row['lease_until']]
        later = [(time - now).total_seconds() for time in times if time > now]
        return min(later) if later else None

    @staticmethod
    def _held(claim: Claim) -> dict | None:
        row = memory.pages.get(claim.document_id, {}).get(claim.page_number)
        return row if row and row['lease_token'] == claim.token and claim.document_id in memory.documents else None

    def save_embedded(self, pages: list[EmbeddedPage], model: str | None) -> int:
        saved = 0
        for page in pages:
            row = self._held(page.claim)
            if row is None:
                continue
            row.update(embed_status='done', last_error=None, lease_token=None, lease_until=None)
            key = (page.claim.document_id, page.claim.page_number)
            memory.chunks[:] = [chunk for chunk in memory.chunks if (chunk['document_id'], chunk['page_number']) != key]
            if page.chunks:
                remember_chunks(page.claim.document_id, page.chunks)
            else:
                row['graph_status'] = 'done'
            saved += 1
        return saved

    def save_graph(self, claim: Claim, entities: list[dict], edges: list[dict], builder: str) -> bool:
        row = self._held(claim)
        if row is None:
            return False
        graph.get_store().save_page(claim.document_id, claim.page_number, entities, edges)
        row.update(graph_status='done', graph_builder=builder, last_error=None, lease_token=None, lease_until=None)
        return True

    def fail(self, claim: Claim, stage: str, message: str, wait: float) -> None:
        row = self._held(claim)
        if row is None:
            return
        tries = row[f'{stage}_tries']
        row.update(last_error=message, lease_token=None, lease_until=self._now() + timedelta(seconds=wait * tries**2))
        if tries >= MAX_TRIES:
            row[f'{stage}_status'] = 'failed'

    def release(self, claims: list[Claim], stage: str) -> None:
        for claim in claims:
            row = self._held(claim)
            if row is not None:
                row.update(lease_token=None, lease_until=None)
                row[f'{stage}_tries'] = max(0, row[f'{stage}_tries'] - 1)

    def settle(self) -> None:
        now = self._now()
        for document_id, rows in memory.pages.items():
            for row in rows.values():
                free = not row['lease_until'] or row['lease_until'] <= now
                for stage in STAGES:
                    if row[f'{stage}_status'] == 'pending' and row[f'{stage}_tries'] >= MAX_TRIES and free:
                        row.update({f'{stage}_status': 'failed', 'lease_token': None})
                        row['last_error'] = row['last_error'] or CRASHED
            book = memory.documents.get(document_id)
            states = {row['embed_status'] for row in rows.values()}
            if not book or book['status'] != 'processing' or not states or 'pending' in states:
                continue
            is_manual = book.get('manual_for') and any(row['is_solutions'] for row in rows.values())
            if 'done' in states or is_manual:
                book.update(status='ready', error_message=None)
            else:
                book.update(status='error', error_message=ALL_FAILED if 'failed' in states else NOTHING_TO_DO)

    def graph_not_built(self) -> int:
        changed = 0
        for rows in memory.pages.values():
            for row in rows.values():
                if row['embed_status'] == 'done' and row['graph_status'] == 'pending' and not row['lease_token']:
                    row['graph_status'] = 'not_built'
                    changed += 1
        return changed

    def has_waiting(self) -> bool:
        return any(True for stage in STAGES for _ in self._books(stage, []))

    def books_to_open(self) -> list[str]:
        return [
            book['id']
            for book in memory.documents.values()
            if book['status'] == 'processing' and book['storage_path'] and not memory.pages.get(book['id'])
        ]

    def set_pages(
        self, document_id: str, count: int, skipped: list[int], scan_warning: bool | None, solutions: list[int]
    ) -> bool:
        book = memory.documents.get(document_id)
        if book is None:
            return False
        book['total_pages'] = count
        if scan_warning is not None:
            book['has_scan_warning'] = scan_warning
        if book.get('manual_for'):
            solutions = [number for number in range(1, count + 1) if number not in skipped]
        rows = memory.pages.setdefault(document_id, {})
        for number in [number for number in rows if number > count]:
            del rows[number]
        for number in range(1, count + 1):
            state = 'skipped' if number in skipped or number in solutions else 'pending'
            rows.setdefault(
                number,
                {
                    'embed_status': state,
                    'graph_status': state,
                    'is_solutions': number in solutions,
                    'embed_tries': 0,
                    'graph_tries': 0,
                    'graph_builder': None,
                    'last_error': None,
                    'lease_token': None,
                    'lease_until': None,
                },
            )
        return True

    def book_failed(self, document_id: str, message: str, final: bool) -> None:
        book = memory.documents.get(document_id)
        if book is None:
            return
        tries = book.get('ingest_tries', 0) + 1
        give_up = final or tries >= MAX_TRIES
        if give_up and book['status'] == 'ready':
            for stage in STAGES:
                for owner, _, row in self._books(stage, []):
                    if owner == document_id:
                        row.update({f'{stage}_status': 'failed'}, last_error=message, lease_token=None, lease_until=None)
            book['ingest_tries'] = 0
            return
        book.update(ingest_tries=tries, error_message=message)
        if give_up:
            book['status'] = 'error'

    def set_note(self, note: str | None, stage: str | None) -> None:
        books = list(memory.documents) if stage is None else {book_id for book_id, *_ in self._books(stage, [])}
        for book_id in books:
            memory.documents[book_id]['ingest_note'] = note

    def requeue(self, document_id: str, failed: bool) -> bool:
        book = memory.documents.get(document_id)
        if book is None:
            return False
        book['ingest_note'] = None
        if failed:
            book.update(ingest_tries=0, error_message=None)
            if book['status'] == 'error':
                book['status'] = 'processing'
        for row in memory.pages.get(document_id, {}).values():
            if not row['lease_token']:
                row['lease_until'] = None
            if row['graph_status'] == 'not_built':
                row['graph_status'] = 'pending'
            for stage in STAGES if failed else ():
                if row[f'{stage}_status'] == 'failed':
                    row.update({f'{stage}_status': 'pending', f'{stage}_tries': 0})
                    row.update(last_error=None, lease_token=None, lease_until=None)
        return True

    def set_skipped(self, document_id: str, skipped: list[int], solutions: list[int]) -> None:
        rows = memory.pages.get(document_id, {})
        if memory.documents.get(document_id, {}).get('manual_for'):
            solutions = [number for number in rows if number not in skipped]
        for number, row in rows.items():
            row['is_solutions'] = number in solutions
        skipped = [*skipped, *solutions]
        left_out = []
        for number, row in rows.items():
            if row['embed_status'] == 'skipped' and number not in skipped:
                row.update(embed_status='pending', graph_status='pending', embed_tries=0, graph_tries=0)
            elif row['embed_status'] != 'skipped' and number in skipped:
                row.update(embed_status='skipped', graph_status='skipped', graph_builder=None, last_error=None)
                row.update(lease_token=None, lease_until=None)
                left_out.append(number)
        memory.chunks[:] = [
            chunk
            for chunk in memory.chunks
            if chunk['document_id'] != document_id or chunk['page_number'] not in left_out
        ]
        store = graph.get_store()
        if store is not None and left_out:
            store.delete_pages(document_id, left_out)
        book = memory.documents.get(document_id)
        studyable = any(row['embed_status'] == 'done' for row in rows.values())
        if book and not (book['status'] == 'ready' and studyable):
            book.update(status='processing', error_message=None)
        if book:
            exercises.want_in_memory(book.get('manual_for') or document_id)

    def notable(self, document_id: str | None) -> list[dict[str, Any]]:
        wanted = {document_id: memory.pages.get(document_id, {})} if document_id else memory.pages
        return [
            {
                'document_id': book_id,
                'page_number': number,
                **{key: row[key] for key in ('embed_status', 'graph_status', 'is_solutions', 'last_error')},
            }
            for book_id, rows in wanted.items()
            for number, row in sorted(rows.items())
            if row['embed_status'] in ('failed', 'skipped') or row['graph_status'] == 'failed'
        ]

    def counts(self) -> list[dict[str, Any]]:
        result = []
        now = self._now()
        for document_id, rows in memory.pages.items():
            pairs = [(row['embed_status'], row['graph_status']) for row in rows.values()]
            result.append(
                {
                    'document_id': document_id,
                    'pages': sum(embed != 'skipped' for embed, _ in pairs),
                    'skipped': sum(row['embed_status'] == 'skipped' and not row['is_solutions'] for row in rows.values()),
                    'solutions': sum(row['is_solutions'] for row in rows.values()),
                    'embedded': sum(embed == 'done' for embed, _ in pairs),
                    'embed_left': sum(embed == 'pending' for embed, _ in pairs),
                    'graph_built': sum(pair == ('done', 'done') for pair in pairs),
                    'graph_left': sum(pair == ('done', 'pending') for pair in pairs),
                    'graph_not_built': sum(state == 'not_built' for _, state in pairs),
                    'graph_free': sum(row['graph_builder'] == 'free' for row in rows.values()),
                    'failed': sum('failed' in pair for pair in pairs),
                    'active': any(bool(row['lease_token']) and row['lease_until'] > now for row in rows.values()),
                }
            )
        return result


# ---------------------------------------------------------------- the functions everything else calls


async def _run(method: str, *args) -> Any:
    if using_postgres():
        return await asyncio.to_thread(getattr(_Postgres(), method), *args)
    return getattr(_Memory(), method)(*args)


async def claim_pages(stage: str, limit: int, seconds: float, skip: set[str] | None = None) -> list[Claim]:
    """Take up to `limit` waiting pages for `seconds`: books nobody can study yet first, then the oldest. Counts as a try until released."""
    return await _run('claim', stage, limit, seconds, sorted(skip or ()))


async def seconds_until_due(stage: str, skip: set[str] | None = None) -> float | None:
    """How long until a page that is held or waiting between tries can be taken. None when there is none."""
    return await _run('seconds_until_due', stage, sorted(skip or ()))


async def save_embedded(pages: list[EmbeddedPage], model: str | None) -> int:
    """Store chunks and vectors and mark their pages done, together. Returns how many were still ours."""
    return await _run('save_embedded', pages, model)


async def save_graph(claim: Claim, entities: list[dict], edges: list[dict], builder: str = 'ai') -> bool:
    """Store one page's concepts and mark it done, together. False if the page was no longer ours."""
    return await _run('save_graph', claim, entities, edges, builder)


async def fail_page(claim: Claim, stage: str, message: str, wait: float = 0) -> None:
    """Record a failed try. The page waits (`wait` x tries squared seconds), or is marked failed after MAX_TRIES."""
    await _run('fail', claim, stage, message, wait)


async def release_pages(claims: list[Claim], stage: str) -> None:
    """Give pages back without counting a try."""
    if claims:
        await _run('release', claims, stage)


async def settle() -> None:
    """Fail pages whose worker kept dying, then mark books with nothing left to embed ready (or error)."""
    await _run('settle')


async def mark_graph_not_built() -> int:
    """Record that these pages have no graph because nothing could build it."""
    return await _run('graph_not_built')


async def books_to_open() -> list[str]:
    """Books whose pages have not been counted yet."""
    return await _run('books_to_open')


async def has_work() -> bool:
    """True when a worker would find something to do, now or once a lease runs out."""
    return bool(await books_to_open() or await exercises.due_matches()) or await _run('has_waiting')


async def set_pages(
    document_id: str,
    count: int,
    skipped: list[int] | None = None,
    scan_warning: bool | None = None,
    solutions: list[int] | None = None,
) -> bool:
    """Make the rows match the PDF's page count. Pages already listed keep their state. False if the book is gone."""
    return await _run('set_pages', str(document_id), count, list(skipped or []), scan_warning, list(solutions or []))


async def book_failed(document_id: str, message: str, final: bool = False) -> None:
    """Record that the PDF could not be opened. After MAX_TRIES (or when final) the book is an error.

    A book that is ready already stays ready, because students can still use the text it has.
    Only its waiting pages fail, and the admin can retry those.
    """
    await _run('book_failed', str(document_id), message, final)


async def set_note(note: str | None, stage: str | None = None) -> None:
    """Say why work is paused, on every book still waiting for `stage`. Without a stage, replace every note."""
    await _run('set_note', note, stage)


async def requeue(document_id: str, failed: bool) -> bool:
    """Make waiting pages available now. With `failed`, give failed pages (and a failed book) fresh tries."""
    return await _run('requeue', str(document_id), failed)


async def set_skipped(document_id: str, skipped: list[int], solutions: list[int] | None = None) -> None:
    """Leave out exactly these pages, some of them because they hold solutions, and match the exercises again.

    Newly included pages are queued. The others lose what they added to the search and the graph.
    In a solution manual every page that is not skipped holds solutions.
    """
    await _run('set_skipped', str(document_id), list(skipped), list(solutions or []))


async def progress() -> dict[str, dict[str, Any]]:
    """Per book: counts for the Admin page, and which pages failed and why."""
    result = {row.pop('document_id'): {**row, 'failed_pages': []} for row in await _run('counts')}
    for row in await _run('notable', None):
        if row['embed_status'] != 'skipped' and row['document_id'] in result:
            step = 'embedding' if row['embed_status'] == 'failed' else 'graph'
            result[row['document_id']]['failed_pages'].append(
                {'page_number': row['page_number'], 'step': step, 'error': row['last_error']}
            )
    return result


async def skipped_pages(document_id: str) -> list[int]:
    """The pages that are not studied from: those the admin left out, and those with solutions."""
    rows = await _run('notable', str(document_id))
    return [row['page_number'] for row in rows if row['embed_status'] == 'skipped']


async def page_choice(document_id: str) -> tuple[list[int], list[int]]:
    """The admin's choice: (pages to skip, pages with solutions)."""
    rows = [row for row in await _run('notable', str(document_id)) if row['embed_status'] == 'skipped']
    skipped = [row['page_number'] for row in rows if not row['is_solutions']]
    return skipped, [row['page_number'] for row in rows if row['is_solutions']]


async def is_listed(document_id: str) -> bool:
    """Whether the book's pages are in the queue. Books from before the queue existed are not."""
    return any(row['document_id'] == str(document_id) for row in await _run('counts'))
