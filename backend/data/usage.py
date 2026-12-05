from __future__ import annotations

"""What has been used up today: each guest's chats, and the embedding allowance everyone shares."""

import asyncio
from datetime import date, datetime, timezone
from typing import Any

from data import memory
from data.connection import connect, get_pool, using_postgres


async def load_usage(email: str) -> dict[str, Any] | None:
    """The stored row (last_chat_at, day_date, day_count), or None for someone new."""
    pool = await get_pool()
    if pool is None:
        return memory.usage.get(email)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT email, last_chat_at, day_date, day_count
            FROM chat_usage
            WHERE email = $1
            """,
            email,
        )
    return dict(row) if row else None


async def save_usage(email: str, last_chat_at: datetime, day_date: date, day_count: int) -> None:
    pool = await get_pool()
    if pool is None:
        memory.usage[email] = {'last_chat_at': last_chat_at, 'day_date': day_date, 'day_count': day_count}
        return
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO chat_usage (email, last_chat_at, day_date, day_count)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (email) DO UPDATE SET
                last_chat_at = EXCLUDED.last_chat_at,
                day_date = EXCLUDED.day_date,
                day_count = EXCLUDED.day_count
            """,
            email,
            last_chat_at,
            day_date,
            day_count,
        )


def _spend(neurons: float, limit: float) -> date | None:
    with connect() as conn:
        # One statement, so two processes can never both take the last of it.
        row = conn.execute(
            """
            INSERT INTO embedding_usage (day, neurons)
            VALUES ((NOW() AT TIME ZONE 'UTC')::date, %s)
            ON CONFLICT (day) DO UPDATE SET neurons = embedding_usage.neurons + EXCLUDED.neurons
            WHERE embedding_usage.neurons + EXCLUDED.neurons <= %s
            RETURNING day
            """,
            (neurons, limit),
        ).fetchone()
    return row['day'] if row else None


async def spend_neurons(neurons: float, limit: float) -> date | None:
    """Count neurons towards today (UTC). None, and nothing is counted, if the day's total would pass the limit."""
    if neurons > limit:
        return None
    if using_postgres():
        return await asyncio.to_thread(_spend, neurons, limit)
    today = datetime.now(timezone.utc).date()
    used = memory.neurons.get(today, 0.0)
    if used + neurons > limit:
        return None
    memory.neurons[today] = used + neurons
    return today


def _give_back(neurons: float, day: date) -> None:
    with connect() as conn:
        conn.execute(
            'UPDATE embedding_usage SET neurons = GREATEST(neurons - %s, 0) WHERE day = %s', (neurons, day)
        )


async def return_neurons(neurons: float, day: date) -> None:
    """Take back what spend_neurons counted on that day, for a request that was refused."""
    if using_postgres():
        await asyncio.to_thread(_give_back, neurons, day)
    else:
        memory.neurons[day] = max(memory.neurons.get(day, 0.0) - neurons, 0.0)
