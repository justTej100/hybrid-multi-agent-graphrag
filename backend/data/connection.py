from __future__ import annotations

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

SCHEMA_LOCK = 7_301_001

SYNC_CONNECTIONS = 4
ASYNC_CONNECTIONS = 3

_sync_pool: ConnectionPool | None = None
_sync_url: str | None = None
_sync_lock = threading.Lock()
_held = threading.local()
_pool = None
_pool_lock = asyncio.Lock()
_pool_retry_at = 0.0
POOL_RETRY_SECONDS = 5


class DatabaseUnavailable(ConnectionError):
    pass


_AWAY = {'57P01', '57P02', '57P03', '57P05', '53300'}


def _is_away(sqlstate: str | None) -> bool:
    return bool(sqlstate) and (sqlstate in _AWAY or sqlstate.startswith('08'))


def _unavailable(exc: Exception) -> DatabaseUnavailable:
    logger.warning('The database did not answer (%s)', type(exc).__name__)
    return DatabaseUnavailable('The database did not answer.')


def using_postgres() -> bool:
    return bool(database_url())


def as_uuid(value) -> UUID | None:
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
                kwargs={'row_factory': dict_row, 'autocommit': True},
                min_size=0,
                max_size=SYNC_CONNECTIONS,
                max_idle=60,
                timeout=30,
                check=ConnectionPool.check_connection,
                open=True,
            )
            _sync_url = url
        return _sync_pool


@contextmanager
def _lend():
    held = getattr(_held, 'connection', None)
    if held is not None:
        yield held
        return
    try:
        with _connections().connection() as conn:
            yield conn
    except psycopg.OperationalError as exc:
        if exc.sqlstate is None or _is_away(exc.sqlstate):
            raise _unavailable(exc) from None
        raise


@contextmanager
def connect():
    with _lend() as conn, conn.transaction():
        yield conn


@contextmanager
def one_connection():
    if getattr(_held, 'connection', None) is not None:
        yield
        return
    with _lend() as conn:
        _held.connection = conn
        try:
            yield
        finally:
            _held.connection = None


def fetch_all(sql: str, params=()) -> list[dict]:
    with _lend() as conn:
        return conn.execute(sql, params).fetchall()


def fetch_one(sql: str, params=()) -> dict | None:
    with _lend() as conn:
        return conn.execute(sql, params).fetchone()


def execute(sql: str, params=()) -> None:
    with _lend() as conn:
        conn.execute(sql, params)


def vector_literal(values: list[float]) -> str:
    return '[' + ','.join(f'{value:.8f}' for value in values) + ']'


def schema_statements() -> list[str]:
    sql = SCHEMA_FILE.read_text(encoding='utf-8')
    return [part.strip() for part in sql.split(';') if part.strip()]


async def init_schema() -> None:
    url = database_url()
    if not url:
        return
    statements = schema_statements()

    def _apply() -> None:
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (SCHEMA_LOCK,))
            for statement in statements:
                conn.execute(statement)

    await asyncio.to_thread(_apply)


async def get_pool():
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
            logger.warning('Could not open the asyncpg pool (%s)', type(exc).__name__)
            _pool_retry_at = time.monotonic() + POOL_RETRY_SECONDS
            raise DatabaseUnavailable('The database did not answer.') from None
        return _pool


@asynccontextmanager
async def borrow(pool):
    import asyncpg

    try:
        async with pool.acquire() as conn:
            try:
                yield conn
            except asyncpg.InterfaceError as exc:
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
    global _pool_retry_at
    _pool_retry_at = 0.0


async def shutdown() -> None:
    global _pool, _sync_pool
    if _pool is not None:
        await _pool.close()
        _pool = None
    if _sync_pool is not None:
        pool, _sync_pool = _sync_pool, None
        await asyncio.to_thread(pool.close)
