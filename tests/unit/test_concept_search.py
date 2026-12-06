"""Finding concepts by meaning, when a question does not name them."""

from __future__ import annotations

import pytest

import retrieval
from agents.LangGraphPipeline import build_pipeline
from data.graph_memory import MemoryGraph
from fakes import FakeChatModel, HashEmbedder
from ingestion.embeddings import set_embedder
from ingestion.errors import ServiceBlocked
from ingestion.pacing import EmbeddingBudget
from ingestion.reembed import embed_concepts
from knowledge_graph.adapter import KnowledgeGraphAdapter
from knowledge_graph.service import set_kg_adapter

VECTORS = {'variance': [1.0, 0.0, 0.0], 'lasso': [0.0, 1.0, 0.0], 'spread': [0.9, 0.1, 0.0]}


@pytest.fixture
def adapter() -> KnowledgeGraphAdapter:
    store = MemoryGraph()
    for page, (key, vector) in enumerate(VECTORS.items(), start=1):
        store.save_page('book', page, [{'key': key, 'name': key, 'type': 'concept', 'description': ''}], [])
        store.save_embeddings([{'key': key, 'text': key}], [vector], 'm')
    return KnowledgeGraphAdapter(store)


def test_a_question_that_names_nothing_finds_what_it_means(adapter) -> None:
    question = 'how far apart are the numbers'
    assert adapter.retrieve_pages(question, ['book'])['pages'] == []
    result = adapter.retrieve_pages(question, ['book'], vector=[1.0, 0.0, 0.0], model='m')
    assert [page['page_number'] for page in result['pages']] == [1, 3]
    assert result['by_meaning'] == result['seeds'] == ['spread', 'variance']


def test_an_unrelated_question_still_finds_nothing(adapter, monkeypatch) -> None:
    unrelated = [0.5, 0.5, 0.7]  # about 0.5 to 0.55 from every concept
    assert adapter.retrieve_pages('capital of France', ['book'], vector=unrelated, model='m')['pages'] == []
    monkeypatch.setenv('CONCEPT_MATCH_THRESHOLD', '0.4')
    assert adapter.retrieve_pages('capital of France', ['book'], vector=unrelated, model='m')['pages']


def test_vectors_of_another_model_or_book_are_ignored(adapter) -> None:
    assert adapter.retrieve_pages('x', ['book'], vector=[1.0, 0.0, 0.0], model='other')['pages'] == []
    assert adapter.retrieve_pages('x', ['elsewhere'], vector=[1.0, 0.0, 0.0], model='m')['pages'] == []


def test_a_named_concept_counts_for_more_than_a_similar_one(adapter) -> None:
    result = adapter.retrieve_pages('what is the lasso', ['book'], vector=[1.0, 0.0, 0.0], model='m')
    assert [page['page_number'] for page in result['pages']] == [2, 1, 3]
    assert result['by_meaning'] == ['spread', 'variance']


async def test_a_description_that_arrives_later_is_embedded_again() -> None:
    store = MemoryGraph()
    set_kg_adapter(KnowledgeGraphAdapter(store))
    budget = EmbeddingBudget.for_books()
    entity = {'key': 'leaf', 'name': 'Leaf', 'type': 'concept', 'description': ''}
    store.save_page('b', 1, [entity], [])
    assert await embed_concepts(HashEmbedder(), budget, lambda: False) is True
    assert store.count_unembedded('hash-embedder') == 0
    store.save_page('b', 2, [{**entity, 'description': 'catches light'}], [])
    assert store.next_unembedded('hash-embedder', 9) == [{'key': 'leaf', 'text': 'Leaf: catches light'}]
    assert store.count_unembedded('new-model') == 1

    class Empty(HashEmbedder):
        def embed_documents(self, texts, title=''):
            raise ServiceBlocked('Cloudflare', 'limit', daily=True)

    assert await embed_concepts(Empty(), budget, lambda: False) is False
    assert await embed_concepts(HashEmbedder(), budget, lambda: False) is True
    set_kg_adapter(None)


@pytest.fixture
def embedder(demo_library, monkeypatch):
    """The demo books, with a question embedder that counts and a chunk search that needs its vector."""

    class Counting(HashEmbedder):
        asked: list[str] = []

        def embed_query(self, text):
            self.asked.append(text)
            return super().embed_query(text)

    async def nearest(vector, model, document_ids, limit):
        return await retrieval.keyword_search('variance', document_ids, limit)

    counting = Counting()
    counting.asked = []
    set_embedder(counting)
    retrieval._vectors.clear()
    monkeypatch.setattr(retrieval, 'using_postgres', lambda: True)
    monkeypatch.setattr(retrieval, 'nearest_chunks', nearest)
    yield counting
    set_embedder(None)
    retrieval._vectors.clear()


async def test_one_question_is_embedded_once(embedder) -> None:
    result = await retrieval.retrieve('how scattered are values', {'type': 'library'}, 'hybrid')
    assert embedder.asked == ['how scattered are values']
    assert result.meta['graph_by_meaning'] == []
    await retrieval.retrieve('how scattered are values', {'type': 'library'}, 'graph')
    assert len(embedder.asked) == 1


async def test_the_graph_works_by_name_when_the_question_cannot_be_embedded(embedder) -> None:
    def refuse(text):
        raise ServiceBlocked('Cloudflare', 'limit', daily=True)

    embedder.embed_query = refuse
    result = await retrieval.retrieve('what is the lasso', {'type': 'library'}, 'graph')
    assert result.pages and result.meta['graph_seeds'] == ['lasso']


async def test_the_tutor_choosing_both_tools_embeds_one_question(embedder) -> None:
    state = {'user_input': 'q', 'mode': 'chat', 'scope': {'type': 'library'}, 'retry_count': 2}
    await build_pipeline(llm=FakeChatModel()).ainvoke(state)
    assert len(embedder.asked) == 1
