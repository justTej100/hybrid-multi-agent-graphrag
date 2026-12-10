"""What a search does when the graph fails or the chosen book is not ready."""

from __future__ import annotations

import pytest

from agents import service
from agents.QueryAgent import _run_graph_search
from data.documents import list_documents, update_document_status
from fakes import FakeChatModel
from retrieval import GraphUnavailable, retrieve

QUESTION = 'how are ridge regression and multicollinearity related'


@pytest.fixture
def broken_graph(demo_library, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args, **kwargs):
        raise RuntimeError('secret address')

    monkeypatch.setattr(demo_library, 'retrieve_pages', fail)


async def test_hybrid_goes_on_with_the_vector_results(broken_graph) -> None:
    result = await retrieve(QUESTION, {'type': 'library'}, 'hybrid', k=3)
    assert result.pages and result.chunks and result.meta['graph'] == 'failed'
    assert all(hit.sources == ['vector'] for hit in result.pages)


async def test_the_benchmark_still_hears_about_it(broken_graph) -> None:
    with pytest.raises(RuntimeError, match='secret address'):
        await retrieve(QUESTION, {'type': 'library'}, 'hybrid', strict=True)


async def test_graph_mode_says_what_is_wrong(broken_graph, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(GraphUnavailable):
        await retrieve(QUESTION, {'type': 'library'}, 'graph')
    monkeypatch.setattr(service, '_llm_override', FakeChatModel())
    with pytest.raises(service.LLMError, match='concept graph did not answer') as failure:
        await service.run_study(query=QUESTION, history=None, scope=None, mode='chat', retrieval_mode='graph')
    assert failure.value.status_code == 503


async def test_a_book_that_is_not_ready_gets_no_facts_from_other_books(demo_library) -> None:
    book = next(row for row in await list_documents() if row['title'] == 'Regression Notes')
    scope = {'type': 'document', 'document_id': book['id']}
    assert await _run_graph_search(QUESTION, scope, QUESTION)
    await update_document_status(book['id'], 'processing')
    assert await _run_graph_search(QUESTION, scope, QUESTION) == ''
    assert await _run_graph_search(QUESTION, {'type': 'document', 'document_id': None}, QUESTION) == ''
