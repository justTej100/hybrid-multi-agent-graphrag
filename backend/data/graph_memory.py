"""In-memory graph store with the same method names as PostgresGraph.

Used by tests and by `python -m evaluation demo` so the graph logic can run
without a database.
"""

from __future__ import annotations

from collections import defaultdict


class MemoryGraph:
    def __init__(self) -> None:
        self.entities: dict[str, dict] = {}
        # (source, target, type) -> {(book, page): evidence}
        self.edges: dict[tuple[str, str, str], dict[tuple[str, int], str]] = {}
        self.mentions_by_entity: dict[str, set[tuple[str, int]]] = defaultdict(set)

    def upsert_entity(self, key: str, name: str, entity_type: str, description: str) -> None:
        current = self.entities.get(key)
        if current is None:
            self.entities[key] = {'key': key, 'name': name, 'type': entity_type, 'description': description}
        elif not current.get('description') and description:
            current['description'] = description

    def add_mention(self, key: str, book_id: str, page_number: int) -> None:
        self.mentions_by_entity[key].add((str(book_id), int(page_number)))

    def save_page(self, book_id: str, page_number: int, entities: list[dict], edges: list[dict]) -> None:
        for entity in entities:
            self.upsert_entity(entity['key'], entity['name'], entity['type'], entity['description'])
            self.add_mention(entity['key'], book_id, page_number)
        for edge in edges:
            pages = self.edges.setdefault((edge['source'], edge['target'], edge['type']), {})
            pages[(str(book_id), int(page_number))] = edge['evidence']

    def delete_pages(self, book_id: str, pages: list[int] | None = None) -> None:
        """Remove what these pages (or the whole book) added, keeping what other pages also state."""

        def gone(place: tuple[str, int]) -> bool:
            return place[0] == str(book_id) and (pages is None or place[1] in pages)

        for key in list(self.mentions_by_entity):
            left = {place for place in self.mentions_by_entity[key] if not gone(place)}
            if left:
                self.mentions_by_entity[key] = left
            else:
                del self.mentions_by_entity[key]
                self.entities.pop(key, None)
        for triple in list(self.edges):
            left_edges = {place: text for place, text in self.edges[triple].items() if not gone(place)}
            if left_edges:
                self.edges[triple] = left_edges
            else:
                del self.edges[triple]

    def delete_book(self, book_id: str) -> None:
        self.delete_pages(book_id)

    def find_entities(self, keys: list[str]) -> list[dict]:
        return [self.entities[key] for key in keys if key in self.entities]

    def neighbours(self, keys: list[str]) -> list[dict]:
        wanted = set(keys)
        rows = []
        for (source, target, rel), pages in sorted(self.edges.items()):
            if source not in wanted and target not in wanted:
                continue
            for (book_id, page), evidence in sorted(pages.items()):
                rows.append(
                    {
                        'source': source,
                        'target': target,
                        'relationship': rel,
                        'evidence': evidence,
                        'book_id': book_id,
                        'page_number': page,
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

    def get_entity(self, key: str) -> dict | None:
        entity = self.entities.get(key)
        return dict(entity) if entity else None

    def list_entities(self, limit: int) -> list[dict]:
        """The most-mentioned concepts first, each with its first page."""
        ordered = sorted(
            self.entities.values(),
            key=lambda entity: (-len(self.mentions_by_entity.get(entity['key'], ())), entity['key']),
        )
        rows = []
        for entity in ordered[:limit]:
            found = sorted(self.mentions_by_entity.get(entity['key'], ()))
            first = found[0] if found else (None, None)
            rows.append(
                {
                    'key': entity['key'],
                    'name': entity['name'],
                    'type': entity['type'],
                    'description': entity['description'],
                    'mention_count': len(found),
                    'book_id': first[0],
                    'page_number': first[1],
                }
            )
        return rows

    def list_edges(self, limit: int, keys: list[str] | None = None) -> list[dict]:
        """Edges with names resolved. With `keys`, only edges between those concepts."""
        wanted = set(keys) if keys is not None else None
        rows = []
        for (source, target, rel) in sorted(self.edges):
            if wanted is not None and (source not in wanted or target not in wanted):
                continue
            (book_id, page), evidence = min(self.edges[(source, target, rel)].items())
            rows.append(
                {
                    'source_key': source,
                    'target_key': target,
                    'source': self.entities.get(source, {}).get('name', source),
                    'relationship': rel,
                    'target': self.entities.get(target, {}).get('name', target),
                    'evidence': evidence,
                    'book_id': book_id,
                    'page_number': page,
                }
            )
        return rows[:limit]

    def counts(self) -> dict[str, int]:
        return {'entities': len(self.entities), 'edges': len(self.edges)}
