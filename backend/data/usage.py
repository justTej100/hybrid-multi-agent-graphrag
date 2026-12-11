from __future__ import annotations

"""What has been used up today: each guest's chats, and the embedding allowance everyone shares."""

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any

from data import memory
from data.connection import borrow, connect, get_pool, using_postgres


async def load_usage(email: str) -> dict[str, Any] | None:
    """The stored row (last_chat_at, day_date, day_count), or None for someone new."""
    pool = await get_pool()
    if pool is None:
        return memory.usage.get(email)
    async with borrow(pool) as conn:
        row = await conn.fetchrow(
            """
            SELECT email, last_chat_at, day_date, day_count
            FROM chat_usage
            WHERE email = $1
            """,
            email,
        )
    return dict(row) if row else None


async def record_chat(email: str, now: datetime, cooldown_seconds: int, daily_limit: int) -> bool:
    """Count one chat, if both limits allow it. False, and nothing is counted, if not.

    Checking and counting are one step, so questions sent at the same moment cannot all pass.
    A day is a UTC day.
    """
    today = now.astimezone(timezone.utc).date()
    if daily_limit <= 0:
        return False
    ready_before = now - timedelta(seconds=cooldown_seconds)
    pool = await get_pool()
    if pool is None:
        # No await from here on, so no other request can come in between.
        row = memory.usage.get(email) or {}
        last = row.get('last_chat_at')
        count = int(row.get('day_count') or 0) if (row.get('day_date') or today) == today else 0
        if (cooldown_seconds > 0 and last is not None and last > ready_before) or count >= daily_limit:
            return False
        memory.usage[email] = {'last_chat_at': now, 'day_date': today, 'day_count': count + 1}
        return True
    async with borrow(pool) as conn:
        # The row stays locked while the WHERE is checked, so the second of two questions sees the first.
        counted = await conn.fetchrow(
            """
            INSERT INTO chat_usage AS u (email, last_chat_at, day_date, day_count)
            VALUES ($1, $2, $3, 1)
            ON CONFLICT (email) DO UPDATE SET
                last_chat_at = EXCLUDED.last_chat_at,
                day_date = EXCLUDED.day_date,
                day_count = CASE
                    WHEN COALESCE(u.day_date, EXCLUDED.day_date) = EXCLUDED.day_date THEN u.day_count + 1
                    ELSE 1
                END
            WHERE ($4 OR u.last_chat_at IS NULL OR u.last_chat_at <= $5)
              AND (COALESCE(u.day_date, EXCLUDED.day_date) <> EXCLUDED.day_date OR u.day_count < $6)
            RETURNING u.day_count
            """,
            email,
            now,
            today,
            cooldown_seconds <= 0,
            ready_before,
            daily_limit,
        )
    return counted is not None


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
