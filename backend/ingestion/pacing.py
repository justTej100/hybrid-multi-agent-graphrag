from __future__ import annotations

import asyncio

from config import FREE_NEURONS_PER_DAY, ingest_neurons_per_day
from data.usage import return_neurons, spend_neurons
from ingestion.embeddings import QUERY_PREFIX, SERVICE, Embedder
from ingestion.errors import ServiceBlocked, status_code


KEPT_FOR_SEARCH = 200


class EmbeddingBudget:
    def __init__(self, per_day: float, spend=spend_neurons, give_back=return_neurons):
        self.per_day = min(per_day, FREE_NEURONS_PER_DAY)
        self._spend = spend
        self._give_back = give_back

    @classmethod
    def for_books(cls) -> EmbeddingBudget:
        return cls(ingest_neurons_per_day())

    @classmethod
    def for_questions(cls) -> EmbeddingBudget:
        return cls(FREE_NEURONS_PER_DAY)

    @classmethod
    def for_reranking(cls) -> EmbeddingBudget:
        return cls(FREE_NEURONS_PER_DAY - KEPT_FOR_SEARCH)

    async def _within(self, neurons: float, call, *args):
        day = await self._spend(neurons, self.per_day)
        if day is None:
            raise ServiceBlocked(SERVICE, "today's share of the free allowance is used up", daily=True)
        try:
            return await asyncio.to_thread(call, *args)
        except Exception as exc:
            if isinstance(exc, ServiceBlocked) or status_code(exc):
                await self._give_back(neurons, day)
            raise

    async def documents(self, embedder: Embedder, texts: list[str], title: str = '') -> list[list[float]]:
        return await self._within(embedder.neurons(texts), embedder.embed_documents, texts, title)

    async def question(self, embedder: Embedder, text: str) -> list[float]:
        return await self._within(embedder.neurons([QUERY_PREFIX + text]), embedder.embed_query, text)

    async def rerank(self, reranker, query: str, texts: list[str]) -> list[float]:
        return await self._within(reranker.neurons(query, texts), reranker.scores, query, texts)
