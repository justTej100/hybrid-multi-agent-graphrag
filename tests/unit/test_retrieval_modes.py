from __future__ import annotations

import pytest

from agents.LangGraphPipeline import build_pipeline
from fakes import FakeChatModel
from retrieval import GraphUnavailable, retrieve


async def test_vector_mode_returns_ranked_pages_and_chunks(demo_library) -> None:
    result = await retrieve('what does a small p-value tell us', {'type': 'library'}, 'vector', k=3)
    assert result.mode == 'vector'
    assert result.pages and result.chunks
    assert all(hit.sources == ['vector'] for hit in result.pages)
    assert len(result.pages) <= 3


async def test_graph_mode_returns_pages_facts_and_readable_chunks(demo_library) -> None:
    result = await retrieve('how are ridge regression and multicollinearity related', {'type': 'library'}, 'graph', k=3)
    assert result.pages and all(hit.sources == ['graph'] for hit in result.pages)
    assert result.graph_facts
    assert result.chunks  # graph hits are turned into page text the tutor can read
    pages = {(c['document_id'], c['page_number']) for c in result.chunks}
    assert pages <= {hit.key for hit in result.pages}


async def test_hybrid_fuses_both_rankings(demo_library) -> None:
    result = await retrieve('how does the lasso differ from ridge regression', {'type': 'library'}, 'hybrid', k=5)
    sources = {s for hit in result.pages for s in hit.sources}
    assert sources == {'vector', 'graph'}
    scores = [hit.score for hit in result.pages]
    assert scores == sorted(scores, reverse=True)
    both = [hit for hit in result.pages if len(hit.sources) == 2]
    assert both and result.pages[0] in both  # agreement between the two rankings floats to the top


async def test_hybrid_falls_back_to_vector_when_the_question_names_no_known_entity(demo_library) -> None:
    result = await retrieve('tell me something about weather', {'type': 'library'}, 'hybrid', k=3)
    assert result.meta['graph'] == 'no_entity_match'
    assert all(hit.sources == ['vector'] for hit in result.pages)


async def test_document_scope_is_respected_by_every_mode(demo_library) -> None:
    from data.documents import list_documents

    documents = await list_documents()
    regression = next(d for d in documents if d['title'] == 'Regression Notes')
    scope = {'type': 'document', 'document_id': regression['id']}
    for mode in ('vector', 'graph', 'hybrid'):
        result = await retrieve('explain regularization and variance', scope, mode, k=5)
        assert result.pages, mode
        assert {hit.document_id for hit in result.pages} == {str(regression['id'])}, mode


async def test_missing_graph_is_quiet_in_the_app_and_loud_in_the_benchmark() -> None:
    from data.chunks import remember_chunks
    from data.documents import create_document, update_document_status
    from data.memory import reset as reset_memory

    reset_memory()
    document_id = await create_document('Book', status='processing')
    remember_chunks(document_id, [{'chunk_id': 'c1', 'document_id': document_id, 'page_number': 1, 'content': 'variance and spread'}])
    await update_document_status(document_id, 'ready')

    quiet = await retrieve('variance', {'type': 'library'}, 'hybrid')
    assert quiet.meta['graph'] == 'unavailable' and quiet.pages
    with pytest.raises(GraphUnavailable):
        await retrieve('variance', {'type': 'library'}, 'hybrid', strict=True)
    reset_memory()


async def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match='Unknown retrieval mode'):
        await retrieve('x', None, 'telepathy')


async def test_empty_library_returns_nothing() -> None:
    from data.memory import reset as reset_memory

    reset_memory()
    result = await retrieve('anything', {'type': 'library'}, 'vector')
    assert result.pages == [] and result.chunks == []


def _state(mode: str) -> dict:
    return {
        'user_input': 'how does ridge regression handle multicollinearity',
        'mode': 'chat',
        'scope': {'type': 'library'},
        'retrieval_mode': mode,
        'retrieved_chunks': None,
        'retrieved_graph_facts': None,
        'draft_response': None,
        'structured': None,
        'eval_passed': None,
        'eval_feedback': None,
        'eval_detail': None,
        'retry_count': 0,
    }


@pytest.mark.parametrize('mode', ['vector', 'graph', 'hybrid'])
async def test_pipeline_uses_the_requested_strategy_without_asking_the_llm(demo_library, mode) -> None:
    final = await build_pipeline(llm=FakeChatModel()).ainvoke(_state(mode))
    assert final['retrieval_meta']['mode'] == mode
    assert final['retrieved_chunks']
    if mode != 'vector':
        assert final['retrieved_graph_facts']
    else:
        assert not final['retrieved_graph_facts']


async def test_auto_mode_still_lets_the_llm_choose_tools(demo_library) -> None:
    final = await build_pipeline(llm=FakeChatModel()).ainvoke(_state('auto'))
    assert final['retrieval_meta']['tools'] == ['vector_search', 'graph_search']
    assert final['retrieved_chunks']


async def test_auto_mode_falls_back_to_vector_when_the_llm_picks_only_the_graph(demo_library) -> None:
    from langchain_core.messages import AIMessage

    class GraphOnly(FakeChatModel):
        def _respond(self, value):
            if 'which tool' in str(value).lower():
                return AIMessage(content='', tool_calls=[{'name': 'graph_search', 'args': {'query': 'zzz unknown'}, 'id': 'g', 'type': 'tool_call'}])
            return super()._respond(value)

    final = await build_pipeline(llm=GraphOnly()).ainvoke(_state('auto'))
    assert final['retrieved_chunks'], 'the answer model must never be handed an empty context'
