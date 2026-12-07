"""The graph builder that uses text rules instead of a model. The text here is made up."""

from __future__ import annotations

import pytest

from config import graph_builder
from data.graph_memory import MemoryGraph
from ingestion.free_extractor import CONCEPTS_ON_A_PAGE, LINKS_ON_A_PAGE, FreeExtractor
from knowledge_graph.adapter import KnowledgeGraphAdapter

PAGES = (
    'Leader election is the way a cluster picks one node. Leader election needs a quorum. '
    'We use this in practice. The Raft protocol starts with leader election.',
    'A quorum is a majority of the nodes. The Raft protocol asks a quorum before it commits.\n\n'
    'Replication copies the log. Replication lag grows under load.',
    'Replication lag means a follower is behind. The Raft protocol limits replication lag. '
    'Finally we see the same thing again and again.',
)


def _read(page: int, pages=PAGES) -> dict:
    return KnowledgeGraphAdapter(MemoryGraph(), FreeExtractor()).read_page(pages[page], 'Book', pages)


def test_recurring_phrases_and_defined_words_become_concepts() -> None:
    first = {entity['key']: entity for entity in _read(0)['entities']}
    assert set(first) == {'quorum', 'raft protocol'}  # leader election is on this page only
    second = {entity['key']: entity for entity in _read(1)['entities']}
    assert second['quorum']['description'] == 'A quorum is a majority of the nodes.'
    assert second['raft protocol']['name'] == 'Raft protocol'


def test_everyday_words_are_not_concepts() -> None:
    keys = {entity['key'] for page in range(3) for entity in _read(page)['entities']}
    assert not keys & {'practice', 'thing', 'way', 'one node', 'finally', 'again', 'load', 'use'}


def test_concepts_that_share_a_sentence_are_linked_with_that_sentence_as_evidence() -> None:
    (edge,) = [edge for edge in _read(2)['edges']]
    assert {edge['source'], edge['target']} == {'raft protocol', 'replication lag'}
    assert edge['type'] == 'RELATED_TO'
    assert edge['evidence'] == 'The Raft protocol limits replication lag.'


def test_a_crowded_page_stays_within_its_limits() -> None:
    names = [f'{a}{b}ation' for a in 'bdfgklmnpr' for b in 'aeiou']
    text = ' '.join(f'Here is the {x} with the {y}.' for x in names for y in names if x < y)
    page = _read(0, (text, text, 'Nothing else.'))
    assert len(page['entities']) == CONCEPTS_ON_A_PAGE and len(page['edges']) == LINKS_ON_A_PAGE


def test_empty_and_wordless_pages_give_nothing() -> None:
    for text in ('', '12 34 (5.6) = 7', '...'):
        assert _read(0, (text, *PAGES)) == {'entities': [], 'edges': [], 'listed': 0}


@pytest.mark.parametrize('hyphen', ['-\n', '\u2010\n', '\u00ad', '\u00ad\n'])
def test_words_split_over_two_lines_are_joined(hyphen) -> None:
    text = f'Here is the repli{hyphen}cation.'
    assert [entity['key'] for entity in _read(0, (text, text))['entities']] == ['replication']


def test_the_same_page_always_gives_the_same_graph() -> None:
    assert _read(1) == _read(1)


@pytest.mark.parametrize(('value', 'builder'), [('', 'ai'), ('free', 'free'), (' FREE ', 'free'), ('other', 'ai')])
def test_a_model_is_the_default(monkeypatch, value, builder) -> None:
    monkeypatch.setenv('GRAPH_BUILDER', value)
    assert graph_builder() == builder


def test_free_needs_no_key_and_wins_over_a_model(monkeypatch) -> None:
    from data import graph
    from knowledge_graph.service import get_kg_adapter

    monkeypatch.setenv('DEEPSEEK_API_KEY', 'not-a-real-key')
    monkeypatch.setattr(graph, 'get_store', MemoryGraph)
    assert get_kg_adapter().builder == 'ai'
    monkeypatch.setenv('GRAPH_BUILDER', 'free')
    assert get_kg_adapter().builder == 'free'
    monkeypatch.delenv('DEEPSEEK_API_KEY')
    assert get_kg_adapter().can_extract
