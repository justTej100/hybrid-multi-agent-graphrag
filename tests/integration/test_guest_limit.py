"""The guest limit in Postgres, where checking and counting are one statement."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def _run(work):
    """The asyncpg pool belongs to one event loop, so open and close it inside this one."""

    async def main():
        from data import connection

        connection._pool = None
        try:
            return await work()
        finally:
            if connection._pool is not None:
                await connection._pool.close()
            connection._pool = None

    return asyncio.run(main())


def test_simultaneous_questions_cannot_all_pass(integration_client) -> None:
    from data.usage import load_usage, record_chat

    async def work():
        first = await asyncio.gather(*(record_chat('new@x', NOW, 300, 10) for _ in range(8)))
        later = await asyncio.gather(*(record_chat('new@x', NOW + timedelta(minutes=6), 300, 10) for _ in range(8)))
        no_wait = await asyncio.gather(*(record_chat('cap@x', NOW, 0, 3) for _ in range(8)))
        return sum(first), sum(later), sum(no_wait), await load_usage('new@x'), await load_usage('cap@x')

    first, later, no_wait, new, cap = _run(work)
    assert (first, later, no_wait) == (1, 1, 3)
    assert (new['day_count'], cap['day_count']) == (2, 3)


def test_the_rules_match_the_ones_in_memory(integration_client) -> None:
    from data.usage import load_usage, record_chat

    async def work():
        async def ask(after: timedelta) -> bool:
            return await record_chat('g', NOW + after, 60, 2)

        steps = [timedelta(), timedelta(seconds=59), timedelta(seconds=60), timedelta(hours=1), timedelta(hours=12)]
        answers = [await ask(step) for step in steps]
        return answers, await record_chat('h', NOW, 0, 0), await load_usage('g')

    answers, zero_limit, row = _run(work)
    assert answers == [True, False, True, False, True]
    assert zero_limit is False
    assert row['day_count'] == 1
