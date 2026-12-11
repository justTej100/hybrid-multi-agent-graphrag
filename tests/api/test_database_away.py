"""A database that cannot be reached is a 503 on every route. A mistake in our SQL is not."""

from __future__ import annotations

from contextlib import contextmanager

import asyncpg
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors
from psycopg_pool import ConnectionPool

from data import connection, usage
from data.connection import DatabaseUnavailable

NOWHERE = 'postgresql://user:secret@127.0.0.1:1/x'
BOOK = '2b1c9c1e-0000-4000-8000-000000000001'
ASK = {'messages': [{'role': 'user', 'content': 'variance'}]}


@pytest.fixture(scope='module')
def pool():
    """A real pool that finds nobody at the address. One for all tests, because closing it takes seconds."""
    pool = ConnectionPool(NOWHERE, min_size=0, max_size=1, timeout=0.2, open=True)
    yield pool
    pool.close()


@pytest.fixture
def no_database(monkeypatch: pytest.MonkeyPatch, pool: ConnectionPool) -> None:
    monkeypatch.setenv('DATABASE_URL', NOWHERE)
    monkeypatch.setattr(connection, '_connections', lambda: pool)
    monkeypatch.setattr(connection, '_pool', None)
    monkeypatch.setattr(connection, '_pool_retry_at', float('inf'))


@pytest.mark.parametrize(
    ('method', 'path', 'body'),
    [
        ('GET', '/documents', None),
        ('GET', f'/documents/{BOOK}/status', None),
        ('GET', f'/documents/{BOOK}/file', None),
        ('DELETE', f'/documents/{BOOK}', None),
        ('GET', '/exercises', None),
        ('GET', '/graph/data', None),
        ('GET', '/graph/concepts/variance', None),
        ('GET', '/sessions', None),
        ('GET', '/flashcards/offers', None),
        ('GET', '/admin/stats', None),
        ('POST', '/chat', ASK),
        ('POST', '/chat', {**ASK, 'retrieval_mode': 'graph'}),
        ('POST', '/chat', {**ASK, 'mode': 'quiz', 'retrieval_mode': 'hybrid'}),
    ],
)
def test_every_route_says_try_again(authenticated_client: TestClient, no_database, method, path, body) -> None:
    response = authenticated_client.request(method, path, json=body)
    assert (response.status_code, response.json()) == (
        503, {'detail': 'The database did not answer. Try again in a minute.'}
    )


def _breaks_with(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    class Pool:
        @contextmanager
        def connection(self):
            class Connection:
                def execute(self, *args):
                    raise error

            yield Connection()

    monkeypatch.setattr(connection, '_connections', Pool)


@pytest.mark.parametrize(
    'error',
    [psycopg.OperationalError('server closed the connection'), errors.AdminShutdown('x'), errors.TooManyConnections('x')],
)
def test_a_connection_that_breaks_is_an_outage(monkeypatch: pytest.MonkeyPatch, caplog, error) -> None:
    _breaks_with(monkeypatch, error)
    with pytest.raises(DatabaseUnavailable):
        connection.fetch_all('SELECT 1')
    assert type(error).__name__ in caplog.text and 'server closed' not in caplog.text


@pytest.mark.parametrize('error', [errors.UndefinedTable('x'), errors.SyntaxError('x'), errors.DeadlockDetected('x')])
def test_other_errors_keep_their_own_name(monkeypatch: pytest.MonkeyPatch, error) -> None:
    _breaks_with(monkeypatch, error)
    with pytest.raises(type(error)):
        connection.fetch_all('SELECT 1')


@pytest.mark.parametrize('path', ['/documents', '/graph/data'])
def test_a_mistake_in_the_sql_is_not_called_an_outage(authenticated_client, monkeypatch: pytest.MonkeyPatch, path) -> None:
    monkeypatch.setenv('DATABASE_URL', NOWHERE)
    _breaks_with(monkeypatch, errors.UndefinedTable('no such table'))
    with pytest.raises(errors.UndefinedTable):  # the test client shows what a browser gets as a 500
        authenticated_client.get(path)


class _AsyncPool:
    """asyncpg's pool, with one connection whose query fails."""

    def __init__(self, error: Exception, closed: bool = False, on_acquire: bool = False):
        self.error, self.closed, self.on_acquire = error, closed, on_acquire

    def acquire(self):
        return self

    async def __aenter__(self):
        if self.on_acquire:
            raise self.error
        return self

    async def __aexit__(self, *args):
        return False

    def is_closed(self) -> bool:
        return self.closed

    async def fetchrow(self, *args):
        raise self.error


@pytest.mark.parametrize(
    ('broken', 'expected'),
    [
        (_AsyncPool(ConnectionRefusedError(), on_acquire=True), DatabaseUnavailable),
        (_AsyncPool(TimeoutError(), on_acquire=True), DatabaseUnavailable),
        (_AsyncPool(asyncpg.ConnectionDoesNotExistError('x')), DatabaseUnavailable),
        (_AsyncPool(asyncpg.AdminShutdownError('x')), DatabaseUnavailable),
        (_AsyncPool(asyncpg.InterfaceError('connection is closed'), closed=True), DatabaseUnavailable),
        (_AsyncPool(asyncpg.InterfaceError('expects 2 arguments')), asyncpg.InterfaceError),
        (_AsyncPool(asyncpg.UndefinedTableError('x')), asyncpg.UndefinedTableError),
    ],
)
async def test_the_second_pool_makes_the_same_difference(monkeypatch: pytest.MonkeyPatch, broken, expected) -> None:
    async def get_pool():
        return broken

    monkeypatch.setattr(usage, 'get_pool', get_pool)
    with pytest.raises(expected):
        await usage.load_usage('guest@test.com')
