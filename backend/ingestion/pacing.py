from __future__ import annotations

"""Keeps embedding inside Cloudflare's free daily allowance, with a part of it kept for live questions.

Every request is written down in Postgres before it is sent, so the API, the
scheduled runs and the benchmark all count towards one total. The day starts at
00:00 UTC, as Cloudflare's does. The amounts are estimates that run high:
Cloudflare does not say what a request cost.

This never goes past the free allowance, also on an account that would be
billed for more.
"""

import asyncio

from config import FREE_NEURONS_PER_DAY, ingest_neurons_per_day
from data.usage import return_neurons, spend_neurons
from ingestion.embeddings import QUERY_PREFIX, SERVICE, Embedder
from ingestion.errors import ServiceBlocked, status_code


# Only for embedding questions, once reranking has used the rest. Enough for some hundreds of them.
KEPT_FOR_SEARCH = 200


class EmbeddingBudget:
    """Embeds through a daily limit in neurons. Raises ServiceBlocked, before calling, when a request would pass it."""

    def __init__(self, per_day: float, spend=spend_neurons, give_back=return_neurons):
        self.per_day = min(per_day, FREE_NEURONS_PER_DAY)
        self._spend = spend
        self._give_back = give_back

    @classmethod
    def for_books(cls) -> EmbeddingBudget:
        """Stops early, so that questions on the site still get through."""
        return cls(ingest_neurons_per_day())

    @classmethod
    def for_questions(cls) -> EmbeddingBudget:
        return cls(FREE_NEURONS_PER_DAY)

    @classmethod
    def for_reranking(cls) -> EmbeddingBudget:
        """Stops before questions do: a search in the normal order is better than no search."""
        return cls(FREE_NEURONS_PER_DAY - KEPT_FOR_SEARCH)

    async def _within(self, neurons: float, call, *args):
        day = await self._spend(neurons, self.per_day)
        if day is None:
            raise ServiceBlocked(SERVICE, "today's share of the free allowance is used up", daily=True)
        try:
            return await asyncio.to_thread(call, *args)
        except Exception as exc:
            # Refused, so not charged. After a timeout nobody knows, and it stays counted.
            if isinstance(exc, ServiceBlocked) or status_code(exc):
                await self._give_back(neurons, day)
            raise

    async def documents(self, embedder: Embedder, texts: list[str], title: str = '') -> list[list[float]]:
        return await self._within(embedder.neurons(texts), embedder.embed_documents, texts, title)

    async def question(self, embedder: Embedder, text: str) -> list[float]:
        return await self._within(embedder.neurons([QUERY_PREFIX + text]), embedder.embed_query, text)

    async def rerank(self, reranker, query: str, texts: list[str]) -> list[float]:
        return await self._within(reranker.neurons(query, texts), reranker.scores, query, texts)
