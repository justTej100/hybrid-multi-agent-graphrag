"""The second look at search results: what is sent, what it costs, and that a failure changes nothing."""

from __future__ import annotations

import json

import httpx
import pytest

from agents.LangGraphPipeline import build_pipeline
from data import memory
from fakes import FakeChatModel
from ingestion.errors import ServiceBlocked
from ingestion.pacing import KEPT_FOR_SEARCH, EmbeddingBudget
from reranking import CANDIDATES, CloudflareReranker, get_reranker, rerank, set_reranker
from retrieval import retrieve

LIBRARY = {'type': 'library'}


def _chunks(count: int) -> list[dict]:
    return [{'chunk_id': str(n), 'document_id': 'd', 'page_number': n, 'text': f'text {n}'} for n in range(count)]


class Backwards:
    """Prefers whatever came last."""

    def __init__(self, cost: float = 1.0):
        self.cost = cost
        self.seen: list[int] = []

    def neurons(self, query, texts):
        return self.cost

    def scores(self, query, texts):
        self.seen.append(len(texts))
        return [float(index) for index in range(len(texts))]


@pytest.fixture(autouse=True)
def _clean():
    memory.neurons.clear()
    yield
    set_reranker(None)
    memory.neurons.clear()


def _cloudflare(reply) -> tuple[CloudflareReranker, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def handle(request):
        requests.append(request)
        return reply

    return CloudflareReranker('account', 'token', transport=httpx.MockTransport(handle)), requests


def test_the_request_and_the_order_of_the_answer() -> None:
    # Cloudflare names each passage by its place in the request, best first.
    rows = [{'id': 1, 'score': 3.5}, {'id': 0, 'score': -2.0}]
    reranker, requests = _cloudflare(httpx.Response(200, json={'success': True, 'result': {'response': rows}}))
    assert reranker.scores('why', ['a', 'b']) == [-2.0, 3.5]
    assert requests[0].url.path.endswith('/accounts/account/ai/run/@cf/baai/bge-reranker-base')
    assert json.loads(requests[0].content) == {'query': 'why', 'contexts': [{'text': 'a'}, {'text': 'b'}], 'top_k': 2}


@pytest.mark.parametrize('rows', [[], [{'id': 0, 'score': 1.0}], [{'id': 0, 'score': 1.0}, {'id': 7, 'score': 1.0}]])
def test_an_incomplete_answer_is_an_error(rows) -> None:
    reranker, _ = _cloudflare(httpx.Response(200, json={'result': {'response': rows}}))
    with pytest.raises(RuntimeError):
        reranker.scores('why', ['a', 'b'])


def test_a_full_question_costs_a_few_neurons() -> None:
    reranker, _ = _cloudflare(httpx.Response(200))
    page = 'The variance of a sample shows how far the values are spread around their mean. ' * 15  # 1,200 characters
    assert 1 < reranker.neurons('How is the variance of a sample computed?', [page] * CANDIDATES) < 5


async def test_the_best_candidates_are_reordered_and_the_rest_follow() -> None:
    set_reranker(Backwards())
    chunks, state = await rerank('q', _chunks(6), candidates=4)
    assert [chunk['chunk_id'] for chunk in chunks] == ['3', '2', '1', '0', '4', '5'] and state == 'ok'
    assert sum(memory.neurons.values()) == 1.0


async def test_a_failure_keeps_the_normal_order() -> None:
    for error in (httpx.ReadTimeout('slow'), ServiceBlocked('Cloudflare', 'limit', daily=True), KeyError('result')):

        class Broken(Backwards):
            def scores(self, query, texts):
                raise error

        set_reranker(Broken())
        assert await rerank('q', _chunks(3)) == (_chunks(3), 'skipped')


async def test_it_stops_before_the_allowance_for_searching_is_touched() -> None:
    reranker = Backwards(cost=KEPT_FOR_SEARCH)
    set_reranker(reranker)
    spent = 10_000 - 2 * KEPT_FOR_SEARCH + 1
    assert await EmbeddingBudget.for_questions()._spend(spent, 10_000)
    assert (await rerank('q', _chunks(3)))[1] == 'skipped'
    assert reranker.seen == [] and sum(memory.neurons.values()) == spent


async def test_it_can_be_turned_off_and_needs_keys(monkeypatch) -> None:
    assert get_reranker() is None  # no database and no keys in the tests
    set_reranker(Backwards())
    monkeypatch.setenv('RERANK', 'no')
    assert get_reranker() is None
    assert (await rerank('q', _chunks(3)))[1] == 'off'


@pytest.mark.parametrize('mode', ['vector', 'graph', 'hybrid'])
async def test_every_mode_ranks_pages_by_their_best_chunk(demo_library, mode) -> None:
    question = 'how does ridge regression handle multicollinearity'
    before = await retrieve(question, LIBRARY, mode, k=5, candidates=0)

    class LikesTheThird(Backwards):
        def scores(self, query, texts):
            return [100.0 if index == 2 else -float(index) for index in range(len(texts))]

    set_reranker(LikesTheThird())
    after = await retrieve(question, LIBRARY, mode, k=5)
    assert (before.meta['rerank'], after.meta['rerank']) == ('off', 'ok')
    first, second, third = [hit.key for hit in before.pages[:3]]
    # Where the graph had a say, its order still counts and one opinion does not overrule it.
    expected = [third, first, second] if mode == 'vector' else [first, third, second]
    assert [hit.key for hit in after.pages[:3]] == expected
    assert [(c['document_id'], c['page_number']) for c in after.chunks[:5]] == [hit.key for hit in after.pages]
    assert len({chunk['chunk_id'] for chunk in after.chunks}) == len(after.chunks)


async def test_the_tutor_reranks_too_and_steps_share_the_candidates(demo_library) -> None:
    from test_steps import Splitter

    reranker = Backwards()
    set_reranker(reranker)
    state = {'user_input': 'q', 'mode': 'chat', 'scope': LIBRARY, 'retry_count': 2}
    await build_pipeline(llm=FakeChatModel()).ainvoke(state)
    assert reranker.seen == [12]  # all there is in the demo library
    reranker.seen.clear()
    final = await build_pipeline(llm=Splitter()).ainvoke(state)
    assert len(reranker.seen) == 2 and sum(reranker.seen) <= CANDIDATES
    assert final['retrieval_meta']['rerank'] == 'ok'
