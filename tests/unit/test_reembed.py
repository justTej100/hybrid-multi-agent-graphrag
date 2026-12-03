from __future__ import annotations

import pytest

from fakes import HashEmbedder
from ingestion import reembed as module
from ingestion.errors import ServiceBlocked
from ingestion.pacing import EmbeddingBudget


async def _none_today() -> int:
    return 0


class _Table:
    """Stands in for the chunk table: which chunks have a vector from the current model."""

    def __init__(self, count: int):
        self.done: dict[str, list[float]] = {}
        self.rows = [{'chunk_id': str(i), 'content': f'text {i}', 'title': 'Book'} for i in range(count)]

    async def next(self, model: str, limit: int) -> list[dict]:
        return [row for row in self.rows if row['chunk_id'] not in self.done][:limit]

    async def save(self, chunks, vectors, model) -> None:
        for chunk, vector in zip(chunks, vectors, strict=True):
            assert chunk['chunk_id'] not in self.done, 'embedded twice'
            self.done[chunk['chunk_id']] = vector

    async def status(self, model: str) -> dict:
        return {'missing': len(self.rows) - len(self.done)}


@pytest.fixture
def table(monkeypatch: pytest.MonkeyPatch) -> _Table:
    table = _Table(25)
    monkeypatch.setattr(module, 'next_unembedded', table.next)
    monkeypatch.setattr(module, 'save_embeddings', table.save)
    monkeypatch.setattr(module, 'embedding_status', table.status)
    return table


async def test_it_stops_at_a_limit_and_the_next_run_finishes_the_rest(table: _Table) -> None:
    class Limited(HashEmbedder):
        calls = 0

        def embed_documents(self, texts, title=''):
            Limited.calls += 1
            if Limited.calls == 2:
                raise ServiceBlocked('Gemini', 'limit')
            return super().embed_documents(texts, title)

    budget = EmbeddingBudget(per_minute=0, per_day=0, used_today=_none_today)
    budget.per_minute = 10  # sets the batch size
    budget._sleep = lambda seconds: _none_today()
    budget._clock = iter(range(0, 10_000, 100)).__next__
    assert await module.reembed(Limited(), budget, 60) is False
    assert len(table.done) == 10
    assert await module.reembed(Limited(), budget, 60) is True
    assert len(table.done) == 25


async def test_the_minute_limit_waits_and_the_daily_limit_stops() -> None:
    now = [0.0]
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    used = [0]

    async def today() -> int:
        return used[0]

    budget = EmbeddingBudget(per_minute=10, per_day=100, used_today=today, clock=lambda: now[0], sleep=sleep)
    await budget.take(6)
    now[0] = 5
    await budget.take(4)
    assert waits == []
    await budget.take(5)
    assert waits == [55]  # until the first 6 are a minute old
    used[0] = 98
    with pytest.raises(ServiceBlocked, match='INGEST_EMBED_PER_DAY'):
        await budget.take(3)
