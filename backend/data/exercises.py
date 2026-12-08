from __future__ import annotations

"""Exercises, their solutions, and which books still need matching.

A solution is kept in a table of its own. Reading an exercise for a student never
touches it, so it cannot slip into an answer by accident: `for_students` returns
none, and only `get_exercise` and `list_exercises` return them.

`exercise_runs` is the queue. Every change that matters (a new book, other pages,
a manual) raises `wanted`, and a finished match writes the number it started from
into `done`. A change made while a match is running therefore causes another one.

Lock order: the document rows (by id), then the run, then exercises and solutions.
"""

import asyncio
import uuid
from typing import Any

from psycopg.types.json import Json

from data import memory
from data.connection import connect, fetch_all, fetch_one, using_postgres

MAX_TRIES = 3

_WANT = """
    INSERT INTO exercise_runs (document_id, wanted)
    SELECT id, 1 FROM documents WHERE id = %s AND manual_for IS NULL
    ON CONFLICT (document_id) DO UPDATE SET wanted = exercise_runs.wanted + 1, tries = 0, error = NULL, trusted = false
"""

_WITH_SOLUTION = """
    SELECT e.id::text AS id, e.document_id::text AS document_id, e.chapter, e.number, e.question, e.page_number,
           e.last_page, e.held, e.locked, s.content AS solution, s.document_id::text AS solution_document_id,
           s.page_number AS solution_page, COALESCE(s.pointer, false) AS pointer
    FROM exercises e LEFT JOIN exercise_solutions s ON s.exercise_id = e.id
"""


def want(conn, document_id: str) -> None:
    """Match this book again. Part of the caller's transaction. Does nothing for a book that is gone or a manual."""
    conn.execute(_WANT, (document_id,))


def _lock_documents(conn, ids: set[str]) -> None:
    # Before anything else, so that deleting a book and saving its exercises cannot wait for each other.
    conn.execute('SELECT 1 FROM documents WHERE id = ANY(%s::uuid[]) ORDER BY id FOR KEY SHARE', (sorted(ids),))


class _Postgres:
    def want(self, document_id: str) -> None:
        with connect() as conn:
            want(conn, document_id)

    def trust(self, document_id: str) -> None:
        with connect() as conn:
            want(conn, document_id)
            conn.execute('UPDATE exercise_runs SET trusted = true WHERE document_id = %s', (document_id,))

    def due(self) -> list[dict[str, Any]]:
        return fetch_all(
            """
            SELECT document_id::text AS document_id, wanted, trusted FROM exercise_runs
            WHERE wanted > done AND tries < %s ORDER BY document_id
            """,
            (MAX_TRIES,),
        )

    def manuals(self, document_id: str) -> list[dict[str, Any]]:
        return fetch_all(
            """
            SELECT id::text AS id, title, storage_path FROM documents
            WHERE manual_for = %s ORDER BY uploaded_at, id
            """,
            (document_id,),
        )

    def save(self, document_id: str, wanted: int, found: list[dict], report: dict) -> bool:
        with connect() as conn:
            _lock_documents(conn, {document_id, *(row['solution']['document_id'] for row in found if row['solution'])})
            run = conn.execute(
                'SELECT 1 FROM exercise_runs WHERE document_id = %s AND wanted = %s FOR UPDATE', (document_id, wanted)
            ).fetchone()
            if run is None:
                return False
            conn.execute(
                """
                DELETE FROM exercises e WHERE e.document_id = %s AND NOT EXISTS (
                    SELECT 1 FROM unnest(%s::int[], %s::int[]) AS f(chapter, number)
                    WHERE f.chapter = e.chapter AND f.number = e.number)
                """,
                (document_id, [row['chapter'] for row in found], [row['number'] for row in found]),
            )
            with conn.cursor() as cur:
                # What the admin has decided stays: the hold, and the solution or the lack of one.
                cur.executemany(
                    """
                    INSERT INTO exercises (document_id, chapter, number, question, page_number, last_page, held)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (document_id, chapter, number) DO UPDATE SET
                        question = EXCLUDED.question, page_number = EXCLUDED.page_number, last_page = EXCLUDED.last_page,
                        held = EXCLUDED.held AND NOT exercises.locked
                    """,
                    [
                        (document_id, *(row[key] for key in ('chapter', 'number', 'question', 'page_number', 'last_page', 'held')))
                        for row in found
                    ],
                )
                cur.execute(
                    """
                    DELETE FROM exercise_solutions s USING exercises e
                    WHERE e.id = s.exercise_id AND e.document_id = %s AND NOT e.locked
                    """,
                    (document_id,),
                )
                # Going through both tables leaves out a manual that was deleted in the meantime.
                cur.executemany(
                    """
                    INSERT INTO exercise_solutions (exercise_id, document_id, page_number, last_page, content, pointer)
                    SELECT e.id, d.id, %s::int, %s::int, %s::text, %s::boolean
                    FROM exercises e, documents d
                    WHERE e.document_id = %s AND e.chapter = %s AND e.number = %s AND NOT e.locked AND d.id = %s
                    """,
                    [
                        (
                            *(row['solution'][key] for key in ('page_number', 'last_page', 'text', 'pointer')),
                            document_id, row['chapter'], row['number'], row['solution']['document_id'],
                        )
                        for row in found
                        if row['solution']
                    ],
                )
            conn.execute(
                'UPDATE exercise_runs SET done = %s, tries = 0, error = NULL, report = %s WHERE document_id = %s',
                (wanted, Json(report), document_id),
            )
        return True

    def failed(self, document_id: str, wanted: int, message: str, final: bool) -> None:
        with connect() as conn:
            conn.execute(
                """
                UPDATE exercise_runs SET tries = CASE WHEN %s::boolean THEN %s ELSE tries + 1 END, error = %s
                WHERE document_id = %s AND wanted = %s
                """,
                (final, MAX_TRIES, message, document_id, wanted),
            )

    def runs(self) -> list[dict[str, Any]]:
        return fetch_all(
            """
            SELECT r.document_id::text AS document_id, r.wanted > r.done AND r.tries < %s AS waiting, r.error, r.report,
                   COUNT(e.id) AS found,
                   COUNT(s.exercise_id) FILTER (WHERE NOT s.pointer) AS matched
            FROM exercise_runs r
            LEFT JOIN exercises e ON e.document_id = r.document_id
            LEFT JOIN exercise_solutions s ON s.exercise_id = e.id
            GROUP BY r.document_id
            """,
            (MAX_TRIES,),
        )

    def listing(self, document_id: str) -> list[dict[str, Any]]:
        return fetch_all(f'{_WITH_SOLUTION} WHERE e.document_id = %s ORDER BY e.chapter, e.number', (document_id,))

    def get(self, exercise_id: str) -> dict[str, Any] | None:
        return fetch_one(f'{_WITH_SOLUTION} WHERE e.id = %s', (exercise_id,))

    def for_students(self, document_id: str | None) -> list[dict[str, Any]]:
        return fetch_all(
            """
            SELECT e.id::text AS id, e.document_id::text AS document_id, e.chapter, e.number, e.question, e.page_number,
                   s.document_id::text AS solution_document_id
            FROM exercises e JOIN exercise_solutions s ON s.exercise_id = e.id
            WHERE NOT s.pointer AND NOT e.held AND (%(id)s::uuid IS NULL OR e.document_id = %(id)s::uuid)
            ORDER BY e.document_id, e.chapter, e.number
            """,
            {'id': document_id},
        )

    def decide(self, exercise_id: str, solution: dict | None) -> None:
        with connect() as conn:
            row = conn.execute('SELECT document_id::text AS id FROM exercises WHERE id = %s', (exercise_id,)).fetchone()
            if row is None:
                return
            _lock_documents(conn, {row['id'], *([solution['document_id']] if solution else [])})
            conn.execute('UPDATE exercises SET locked = true, held = false WHERE id = %s', (exercise_id,))
            conn.execute('DELETE FROM exercise_solutions WHERE exercise_id = %s', (exercise_id,))
            if solution:
                conn.execute(
                    """
                    INSERT INTO exercise_solutions (exercise_id, document_id, page_number, last_page, content, pointer)
                    SELECT e.id, d.id, %s::int, %s::int, %s::text, false FROM exercises e, documents d
                    WHERE e.id = %s AND d.id = %s
                    """,
                    (solution['page_number'], solution['page_number'], solution['text'], exercise_id, solution['document_id']),
                )

    def undo(self, exercise_id: str) -> None:
        with connect() as conn:
            row = conn.execute('SELECT document_id FROM exercises WHERE id = %s', (exercise_id,)).fetchone()
            if row:
                want(conn, row['document_id'])
                conn.execute('UPDATE exercises SET locked = false WHERE id = %s', (exercise_id,))

    def set_manual(self, document_id: str, book_id: str | None) -> None:
        with connect() as conn:
            before = conn.execute(
                'SELECT manual_for FROM documents WHERE id = %s FOR NO KEY UPDATE', (document_id,)
            ).fetchone()
            if before is None:
                return
            conn.execute('UPDATE documents SET manual_for = %s WHERE id = %s', (book_id, document_id))
            conn.execute('DELETE FROM exercise_runs WHERE document_id = %s', (document_id,))
            for book in sorted({str(book) for book in (before['manual_for'], book_id, document_id) if book}):
                want(conn, book)
            conn.execute('DELETE FROM exercises WHERE document_id = %s', (document_id,))
            forget_solutions(conn, document_id)


def forget_solutions(conn, document_id: str) -> None:
    """Drop what other books took from this one, and let them be matched again even where the admin had decided."""
    conn.execute(
        """
        UPDATE exercises SET locked = false
        WHERE document_id <> %(id)s AND id IN (SELECT exercise_id FROM exercise_solutions WHERE document_id = %(id)s)
        """,
        {'id': document_id},
    )
    conn.execute(
        """
        DELETE FROM exercise_solutions s USING exercises e
        WHERE e.id = s.exercise_id AND s.document_id = %(id)s AND e.document_id <> %(id)s
        """,
        {'id': document_id},
    )


class _Memory:
    """The same without a database. Mirrors _Postgres method for method."""

    def want(self, document_id: str) -> None:
        book = memory.documents.get(document_id)
        if book is None or book.get('manual_for'):
            return
        run = memory.exercise_runs.setdefault(document_id, {'wanted': 0, 'done': 0, 'trusted': False, 'report': {}})
        run.update(wanted=run['wanted'] + 1, tries=0, error=None, trusted=False)

    def trust(self, document_id: str) -> None:
        self.want(document_id)
        if document_id in memory.exercise_runs:
            memory.exercise_runs[document_id]['trusted'] = True

    @staticmethod
    def _waiting(run: dict) -> bool:
        return run['wanted'] > run['done'] and run['tries'] < MAX_TRIES

    def due(self) -> list[dict[str, Any]]:
        return [
            {'document_id': document_id, 'wanted': run['wanted'], 'trusted': run['trusted']}
            for document_id, run in sorted(memory.exercise_runs.items())
            if self._waiting(run)
        ]

    def manuals(self, document_id: str) -> list[dict[str, Any]]:
        books = [book for book in memory.documents.values() if book.get('manual_for') == document_id]
        return sorted(books, key=lambda book: (book['uploaded_at'], book['id']))

    def save(self, document_id: str, wanted: int, found: list[dict], report: dict) -> bool:
        run = memory.exercise_runs.get(document_id)
        if run is None or run['wanted'] != wanted:
            return False
        before = {(row['chapter'], row['number']): row for row in self.listing(document_id)}
        for row in before.values():
            del memory.exercises[row['id']]
        for row in found:
            old = before.get((row['chapter'], row['number']))
            locked = bool(old and old['locked'])
            new = {
                **{key: row[key] for key in ('chapter', 'number', 'question', 'page_number', 'last_page')},
                'id': old['id'] if old else str(uuid.uuid4()),
                'document_id': document_id,
                'held': row['held'] and not locked,
                'locked': locked,
            }
            solution = row['solution'] or {}
            new.update(
                {key: old[key] for key in ('solution', 'solution_document_id', 'solution_page', 'pointer')}
                if locked
                else _solution_columns(solution)
            )
            memory.exercises[new['id']] = new
        run.update(done=wanted, tries=0, error=None, report=report)
        return True

    def failed(self, document_id: str, wanted: int, message: str, final: bool) -> None:
        run = memory.exercise_runs.get(document_id)
        if run and run['wanted'] == wanted:
            run.update(tries=MAX_TRIES if final else run['tries'] + 1, error=message)

    def runs(self) -> list[dict[str, Any]]:
        result = []
        for document_id, run in memory.exercise_runs.items():
            rows = self.listing(document_id)
            result.append(
                {
                    'document_id': document_id,
                    'waiting': self._waiting(run),
                    'error': run['error'],
                    'report': run['report'],
                    'found': len(rows),
                    'matched': sum(row['solution'] is not None and not row['pointer'] for row in rows),
                }
            )
        return result

    def listing(self, document_id: str) -> list[dict[str, Any]]:
        rows = [dict(row) for row in memory.exercises.values() if row['document_id'] == document_id]
        return sorted(rows, key=lambda row: (row['chapter'], row['number']))

    def get(self, exercise_id: str) -> dict[str, Any] | None:
        row = memory.exercises.get(exercise_id)
        return dict(row) if row else None

    def for_students(self, document_id: str | None) -> list[dict[str, Any]]:
        keys = ('id', 'document_id', 'chapter', 'number', 'question', 'page_number', 'solution_document_id')
        rows = [
            {key: row[key] for key in keys}
            for row in memory.exercises.values()
            if row['solution'] is not None and not row['pointer'] and not row['held']
            and document_id in (None, row['document_id'])
        ]
        return sorted(rows, key=lambda row: (row['document_id'], row['chapter'], row['number']))

    def decide(self, exercise_id: str, solution: dict | None) -> None:
        row = memory.exercises.get(exercise_id)
        if row:
            row.update(locked=True, held=False, **_solution_columns(solution or {}))

    def undo(self, exercise_id: str) -> None:
        row = memory.exercises.get(exercise_id)
        if row:
            row['locked'] = False
            self.want(row['document_id'])

    def set_manual(self, document_id: str, book_id: str | None) -> None:
        document = memory.documents.get(document_id)
        if document is None:
            return
        before, document['manual_for'] = document.get('manual_for'), book_id
        self.forget(document_id)
        for book in {before, book_id, document_id} - {None}:
            self.want(book)

    @staticmethod
    def forget(document_id: str) -> None:
        """Remove a book's exercises and the solutions other books took from it."""
        memory.exercise_runs.pop(document_id, None)
        for row in list(memory.exercises.values()):
            if row['document_id'] == document_id:
                del memory.exercises[row['id']]
            elif row['solution_document_id'] == document_id:
                row.update(locked=False, **_solution_columns({}))


def _solution_columns(solution: dict) -> dict[str, Any]:
    return {
        'solution': solution.get('text'),
        'solution_document_id': solution.get('document_id'),
        'solution_page': solution.get('page_number'),
        'pointer': bool(solution.get('pointer')),
    }


async def _run(method: str, *args) -> Any:
    if using_postgres():
        return await asyncio.to_thread(getattr(_Postgres(), method), *args)
    return getattr(_Memory(), method)(*args)


def want_in_memory(document_id: str) -> None:
    """`want` for the other modules' memory versions."""
    _Memory().want(document_id)


def forget_in_memory(document_id: str) -> None:
    """What ON DELETE CASCADE does in Postgres."""
    _Memory().forget(document_id)


async def want_match(document_id: str, trusted: bool = False) -> None:
    """Match this book again. `trusted` also accepts manuals that do not seem to fit, until the next change."""
    await _run('trust' if trusted else 'want', str(document_id))


async def due_matches() -> list[dict[str, Any]]:
    """Books to match: {document_id, wanted, trusted}."""
    return await _run('due')


async def list_manuals(document_id: str) -> list[dict[str, Any]]:
    """The separate solution manuals of a book, oldest first."""
    return await _run('manuals', str(document_id))


async def save_match(document_id: str, wanted: int, found: list[dict], report: dict) -> bool:
    """Replace a book's exercises, all at once. False when something changed since the match began.

    Each is {chapter, number, question, page_number, last_page, held, solution: None or
    {document_id, page_number, last_page, text, pointer}}. Ids stay the same, and so does what the admin decided.
    """
    return await _run('save', str(document_id), wanted, found, report)


async def match_failed(document_id: str, wanted: int, message: str, final: bool = False) -> None:
    """Record a failed try. After MAX_TRIES, or when final, the book waits for the admin."""
    await _run('failed', str(document_id), wanted, message, final)


async def match_runs() -> dict[str, dict[str, Any]]:
    """Per book: waiting, error, report, and how many exercises were found and matched."""
    return {row.pop('document_id'): row for row in await _run('runs')}


async def list_exercises(document_id: str) -> list[dict[str, Any]]:
    """Every exercise of a book WITH its solution. For the admin."""
    return await _run('listing', str(document_id))


async def get_exercise(exercise_id: str) -> dict[str, Any] | None:
    """One exercise WITH its solution. The caller decides who may see it."""
    return await _run('get', str(exercise_id))


async def for_students(document_id: str | None = None) -> list[dict[str, Any]]:
    """Exercises with a real solution, without that solution. For one book, or for all."""
    return await _run('for_students', str(document_id) if document_id else None)


async def decide_solution(exercise_id: str, solution: dict | None) -> None:
    """The admin's word on one solution: {document_id, page_number, text}, or None for "it has none"."""
    await _run('decide', str(exercise_id), solution)


async def undo_decision(exercise_id: str) -> None:
    """Forget the admin's decision and match the book again."""
    await _run('undo', str(exercise_id))


async def set_manual_for(document_id: str, book_id: str | None) -> None:
    """Make this PDF the solution manual of another book, or an ordinary book again (None)."""
    await _run('set_manual', str(document_id), str(book_id) if book_id else None)
