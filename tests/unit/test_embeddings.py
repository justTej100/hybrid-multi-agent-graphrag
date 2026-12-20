from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from data import memory
from ingestion.embeddings import (
    EMBED_MODEL,
    MAX_BATCH,
    QUERY_PREFIX,
    VECTOR_SIZE,
    CloudflareEmbedder,
    CloudflareError,
    get_embedder,
)
from ingestion.errors import ServiceBlocked, as_blocked, is_outage
from ingestion.pacing import EmbeddingBudget


class _Cloudflare:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.reply = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.reply is not None:
            return self.reply
        body = json.loads(request.content)
        data = [[float(i), 1.0] for i in range(len(body['text']))]
        return self.ok(data, body.get('pooling', 'mean'))

    @staticmethod
    def ok(data, pooling: str) -> httpx.Response:
        return httpx.Response(200, json={'success': True, 'result': {'data': data, 'pooling': pooling}})

    def refuse(self, status: int, code: int) -> None:
        self.reply = httpx.Response(status, json={'success': False, 'errors': [{'code': code, 'message': 'SECRET TEXT'}]})

    @property
    def body(self) -> dict:
        return json.loads(self.requests[-1].content)


@pytest.fixture
def server() -> _Cloudflare:
    return _Cloudflare()


@pytest.fixture
def embedder(server: _Cloudflare) -> CloudflareEmbedder:
    return CloudflareEmbedder('account', 'token', transport=httpx.MockTransport(server))


def test_the_request_is_the_documented_one(server, embedder) -> None:
    embedder.embed_documents(['Variance is spread.'], title='Statistics')
    request = server.requests[0]
    assert str(request.url) == (
        'https://api.cloudflare.com/client/v4/accounts/account/ai/run/@cf/baai/bge-base-en-v1.5'
    )
    assert request.headers['authorization'] == 'Bearer token'
    assert server.body == {'text': ['Variance is spread.'], 'pooling': 'cls'}


def test_only_questions_get_the_instruction(server, embedder) -> None:
    embedder.embed_query('what is variance?')
    assert server.body == {'text': [QUERY_PREFIX + 'what is variance?'], 'pooling': 'cls'}


def test_the_pooling_is_part_of_the_recorded_model_and_a_wrong_one_is_refused(server, embedder) -> None:
    assert embedder.model == EMBED_MODEL == '@cf/baai/bge-base-en-v1.5#cls'
    server.reply = server.ok([[1.0]], 'mean')
    with pytest.raises(ServiceBlocked, match='mean pooling'):
        embedder.embed_documents(['a'])


def test_the_vector_size_matches_the_database_column() -> None:
    from data.connection import SCHEMA_FILE

    assert f'embedding halfvec({VECTOR_SIZE})' in SCHEMA_FILE.read_text(encoding='utf-8')


def test_batches(server, embedder) -> None:
    vectors = embedder.embed_documents(['a'] * MAX_BATCH)
    assert [vector[0] for vector in vectors] == [float(i) for i in range(MAX_BATCH)]
    assert len(server.requests) == 1
    with pytest.raises(ValueError):
        embedder.embed_documents(['a'] * (MAX_BATCH + 1))
    assert embedder.embed_documents([]) == []
    assert len(server.requests) == 1


def test_a_missing_vector_is_an_error_not_a_shifted_book(server, embedder) -> None:
    server.reply = server.ok([[1.0]], 'cls')
    with pytest.raises(RuntimeError, match='3 embeddings and got 1'):
        embedder.embed_documents(['a', 'b', 'c'])


@pytest.mark.parametrize(
    ('status', 'code', 'blocked', 'outage'),
    [
        (429, 3036, True, False),
        (429, 3040, False, True),
        (408, 3007, False, True),
        (500, 0, False, True),
        (401, 10000, True, False),
        (404, 7003, True, False),
        (400, 7003, True, False),
        (410, 5028, True, False),
        (400, 3003, False, False),
        (413, 3006, False, False),
    ],
)
def test_what_a_refusal_means(server, embedder, status, code, blocked, outage) -> None:
    server.refuse(status, code)
    with pytest.raises((ServiceBlocked, CloudflareError)) as caught:
        embedder.embed_documents(['a'])
    exc = caught.value
    assert (as_blocked('Cloudflare', exc) is not None, not blocked and is_outage(exc)) == (blocked, outage)
    assert getattr(exc, 'daily', False) is (code == 3036)
    assert 'SECRET' not in str(exc)


def test_missing_keys_are_named(monkeypatch) -> None:
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'account')
    monkeypatch.setenv('CLOUDFLARE_AI_TOKEN', '')
    with pytest.raises(ServiceBlocked, match='CLOUDFLARE_AI_TOKEN is not set'):
        get_embedder()


@pytest.fixture(autouse=True)
def fresh_day():
    memory.reset()
    yield
    memory.reset()


def _used() -> float:
    return sum(memory.neurons.values())


async def test_books_stop_before_questions_do(server, embedder, monkeypatch) -> None:
    text = ['word ' * 250]
    monkeypatch.setenv('INGEST_NEURONS_PER_DAY', str(int(embedder.neurons(text) * 2.5) + 1))
    books = EmbeddingBudget.for_books()
    for _ in range(2):
        await books.documents(embedder, text)
    with pytest.raises(ServiceBlocked) as caught:
        await books.documents(embedder, text)
    assert caught.value.daily
    assert len(server.requests) == 2
    assert await EmbeddingBudget.for_questions().question(embedder, 'why?') == [0.0, 1.0]
    assert _used() == pytest.approx(embedder.neurons(text) * 2 + embedder.neurons([QUERY_PREFIX + 'why?']))


async def test_nothing_goes_past_the_free_allowance_whatever_the_settings(server, embedder, monkeypatch) -> None:
    monkeypatch.setenv('INGEST_NEURONS_PER_DAY', '999999')
    assert EmbeddingBudget.for_books().per_day == EmbeddingBudget(10**9).per_day == 10_000
    memory.reset()
    from datetime import datetime, timezone

    memory.neurons[datetime.now(timezone.utc).date()] = 10_000.0
    with pytest.raises(ServiceBlocked):
        await EmbeddingBudget.for_questions().question(embedder, 'why?')
    assert server.requests == []


async def test_a_refused_request_is_not_counted_but_a_timeout_is(server, embedder) -> None:
    budget = EmbeddingBudget.for_books()
    server.refuse(500, 0)
    with pytest.raises(CloudflareError):
        await budget.documents(embedder, ['a'])
    assert _used() == 0

    def timeout(request):
        raise httpx.ReadTimeout('slow')

    slow = CloudflareEmbedder('account', 'token', transport=httpx.MockTransport(timeout))
    with pytest.raises(httpx.ReadTimeout):
        await budget.documents(slow, ['a'])
    assert _used() == pytest.approx(slow.neurons(['a']))


def test_the_price_is_cloudflares(embedder) -> None:
    assert embedder.neurons(['x ' * 5000] * 100) == pytest.approx(51_200 * 6058 / 1_000_000)


async def test_a_student_is_told_when_search_comes_back(monkeypatch) -> None:
    from agents import service

    class Pipeline:
        async def ainvoke(self, state):
            raise ServiceBlocked('Cloudflare', 'internal detail', daily=True)

    monkeypatch.setattr(service, 'build_pipeline', lambda **_: Pipeline())
    with pytest.raises(service.LLMError, match='back after 00:00 UTC') as caught:
        await service.run_study(query='why?', history=None, scope=None, mode='learn')
    assert caught.value.status_code == 503 and 'internal' not in str(caught.value)


async def test_searches_at_the_same_time_pay_for_one_embedding(server, embedder, monkeypatch) -> None:
    import retrieval

    monkeypatch.setattr('ingestion.embeddings.get_embedder', lambda: embedder)
    retrieval._vectors.clear()
    found = await asyncio.gather(*(retrieval.question_vector('what is a leaf?') for _ in range(4)))
    assert len(server.requests) == 1
    assert {tuple(vector) for vector, _ in found} == {(0.0, 1.0)}
    retrieval._vectors.clear()
    server.refuse(500, 0)
    failed = await asyncio.gather(*(retrieval.question_vector('and a root?') for _ in range(2)), return_exceptions=True)
    assert [type(error) for error in failed] == [CloudflareError, CloudflareError]
    assert not retrieval._asking
