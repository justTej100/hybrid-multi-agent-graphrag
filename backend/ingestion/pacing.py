from __future__ import annotations

"""Keeps book embedding under a share of Gemini's quota, so questions on the live site still get through."""

import asyncio
import time
from collections import deque

from config import embed_per_day, embed_per_minute
from data.chunks import embedded_today
from ingestion.errors import ServiceBlocked


class EmbeddingBudget:
    """Call take(n) before embedding n texts. It waits for the minute limit and raises at the daily one."""

    def __init__(
        self,
        per_minute: int | None = None,
        per_day: int | None = None,
        used_today=embedded_today,
        clock=time.monotonic,
        sleep=asyncio.sleep,
    ):
        self.per_minute = embed_per_minute() if per_minute is None else per_minute
        self.per_day = embed_per_day() if per_day is None else per_day
        self._used_today = used_today
        self._clock = clock
        self._sleep = sleep
        self._recent: deque[tuple[float, int]] = deque()

    async def take(self, count: int) -> None:
        if self.per_day and await self._used_today() + count > self.per_day:
            raise ServiceBlocked(
                'Gemini embeddings', f'today\'s share is used up (INGEST_EMBED_PER_DAY={self.per_day})'
            )
        while self.per_minute:
            now = self._clock()
            while self._recent and self._recent[0][0] <= now - 60:
                self._recent.popleft()
            used = sum(size for _, size in self._recent)
            if not self._recent or used + count <= self.per_minute:
                break
            await self._sleep(self._recent[0][0] + 60 - now)
        self._recent.append((self._clock(), count))
