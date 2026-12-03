from __future__ import annotations

"""Database connections and the schema. Nothing outside data/ opens a connection.

With DATABASE_URL set, everything lives in Postgres. Without it, the modules in
this folder keep their rows in data/memory.py, so the app and the fast tests
run with no database.
"""

import asyncio
import logging
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from config import database_url

logger = logging.getLogger(__name__)

SCHEMA_FILE = Path(__file__).resolve().parents[2] / 'database' / 'schema.sql'

# Any fixed number will do, as long as nothing else locks on it.
SCHEMA_LOCK = 7_301_001

_pool = None
_pool_failed = False


def using_postgres() -> bool:
    return bool(database_url())


def connect():
    """A psycopg connection whose rows are dicts. Use it as a context manager: it commits on success."""
    url = database_url()
    if not url:
        raise RuntimeError('DATABASE_URL is not set.')
    return psycopg.connect(url, row_factory=dict_row)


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
    """asyncpg pool for chat_usage and flashcard subscriptions, or None in memory mode."""
    global _pool, _pool_failed
    url = database_url()
    if not url or _pool_failed:
        return None
    if _pool is not None:
        return _pool
    try:
        import asyncpg

        dsn = url.replace('postgres://', 'postgresql://', 1)
        _pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)
        return _pool
    except Exception:
        logger.warning('asyncpg pool unavailable; falling back where possible', exc_info=True)
        _pool_failed = True
        _pool = None
        return None


def forget_pool_failure() -> None:
    """Let get_pool() try again (tests)."""
    global _pool_failed
    _pool_failed = False


async def shutdown() -> None:
    """Close pooled connections opened during the process lifetime."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
