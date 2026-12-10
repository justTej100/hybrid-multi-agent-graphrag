"""A concept that touches hundreds of others: which of them the search follows."""

from __future__ import annotations

from data.graph_memory import MemoryGraph
from knowledge_graph import adapter as adapter_module
from knowledge_graph.adapter import KnowledgeGraphAdapter
from knowledge_graph.ranking import strongest_neighbours


def _row(source: str, target: str, book: str = 'b1', page: int = 1) -> dict:
    return {'source': source, 'target': target, 'relationship': 'USES', 'book_id': book, 'page_number': page}


def test_neighbours_stated_on_more_pages_come_first() -> None:
    rows = [_row('hub', 'alpha'), _row('zeta', 'hub'), _row('hub', 'zeta', page=2), _row('hub', 'seen'), _row('x', 'y')]
    assert strongest_neighbours(rows, {'hub': 1.0}, {'hub', 'seen'}, None, 5) == ['zeta', 'alpha']


def test_pages_of_other_books_and_weak_concepts_count_for_less() -> None:
    rows = [_row('hub', 'other', 'b2', page) for page in range(5)] + [_row('hub', 'mine'), _row('minor', 'aside')]
    weights = {'hub': 1.0, 'minor': 0.2}
    assert strongest_neighbours(rows, weights, set(weights), ['b1'], 3) == ['mine', 'aside', 'other']


def test_the_search_follows_the_strongest_neighbour_past_the_cap(monkeypatch) -> None:
    monkeypatch.setattr(adapter_module, 'MAX_NEIGHBOURS_PER_HOP', 2)
    store = MemoryGraph()

    def page(number: int, *edges: tuple[str, str]) -> None:
        names = sorted({name for edge in edges for name in edge})
        store.save_page(
            'b1', number, [{'key': n, 'name': n, 'type': 'concept', 'description': ''} for n in names],
            [{'source': a, 'target': b, 'type': 'USES', 'evidence': ''} for a, b in edges],
        )

    page(1, ('hub', 'aaa'), ('hub', 'bbb'), ('hub', 'ccc'), ('hub', 'zzz'))
    page(2, ('hub', 'zzz'))
    page(9, ('zzz', 'treasure'))
    found = KnowledgeGraphAdapter(store).retrieve_pages('hub', ['b1'])
    scores = {row['page_number']: row for row in found['pages']}
    assert 'treasure' in scores[9]['entities']
