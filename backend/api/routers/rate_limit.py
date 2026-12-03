from __future__ import annotations

"""Guest chat rate limits: cooldown between messages + daily cap.

Admins (ADMIN_EMAIL) skip limits. Guests are keyed by lowercased email.
The counts are stored by data/usage.py.
"""

import os
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException

from data.usage import load_usage, save_usage


def guest_cooldown_seconds() -> int:
    raw = os.environ.get('GUEST_CHAT_COOLDOWN_SECONDS', '300').strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 300


def guest_daily_limit() -> int:
    raw = os.environ.get('GUEST_CHAT_DAILY_LIMIT', '10').strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 10


def _today_utc() -> date:
    return datetime.now(timezone.utc).date()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def get_chat_usage(email: str) -> dict[str, Any]:
    """Today's usage for one email. A row from an earlier day counts as zero."""
    key = email.strip().lower()
    today = _today_utc()
    row = await load_usage(key) or {}
    same_day = (row.get('day_date') or today) == today
    return {
        'email': key,
        'last_chat_at': row.get('last_chat_at'),
        'day_date': today,
        'day_count': int(row.get('day_count') or 0) if same_day else 0,
    }


def usage_status(usage: dict[str, Any], *, is_admin: bool) -> dict[str, Any]:
    """Public chat quota snapshot for GET /me."""
    cooldown = guest_cooldown_seconds()
    daily_limit = guest_daily_limit()
    if is_admin:
        return {
            'cooldown_seconds': cooldown,
            'daily_limit': daily_limit,
            'remaining_today': None,
            'retry_after_seconds': 0,
            'unlimited': True,
        }

    today = _today_utc()
    day_count = int(usage.get('day_count') or 0)
    if usage.get('day_date') != today:
        day_count = 0
    remaining = max(0, daily_limit - day_count)

    retry_after = 0
    last = usage.get('last_chat_at')
    if last is not None and cooldown > 0:
        if getattr(last, 'tzinfo', None) is None:
            last = last.replace(tzinfo=timezone.utc)
        elapsed = (_now_utc() - last).total_seconds()
        if elapsed < cooldown:
            retry_after = int(cooldown - elapsed) + 1

    return {
        'cooldown_seconds': cooldown,
        'daily_limit': daily_limit,
        'remaining_today': remaining,
        'retry_after_seconds': retry_after,
        'unlimited': False,
    }


async def check_and_record_chat(email: str, *, is_admin: bool) -> None:
    """Allow admins; enforce guest cooldown + daily cap; record a successful attempt."""
    if is_admin:
        return

    if not email:
        raise HTTPException(status_code=401, detail='Login required.')

    cooldown = guest_cooldown_seconds()
    daily_limit = guest_daily_limit()
    usage = await get_chat_usage(email)
    today = _today_utc()
    day_count = int(usage.get('day_count') or 0)
    if usage.get('day_date') != today:
        day_count = 0

    last = usage.get('last_chat_at')
    retry_after = 0
    if last is not None and cooldown > 0:
        if getattr(last, 'tzinfo', None) is None:
            last = last.replace(tzinfo=timezone.utc)
        elapsed = (_now_utc() - last).total_seconds()
        if elapsed < cooldown:
            retry_after = int(cooldown - elapsed) + 1
            remaining = max(0, daily_limit - day_count)
            raise HTTPException(
                status_code=429,
                detail={
                    'message': f'Guest chat limited to one message every {cooldown // 60 or 1} minute(s). Try again in {retry_after}s.',
                    'retry_after_seconds': retry_after,
                    'remaining_today': remaining,
                },
            )

    if day_count >= daily_limit:
        raise HTTPException(
            status_code=429,
            detail={
                'message': f'Guest daily chat limit reached ({daily_limit}/day). Come back tomorrow or use an admin account.',
                'retry_after_seconds': 0,
                'remaining_today': 0,
            },
        )

    now = _now_utc()
    await save_usage(email.strip().lower(), now, today, day_count + 1)
