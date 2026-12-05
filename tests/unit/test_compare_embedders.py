"""Comparing embedding models: same chunks and questions, vectors kept on disk, live vectors left alone."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from data.chunks import list_chunks
from evaluation import embedders, runner
from evaluation.__main__ import main
from evaluation.dataset import load_questions
from evaluation.report import render_markdown, score_run
from fakes import HashEmbedder
from ingestion.errors import ServiceBlocked

SAMPLE = Path(__file__).resolve().parents[2] / 'backend' / 'evaluation' / 'sample_questions.json'


class _Counting(HashEmbedder):
    def __init__(self, name: str, useless: bool = False):
        self.model = name
        self.useless = useless
        self.passages: list[str] = []
        self.questions: list[str] = []
        self.stop_after: int | None = None

    def _vector(self, text: str) -> list[float]:
        return [1.0, 0.0] if self.useless else HashEmbedder().embed_query(text)

    def embed_documents(self, texts, title=''):
        if self.stop_after is not None and len(self.passages) >= self.stop_after:
            raise ServiceBlocked('Test', 'limit')
        self.passages += texts
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        self.questions.append(text)
        return self._vector(text)


@pytest.fixture
def models(demo_library, monkeypatch: pytest.MonkeyPatch) -> dict[str, _Counting]:
    """Two models over the demo books. The database already holds the good model's vectors for the first book."""
    fakes = {'good': _Counting('good#1'), 'poor': _Counting('poor', useless=True)}

    def factory(embedder):
        return lambda: embedders.Model(
            embedder,
            lambda texts, title: asyncio.to_thread(embedder.embed_documents, texts, title),
            lambda text: asyncio.to_thread(embedder.embed_query, text),
        )

    async def chunks(document_ids, model):
        rows = []
        for document_id in document_ids:
            stored = model == 'good#1' and document_id == document_ids[0]
            for chunk in await list_chunks(document_id):
                vector = HashEmbedder().embed_query(chunk['text']) if stored else None
                rows.append({**chunk, 'title': document_id, 'vector': vector})
        return rows

    monkeypatch.setattr(embedders, 'MODELS', {name: factory(fake) for name, fake in fakes.items()})
    monkeypatch.setattr(embedders, 'chunks_with_vectors', chunks)
    monkeypatch.setattr(runner, 'using_postgres', lambda: True)
    return fakes


async def _compare(names: list[str], folder: Path):
    return await runner.compare_embedders(load_questions(SAMPLE), names, folder, depth=5, progress=lambda _: None)


async def test_both_models_answer_the_same_questions_and_are_scored_as_a_pair(models, tmp_path) -> None:
    run = await _compare(['good', 'poor'], tmp_path)
    assert not [result for result in run.results if result.error]
    rows = score_run(run, [1, 3])
    hits = {name: sum(row['hit@1'] for row in rows if row['mode'] == name) for name in models}
    assert hits['good'] > hits['poor']
    assert '## Against the good baseline' in render_markdown(run, rows, [1, 3], 3, 'good', 0, 'library')
    # Only what the database did not have was embedded.
    assert 0 < len(models['good'].passages) < len(models['poor'].passages)


async def test_a_second_run_embeds_nothing(models, tmp_path) -> None:
    first = await _compare(['good', 'poor'], tmp_path)
    before = {name: (len(fake.passages), len(fake.questions)) for name, fake in models.items()}
    second = await _compare(['good', 'poor'], tmp_path)
    assert {name: (len(fake.passages), len(fake.questions)) for name, fake in models.items()} == before
    assert [r.ranked for r in second.results] == [r.ranked for r in first.results]
    saved = ''.join(path.read_text(encoding='utf-8') for path in tmp_path.iterdir())
    assert saved and 'variance' not in saved.lower()  # hashes, not book text


async def test_a_limit_keeps_what_was_done(models, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(embedders, 'MAX_BATCH', 2)
    poor = models['poor']
    poor.stop_after = 4
    with pytest.raises(RuntimeError, match='run it again'):
        await _compare(['poor'], tmp_path)
    file = next(tmp_path.iterdir())
    file.write_text(file.read_text(encoding='utf-8') + '["cut o', encoding='utf-8')  # and then it was killed
    poor.stop_after = None
    await _compare(['poor'], tmp_path)
    assert len(poor.passages) == len(set(poor.passages))  # nothing was embedded twice
    done = len(poor.passages)
    await _compare(['poor'], tmp_path)
    assert len(poor.passages) == done


def test_it_needs_a_database_and_known_models(capsys) -> None:
    assert main(['embedders', str(SAMPLE), '--include-drafts']) == 2
    assert 'needs DATABASE_URL' in capsys.readouterr().err
    assert main(['embedders', str(SAMPLE), '--include-drafts', '--models', 'bge,other']) == 2
    assert 'Unknown model(s): other' in capsys.readouterr().err
