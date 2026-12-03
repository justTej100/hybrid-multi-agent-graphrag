from __future__ import annotations

"""How often each guest has chatted, one row per email."""

from datetime import date, datetime
from typing import Any

from data import memory
from data.connection import get_pool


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
