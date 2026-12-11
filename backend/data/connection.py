from __future__ import annotations

"""Database connections and the schema. Nothing outside data/ opens a connection.

With DATABASE_URL set, everything lives in Postgres. Without it, the modules in
this folder keep their rows in data/memory.py, so the app and the fast tests
run with no database.
"""

import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from config import database_url

logger = logging.getLogger(__name__)

SCHEMA_FILE = Path(__file__).resolve().parents[2] / 'database' / 'schema.sql'

# Any fixed number will do, as long as nothing else locks on it.
SCHEMA_LOCK = 7_301_001

# Supabase's session pooler allows about 15 connections on the free plan. The API
# holds at most 4 + 3 and an ingestion run 4 more, so both can run at once.
SYNC_CONNECTIONS = 4
ASYNC_CONNECTIONS = 3

_sync_pool: ConnectionPool | None = None
_sync_url: str | None = None
_sync_lock = threading.Lock()
_pool = None
_pool_lock = asyncio.Lock()
# After a failed attempt, calls fail at once until this time instead of queueing for the database.
_pool_retry_at = 0.0
POOL_RETRY_SECONDS = 5


class DatabaseUnavailable(ConnectionError):
    """DATABASE_URL is set, but the database cannot be reached. The API answers 503."""


# What Postgres says when it is shutting down, starting up or full. Class 08 is a lost connection.
_AWAY = {'57P01', '57P02', '57P03', '57P05', '53300'}


def _is_away(sqlstate: str | None) -> bool:
    return bool(sqlstate) and (sqlstate in _AWAY or sqlstate.startswith('08'))


def _unavailable(exc: Exception) -> DatabaseUnavailable:
    # The error's text can hold the address of the database, so only its kind is logged.
    logger.warning('The database did not answer (%s)', type(exc).__name__)
    return DatabaseUnavailable('The database did not answer.')


def using_postgres() -> bool:
    return bool(database_url())


def as_uuid(value) -> UUID | None:
    """An id from a request, or None when it cannot be one. Postgres raises an error for those instead of finding nothing."""
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except ValueError:
        return None


def _connections() -> ConnectionPool:
    global _sync_pool, _sync_url
    url = database_url()
    if not url:
        raise RuntimeError('DATABASE_URL is not set.')
    with _sync_lock:
        if _sync_pool is not None and _sync_url != url:
            _sync_pool.close()
            _sync_pool = None
        if _sync_pool is None:
            _sync_pool = ConnectionPool(
                url,
                kwargs={'row_factory': dict_row},
                min_size=0,
                max_size=SYNC_CONNECTIONS,
                max_idle=60,
                timeout=30,
                # Supabase closes idle connections. Check one before handing it out.
                check=ConnectionPool.check_connection,
                open=True,
            )
            _sync_url = url
        return _sync_pool


@contextmanager
def connect():
    """Borrow a connection whose rows are dicts, for one `with` block: one transaction, committed on success.

    Raises DatabaseUnavailable when there is no connection to be had or it breaks. Mistakes in the SQL,
    deadlocks and timeouts of a statement keep their own errors.
    """
    try:
        with _connections().connection() as conn:
            yield conn
    except psycopg.OperationalError as exc:
        # Without a code the error does not come from Postgres: the client could not reach it (any more).
        if exc.sqlstate is None or _is_away(exc.sqlstate):
            raise _unavailable(exc) from None
        raise


def fetch_all(sql: str, params=()) -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]


def fetch_one(sql: str, params=()) -> dict | None:
    with connect() as conn:
        row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def execute(sql: str, params=()) -> None:
    with connect() as conn:
        conn.execute(sql, params)


def vector_literal(values: list[float]) -> str:
    """How pgvector reads a vector."""
    return '[' + ','.join(f'{value:.8f}' for value in values) + ']'


def schema_statements() -> list[str]:
    """schema.sql split into single statements."""
    sql = SCHEMA_FILE.read_text(encoding='utf-8')
    return [part.strip() for part in sql.split(';') if part.strip()]


async def init_schema() -> None:
    """Apply database/schema.sql. No-op when there is no database."""
    url = database_url()
    if not url:
        return
    statements = schema_statements()

    def _apply() -> None:
        with psycopg.connect(url, autocommit=True) as conn:
            # The API and an ingestion run may start together. The lock ends with the connection.
            conn.execute('SELECT pg_advisory_lock(%s)', (SCHEMA_LOCK,))
            for statement in statements:
                conn.execute(statement)

    await asyncio.to_thread(_apply)


async def get_pool():
    """asyncpg pool for chat_usage and flashcard subscriptions, or None when no database is configured.

    Raises DatabaseUnavailable when there is one that does not answer. Never memory instead: guest
    limits would start again from zero and signups would be lost. A later call tries again.
    """
    global _pool, _pool_retry_at
    url = database_url()
    if not url:
        return None
    if _pool is not None:
        return _pool
    async with _pool_lock:
        if _pool is not None:
            return _pool
        if time.monotonic() < _pool_retry_at:
            raise DatabaseUnavailable('The database did not answer a moment ago.')
        try:
            import asyncpg

            dsn = url.replace('postgres://', 'postgresql://', 1)
            _pool = await asyncpg.create_pool(dsn, min_size=1, max_size=ASYNC_CONNECTIONS, timeout=10)
        except Exception as exc:
            # The error's text can hold the address of the database, so only its kind is logged.
            logger.warning('Could not open the asyncpg pool (%s)', type(exc).__name__)
            _pool_retry_at = time.monotonic() + POOL_RETRY_SECONDS
            raise DatabaseUnavailable('The database did not answer.') from None
        return _pool


@asynccontextmanager
async def borrow(pool):
    """A connection from get_pool(). Like connect(), it raises DatabaseUnavailable when the database is away."""
    import asyncpg

    try:
        async with pool.acquire() as conn:
            try:
                yield conn
            except asyncpg.InterfaceError as exc:  # also raised for wrong arguments, which are our mistake
                if conn.is_closed():
                    raise _unavailable(exc) from None
                raise
    except DatabaseUnavailable:
        raise
    except (OSError, TimeoutError) as exc:
        raise _unavailable(exc) from None
    except asyncpg.PostgresError as exc:
        if _is_away(exc.sqlstate):
            raise _unavailable(exc) from None
        raise


def forget_pool_failure() -> None:
    """Let get_pool() try again at once (tests)."""
    global _pool_retry_at
    _pool_retry_at = 0.0


async def shutdown() -> None:
    """Close pooled connections opened during the process lifetime."""
    global _pool, _sync_pool
    if _pool is not None:
        await _pool.close()
        _pool = None
    if _sync_pool is not None:
        pool, _sync_pool = _sync_pool, None
        await asyncio.to_thread(pool.close)
