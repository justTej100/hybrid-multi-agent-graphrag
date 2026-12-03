from __future__ import annotations

from types import SimpleNamespace

import pytest

from ingestion.embeddings import VECTOR_SIZE, GeminiEmbedder


class _Gemini:
    """Answers like the real model: one vector per Content, but a list of plain strings gets one merged vector."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.short = False

    def embed_content(self, **kwargs):
        self.calls.append(kwargs)
        contents = kwargs['contents']
        count = 1 if self.short or all(isinstance(item, str) for item in contents) else len(contents)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[float(i), 1.0]) for i in range(count)])


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch) -> _Gemini:
    models = _Gemini()
    monkeypatch.setattr('google.genai.Client', lambda **kwargs: SimpleNamespace(models=models))
    return models


def _texts(call: dict) -> list[str]:
    return [content.parts[0].text for content in call['contents']]


def test_the_model_and_size_match_the_database_column(gemini: _Gemini) -> None:
    from data.connection import SCHEMA_FILE

    GeminiEmbedder(api_key='test-key').embed_query('variance')
    call = gemini.calls[0]
    assert call['model'] == 'gemini-embedding-2'
    assert call['config'].output_dimensionality == VECTOR_SIZE == 768
    assert call['config'].task_type is None  # this model takes the task in the text
    assert f'embedding halfvec({VECTOR_SIZE})' in SCHEMA_FILE.read_text(encoding='utf-8')


def test_questions_and_passages_use_their_own_form(gemini: _Gemini) -> None:
    embedder = GeminiEmbedder(api_key='test-key')
    embedder.embed_query('what is variance?')
    embedder.embed_documents(['Variance is spread.'], title='Intro\nStatistics')
    embedder.embed_documents(['No title here.'])
    assert _texts(gemini.calls[0]) == ['task: search result | query: what is variance?']
    assert _texts(gemini.calls[1]) == ['title: Intro Statistics | text: Variance is spread.']
    assert _texts(gemini.calls[2]) == ['title: none | text: No title here.']


def test_a_batch_is_one_request_with_one_vector_per_passage(gemini: _Gemini) -> None:
    vectors = GeminiEmbedder(api_key='test-key').embed_documents(['a', 'b', 'c'])
    assert [vector[0] for vector in vectors] == [0.0, 1.0, 2.0]
    assert len(gemini.calls) == 1


def test_a_missing_vector_is_an_error_not_a_shifted_book(gemini: _Gemini) -> None:
    gemini.short = True
    with pytest.raises(RuntimeError, match='3 embeddings and got 1'):
        GeminiEmbedder(api_key='test-key').embed_documents(['a', 'b', 'c'])


def test_too_many_texts_are_refused_before_calling(gemini: _Gemini) -> None:
    with pytest.raises(ValueError):
        GeminiEmbedder(api_key='test-key').embed_documents(['a'] * 101)
    assert gemini.calls == []
