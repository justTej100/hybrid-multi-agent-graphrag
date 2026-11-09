# src/backend/db/knowledge_graph/memory.py
"""In-memory stand-in for Neo4jClient, with the same method names.

Used by tests and by `python -m evaluation demo` so the graph logic can run
without a Neo4j server.
"""

from __future__ import annotations

from collections import defaultdict


class MemoryGraph:
    def __init__(self) -> None:
        self.entities: dict[str, dict] = {}
        self.edges: dict[tuple[str, str, str], dict] = {}
        self.mentions_by_entity: dict[str, set[tuple[str, int]]] = defaultdict(set)

    def close(self) -> None:
        return None

    def ensure_schema(self) -> None:
        return None

    def upsert_entity(self, key: str, name: str, entity_type: str, description: str) -> None:
        current = self.entities.get(key)
        if current is None:
            self.entities[key] = {'key': key, 'name': name, 'type': entity_type, 'description': description}
        elif not current.get('description') and description:
            current['description'] = description

    def add_mention(self, key: str, book_id: str, page_number: int) -> None:
        self.mentions_by_entity[key].add((str(book_id), int(page_number)))

    def upsert_relationship(
        self,
        source_key: str,
        target_key: str,
        relationship_type: str,
        evidence: str,
        book_id: str,
        page_number: int,
    ) -> None:
        self.edges[(source_key, target_key, relationship_type)] = {
            'source': source_key,
            'target': target_key,
            'type': relationship_type,
            'evidence': evidence,
            'book_id': str(book_id),
            'page_number': int(page_number),
        }

    def find_entities(self, keys: list[str]) -> list[dict]:
        return [self.entities[key] for key in keys if key in self.entities]

    def neighbours(self, keys: list[str]) -> list[dict]:
        wanted = set(keys)
        rows = []
        for (source, target, rel), edge in self.edges.items():
            if source in wanted or target in wanted:
                rows.append(
                    {
                        'source': source,
                        'target': target,
                        'relationship': rel,
                        'evidence': edge['evidence'],
                        'book_id': edge['book_id'],
                        'page_number': edge['page_number'],
                    }
                )
        return rows

    def mentions(self, keys: list[str], book_ids: list[str] | None) -> list[dict]:
        allowed = {str(b) for b in book_ids} if book_ids is not None else None
        rows = []
        for key in keys:
            for book_id, page in sorted(self.mentions_by_entity.get(key, ())):
                if allowed is None or book_id in allowed:
                    rows.append({'key': key, 'book_id': book_id, 'page_number': page})
        return rows

    def delete_book(self, book_id: str) -> None:
        book_id = str(book_id)
        for key in list(self.mentions_by_entity):
            self.mentions_by_entity[key] = {m for m in self.mentions_by_entity[key] if m[0] != book_id}
        for edge_key in [k for k, e in self.edges.items() if e['book_id'] == book_id]:
            del self.edges[edge_key]
        for key in [k for k, m in self.mentions_by_entity.items() if not m]:
            self.entities.pop(key, None)
            del self.mentions_by_entity[key]

    def list_entities(self, limit: int) -> list[dict]:
        rows = []
        for entity in list(self.entities.values())[:limit]:
            mention = next(iter(sorted(self.mentions_by_entity.get(entity['key'], ()))), (None, None))
            rows.append(
                {
                    'name': entity['name'],
                    'type': entity['type'],
                    'description': entity['description'],
                    'book_id': mention[0],
                    'page_number': mention[1],
                }
            )
        return rows

    def list_edges(self, limit: int) -> list[dict]:
        rows = []
        for edge in list(self.edges.values())[:limit]:
            rows.append(
                {
                    'source': self.entities.get(edge['source'], {}).get('name', edge['source']),
                    'relationship': edge['type'],
                    'target': self.entities.get(edge['target'], {}).get('name', edge['target']),
                    'evidence': edge['evidence'],
                    'book_id': edge['book_id'],
                    'page_number': edge['page_number'],
                }
            )
        return rows

    def query(self, cypher: str, parameters: dict | None = None):
        raise NotImplementedError('MemoryGraph does not run Cypher.')
