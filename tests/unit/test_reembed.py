from __future__ import annotations

import pytest

from fakes import HashEmbedder
from ingestion import reembed as module
from ingestion.errors import ServiceBlocked
from ingestion.pacing import EmbeddingBudget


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


async def test_it_stops_at_a_limit_and_the_next_run_finishes_the_rest(table: _Table, monkeypatch) -> None:
    class Limited(HashEmbedder):
        calls = 0

        def embed_documents(self, texts, title=''):
            Limited.calls += 1
            if Limited.calls == 2:
                raise ServiceBlocked('Cloudflare', 'limit')
            return super().embed_documents(texts, title)

    monkeypatch.setattr(module, 'MAX_BATCH', 10)
    assert await module.reembed(Limited(), EmbeddingBudget.for_books(), 60) is False
    assert len(table.done) == 10
    assert await module.reembed(Limited(), EmbeddingBudget.for_books(), 60) is True
    assert len(table.done) == 25


async def test_chunks_the_model_would_cut_off_are_reported(table: _Table, caplog) -> None:
    table.rows[3]['content'] = '{};' * 400
    with caplog.at_level('INFO'):
        assert await module.reembed(HashEmbedder(), EmbeddingBudget.for_books(), 60) is True
    assert '1 may be longer than the model reads' in caplog.text
