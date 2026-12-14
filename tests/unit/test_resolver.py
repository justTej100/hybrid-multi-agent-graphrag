"""Concepts a model found on a page, cleaned up before they are stored."""

from __future__ import annotations

from knowledge_graph.resolver import EntityResolver


def test_two_spellings_of_a_concept_become_one_and_the_first_wins() -> None:
    found = EntityResolver().resolve_entities([
        {'name': 'Green Leaf', 'type': 'thing', 'description': 'Uses light.'},
        {'name': 'green  leaf', 'description': 'Another text.'},
        {'name': 'GREEN LEAF!'},
    ])
    assert [(item['name'], item['type'], item['description']) for item in found] == [('Green Leaf', 'thing', 'Uses light.')]


def test_what_a_model_gets_wrong_is_dropped_or_filled_in() -> None:
    resolver = EntityResolver()
    assert resolver.resolve_entities(None) == []
    assert resolver.resolve_entities(['leaf', None, {}, {'name': ''}, {'name': ' ? '}, {'name': 'x'}]) == []
    [light] = resolver.resolve_entities([{'name': '  Light ', 'type': None, 'description': None}])
    assert light == {'name': 'Light', 'type': 'concept', 'description': '', 'key': resolver.key('light')}
