"""Guest limits hold when questions arrive together, and when the database is away."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from api.routers.rate_limit import check_and_record_chat
from data import connection, memory
from data.usage import load_usage, record_chat

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('DATABASE_URL', '')
    monkeypatch.setattr(connection, '_pool', None)
    memory.reset()
    yield
    memory.reset()


async def test_only_one_of_many_simultaneous_questions_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow_pool():
        await asyncio.sleep(0)  # as with a real database, others get a turn here
        return None

    monkeypatch.setattr('data.usage.get_pool', slow_pool)
    monkeypatch.setenv('GUEST_CHAT_COOLDOWN_SECONDS', '300')
    results = await asyncio.gather(
        *(check_and_record_chat('guest@test.com', is_admin=False) for _ in range(5)), return_exceptions=True
    )
    assert sum(result is None for result in results) == 1
    assert all(result.status_code == 429 for result in results if result is not None)
    assert (await load_usage('guest@test.com'))['day_count'] == 1


async def test_what_counts() -> None:
    async def ask(after: timedelta) -> bool:
        return await record_chat('g', NOW + after, 60, 2)

    assert await ask(timedelta())
    assert not await ask(timedelta(seconds=59))  # too soon, and not counted
    assert await ask(timedelta(seconds=60))
    assert not await ask(timedelta(hours=1))  # two today
    assert await ask(timedelta(hours=12))  # the next day (UTC)
    assert memory.usage['g']['day_count'] == 1
    assert not await record_chat('h', NOW, 0, 0)  # a limit of 0 lets nobody in


async def test_a_database_that_is_away_never_turns_into_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncpg

    from data.subscriptions import set_flashcards_open

    attempts = []

    async def refuse(*args, **kwargs):
        attempts.append(1)
        raise ConnectionRefusedError('postgresql://user:secret@host')

    monkeypatch.setenv('DATABASE_URL', 'postgresql://user:secret@127.0.0.1:1/x')
    monkeypatch.setattr(asyncpg, 'create_pool', refuse)
    with pytest.raises(connection.DatabaseUnavailable) as failure:
        await check_and_record_chat('guest@test.com', is_admin=False)
    assert 'secret' not in str(failure.value)
    assert memory.usage == {}
    with pytest.raises(connection.DatabaseUnavailable):  # not a success that saved nothing
        await set_flashcards_open('2b1c9c1e-0000-4000-8000-000000000001', True)
    assert len(attempts) == 1  # the second call did not queue for a database that just failed

    # Later the database is back, without a restart.
    pool = object()

    async def accept(*args, **kwargs):
        return pool

    monkeypatch.setattr(asyncpg, 'create_pool', accept)
    monkeypatch.setattr(connection, '_pool_retry_at', 0.0)
    assert await connection.get_pool() is pool


def test_the_api_answers_503_while_the_database_is_away(guest_client, monkeypatch: pytest.MonkeyPatch) -> None:
    async def away():
        raise connection.DatabaseUnavailable('no')

    monkeypatch.setattr('data.usage.get_pool', away)
    ask = {'messages': [{'role': 'user', 'content': 'variance'}]}
    for response in (guest_client.get('/me'), guest_client.post('/chat', json=ask)):
        assert response.status_code == 503
        assert response.json()['detail'].startswith('The database did not answer')
