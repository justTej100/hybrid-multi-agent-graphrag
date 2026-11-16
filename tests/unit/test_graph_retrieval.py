from __future__ import annotations

from db.knowledge_graph.extractor import parse_graph_json
from db.knowledge_graph.memory import MemoryGraph
from db.knowledge_graph.retrieval import entity_key, query_ngrams, rank_pages, seed_weights, spread
from db.KnowledgeGraphAdapter import KnowledgeGraphAdapter


class ScriptedExtractor:
    """Returns whatever graph was queued for the next page."""

    def __init__(self, *graphs: dict):
        self.graphs = list(graphs)

    def extract(self, text: str) -> dict:
        return self.graphs.pop(0)


def _adapter(*graphs: dict) -> KnowledgeGraphAdapter:
    return KnowledgeGraphAdapter(MemoryGraph(), extractor=ScriptedExtractor(*graphs))


def _entity(name: str) -> dict:
    return {'name': name, 'type': 'concept', 'description': ''}


def _rel(source: str, target: str, kind: str = 'RELATED_TO') -> dict:
    return {'source': source, 'target': target, 'type': kind, 'evidence': f'{source} and {target}'}


def test_entity_key_ignores_case_punctuation_and_plurals() -> None:
    assert entity_key('Confidence Intervals') == entity_key('confidence interval')
    assert entity_key('  Ridge   Regression. ') == 'ridge regression'
    assert entity_key('bias') == 'bias'
    assert entity_key('analysis') == 'analysis'


def test_query_ngrams_skip_stopwords_and_one_letter_names() -> None:
    grams = query_ngrams('What is the difference between ridge regression and the lasso?')
    assert 'ridge regression' in grams
    assert 'lasso' in grams
    assert 'what' not in grams and 'the' not in grams
    # The old substring match let an entity called "R" match any question containing the letter r.
    assert 'r' not in query_ngrams('how does R compute a regression')


def test_seed_weights_favour_rare_and_longer_names() -> None:
    weights = seed_weights({'data': 1, 'ridge regression': 2}, {'data': 200, 'ridge regression': 3})
    assert weights['ridge regression'] > weights['data']


def test_spread_shares_weight_with_neighbours_and_decays() -> None:
    scores = spread({'a': 1.0}, [{'a': {'b'}}, {'b': {'c'}}], decay=0.5)
    assert scores['a'] == 1.0
    assert scores['b'] == 0.5
    assert scores['c'] == 0.25


def test_rank_pages_sums_entity_scores() -> None:
    ranked = rank_pages({'a': 1.0, 'b': 0.5}, [('a', 'book', 1), ('b', 'book', 1), ('b', 'book', 2), ('z', 'book', 3)])
    assert [(r['page_number'], r['score']) for r in ranked] == [(1, 1.5), (2, 0.5)]


def test_parse_graph_json_survives_fences_prose_and_junk() -> None:
    fenced = '```json\n{"entities": [{"name": "x"}], "relationships": []}\n```'
    assert parse_graph_json(fenced)['entities'] == [{'name': 'x'}]
    assert parse_graph_json('Here you go: {"entities": [], "relationships": []} done')['entities'] == []
    assert parse_graph_json('not json at all') == {'entities': [], 'relationships': []}
    assert parse_graph_json(None) == {'entities': [], 'relationships': []}
    assert parse_graph_json('[1, 2]') == {'entities': [], 'relationships': []}


def test_extract_and_store_tolerates_messy_model_output() -> None:
    adapter = _adapter(
        {
            'entities': [
                _entity('Variance'),
                {'name': 'Bias'},  # no type or description
                'garbage',  # not an object
                {'type': 'concept'},  # no name
            ],
            'relationships': [
                _rel('Variance', 'Bias'),
                _rel('Variance', 'Mystery Term'),  # endpoint never listed as an entity
                _rel('Variance', 'Bias', 'LOVES'),  # not an allowed relationship
                {'source': 'x'},  # missing fields
                _rel('Bias', 'Bias'),  # self loop
            ],
        }
    )
    stored = adapter.extract_and_store('text', 'book-1', 1)
    assert {e['key'] for e in stored['entities']} == {'variance', 'bias'}
    assert len(stored['relationships']) == 2
    graph = adapter.store
    assert 'mystery term' in graph.entities  # stub entity created so the edge is not dropped
    assert ('variance', 'mystery term', 'RELATED_TO') in graph.edges


def test_same_concept_in_two_books_keeps_both_books_searchable() -> None:
    adapter = _adapter(
        {'entities': [_entity('Ridge Regression')], 'relationships': []},
        {'entities': [_entity('ridge regressions')], 'relationships': []},
    )
    adapter.extract_and_store('a', 'book-a', 10)
    adapter.extract_and_store('b', 'book-b', 20)
    assert len(adapter.store.entities) == 1

    both = adapter.retrieve_pages('explain ridge regression', book_ids=['book-a', 'book-b'])
    assert {(p['document_id'], p['page_number']) for p in both['pages']} == {('book-a', 10), ('book-b', 20)}
    only_b = adapter.retrieve_pages('explain ridge regression', book_ids=['book-b'])
    assert [(p['document_id'], p['page_number']) for p in only_b['pages']] == [('book-b', 20)]


def test_retrieval_follows_edges_to_pages_that_do_not_name_the_query_entity() -> None:
    adapter = _adapter(
        {'entities': [_entity('ridge regression'), _entity('multicollinearity')], 'relationships': [_rel('ridge regression', 'multicollinearity')]},
        {'entities': [_entity('multicollinearity')], 'relationships': []},
    )
    adapter.extract_and_store('p1', 'book', 1)
    adapter.extract_and_store('p2', 'book', 2)
    result = adapter.retrieve_pages('how does ridge regression behave', book_ids=['book'])
    pages = [p['page_number'] for p in result['pages']]
    assert pages[0] == 1
    assert 2 in pages  # reached through the edge, though page 2 never says "ridge regression"
    assert any('multicollinearity' in fact for fact in result['facts'])


def test_no_entity_match_returns_nothing() -> None:
    adapter = _adapter({'entities': [_entity('variance')], 'relationships': []})
    adapter.extract_and_store('p', 'book', 1)
    result = adapter.retrieve_pages('what is the capital of France', book_ids=['book'])
    assert result == {'pages': [], 'facts': [], 'edges': [], 'seeds': []}


def test_delete_book_removes_its_pages_and_orphan_entities() -> None:
    adapter = _adapter(
        {'entities': [_entity('shared'), _entity('only a')], 'relationships': [_rel('shared', 'only a')]},
        {'entities': [_entity('shared')], 'relationships': []},
    )
    adapter.extract_and_store('a', 'book-a', 1)
    adapter.extract_and_store('b', 'book-b', 1)
    adapter.delete_book('book-a')
    assert 'only a' not in adapter.store.entities
    assert 'shared' in adapter.store.entities
    assert adapter.store.edges == {}
    pages = adapter.retrieve_pages('shared', book_ids=None)['pages']
    assert [(p['document_id'], p['page_number']) for p in pages] == [('book-b', 1)]


def test_search_related_concepts_keeps_the_old_row_shape() -> None:
    adapter = _adapter({'entities': [_entity('lasso'), _entity('ridge regression')], 'relationships': [_rel('lasso', 'ridge regression', 'COMPARED_WITH')]})
    adapter.extract_and_store('p', 'book', 1)
    rows = adapter.search_related_concepts('what is the lasso', 10, 'book')
    assert rows == [{'source': 'lasso', 'relationship': 'COMPARED_WITH', 'target': 'ridge regression', 'evidence': 'lasso and ridge regression'}]


def test_the_graph_can_be_read_without_a_deepseek_key() -> None:
    """A public, read-only deployment has no DeepSeek key. Reading must still work."""
    import pytest

    store = MemoryGraph()
    store.upsert_entity('variance', 'variance', 'concept', '')
    store.add_mention('variance', 'book-1', 3)
    reader = KnowledgeGraphAdapter(store, deepseek_api_key='')
    assert reader.can_extract is False
    assert [node['key'] for node in reader.list_graph()['nodes']] == ['variance']
    assert reader.concept('variance')['mentions'] == [{'book_id': 'book-1', 'page_number': 3}]
    with pytest.raises(RuntimeError):
        reader.extract_and_store('text', 'book-1', 1)
