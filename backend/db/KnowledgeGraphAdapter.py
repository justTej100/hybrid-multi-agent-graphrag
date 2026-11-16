# backend/db/KnowledgeGraphAdapter.py

from __future__ import annotations

import logging

from .knowledge_graph.extractor import GraphExtractor
from .knowledge_graph.resolver import EntityResolver
from .knowledge_graph.retrieval import (
    DEFAULT_DECAY,
    query_ngrams,
    rank_pages,
    seed_weights,
    spread,
)

logger = logging.getLogger(__name__)

ALLOWED_RELATIONSHIPS = {
    'IS_A',
    'USED_FOR',
    'EXTENDS',
    'REQUIRES',
    'RELATED_TO',
    'ESTIMATES',
    'ASSUMES',
    'COMPARED_WITH',
    'APPLIED_TO',
}

# Hub entities such as "data" touch hundreds of others. Cap how many
# neighbours each hop may add so one hub cannot swamp the ranking.
MAX_NEIGHBOURS_PER_HOP = 40


class KnowledgeGraphAdapter:
    def __init__(
        self,
        store,
        deepseek_api_key: str | None = None,
        extractor=None,
        hops: int = 2,
        decay: float = DEFAULT_DECAY,
    ):
        """`store` is PostgresGraph in the app, MemoryGraph in tests and the offline demo."""
        self.store = store
        # Extraction needs DeepSeek (or an injected extractor). Reading the graph does not.
        if extractor is None and deepseek_api_key:
            extractor = GraphExtractor(api_key=deepseek_api_key)
        self.extractor = extractor
        self.can_extract = extractor is not None
        self.resolver = EntityResolver()
        self.hops = hops
        self.decay = decay

    # ------------------------------------------------------------------ ingest

    def extract_and_store(self, text: str, book_id: str, page_number: int) -> dict:
        if self.extractor is None:
            raise RuntimeError('Graph extraction needs DEEPSEEK_API_KEY.')
        graph = self.extractor.extract(text) or {}
        entities = self.resolver.resolve_entities(graph.get('entities') or [])
        known = {entity['key'] for entity in entities}

        for entity in entities:
            self._store_entity(entity['key'], entity['name'], entity['type'], entity['description'], book_id, page_number)

        stored: list[dict] = []
        for relationship in graph.get('relationships') or []:
            if not isinstance(relationship, dict):
                continue
            relationship_type = str(relationship.get('type') or '').strip().upper().replace(' ', '_')
            if relationship_type not in ALLOWED_RELATIONSHIPS:
                continue
            source_name = str(relationship.get('source') or '').strip()
            target_name = str(relationship.get('target') or '').strip()
            source_key = self.resolver.key(source_name)
            target_key = self.resolver.key(target_name)
            if len(source_key) < 2 or len(target_key) < 2 or source_key == target_key:
                continue
            # The model sometimes names an endpoint it did not list as an entity.
            for key, name in ((source_key, source_name), (target_key, target_name)):
                if key not in known:
                    self._store_entity(key, name, 'concept', '', book_id, page_number)
                    known.add(key)
            evidence = str(relationship.get('evidence') or '').strip()
            self.store.upsert_relationship(
                source_key, target_key, relationship_type, evidence, str(book_id), int(page_number)
            )
            stored.append(
                {'source': source_name, 'target': target_name, 'type': relationship_type, 'evidence': evidence}
            )

        return {'entities': entities, 'relationships': stored}

    def _store_entity(self, key, name, entity_type, description, book_id, page_number) -> None:
        self.store.upsert_entity(key, name, entity_type, description)
        self.store.add_mention(key, str(book_id), int(page_number))

    def delete_book(self, book_id: str) -> None:
        self.store.delete_book(str(book_id))

    # --------------------------------------------------------------- retrieval

    def retrieve_pages(
        self,
        query: str,
        book_ids: list[str] | None = None,
        limit: int = 10,
    ) -> dict:
        """Rank pages for a question.

        Returns {'pages': [{document_id, page_number, score, entities}],
                 'facts': [str], 'edges': [{source, relationship, target, evidence}],
                 'seeds': [entity key]}.
        """
        empty = {'pages': [], 'facts': [], 'edges': [], 'seeds': []}
        grams = query_ngrams(query)
        matched_keys = [row['key'] for row in self.store.find_entities(grams)]
        if not matched_keys:
            return empty

        seed_mentions = self.store.mentions(matched_keys, book_ids)
        counts: dict[str, int] = {}
        for row in seed_mentions:
            counts[row['key']] = counts.get(row['key'], 0) + 1
        in_scope = [key for key in matched_keys if counts.get(key)]
        if not in_scope:
            return empty
        seeds = seed_weights({key: len(key.split()) for key in in_scope}, counts)

        hops: list[dict[str, set[str]]] = []
        edges_seen: list[dict] = []
        frontier = sorted(seeds)
        visited = set(seeds)
        for _ in range(self.hops):
            rows = self.store.neighbours(frontier)
            edges_seen.extend(rows)
            neighbours: dict[str, set[str]] = {}
            for row in rows:
                neighbours.setdefault(row['source'], set()).add(row['target'])
                neighbours.setdefault(row['target'], set()).add(row['source'])
            hops.append(neighbours)
            new_keys = sorted({other for key in frontier for other in neighbours.get(key, ()) if other not in visited})
            frontier = new_keys[:MAX_NEIGHBOURS_PER_HOP]
            visited.update(frontier)
            if not frontier:
                break

        scores = spread(seeds, hops, self.decay)
        mentions = self.store.mentions(sorted(scores), book_ids)
        tuples = [(row['key'], str(row['book_id']), int(row['page_number'])) for row in mentions]
        pages = rank_pages(scores, tuples)[:limit]

        names = {row['key']: row['name'] for row in self.store.find_entities(sorted(visited))}
        edge_rows = self._seed_edges(edges_seen, set(seeds), names, book_ids)
        facts = [
            f"{edge['source']} {edge['relationship']} {edge['target']}: {edge['evidence']}".strip()
            for edge in edge_rows
        ]
        return {'pages': pages, 'facts': facts, 'edges': edge_rows, 'seeds': sorted(seeds)}

    @staticmethod
    def _seed_edges(
        edges: list[dict], seeds: set[str], names: dict[str, str], book_ids: list[str] | None
    ) -> list[dict]:
        """Edges that touch a seed entity, de-duplicated and limited to the searched books."""
        allowed = {str(b) for b in book_ids} if book_ids is not None else None
        rows: list[dict] = []
        seen: set[tuple] = set()
        for edge in edges:
            if edge['source'] not in seeds and edge['target'] not in seeds:
                continue
            if allowed is not None and edge.get('book_id') is not None and str(edge['book_id']) not in allowed:
                continue
            marker = (edge['source'], edge['relationship'], edge['target'])
            if marker in seen:
                continue
            seen.add(marker)
            rows.append(
                {
                    'source': names.get(edge['source'], edge['source']),
                    'relationship': edge['relationship'],
                    'target': names.get(edge['target'], edge['target']),
                    'evidence': (edge.get('evidence') or '').strip(),
                }
            )
        return rows

    def search_related_concepts(self, concept: str, limit: int = 10, book_id: str | None = None):
        """Relationship rows for entities named in the query (used by the LLM's graph tool)."""
        book_ids = [book_id] if book_id else None
        return self.retrieve_pages(concept, book_ids=book_ids, limit=1)['edges'][:limit]

    def list_graph(self, node_limit: int = 150, edge_limit: int = 600) -> dict:
        """The most-mentioned concepts and the edges between them, for the viewer."""
        nodes = self.store.list_entities(node_limit)
        keys = [node['key'] for node in nodes]
        edges = self.store.list_edges(edge_limit, keys=keys)
        return {'nodes': nodes, 'edges': edges, 'totals': self.store.counts()}

    def concept(self, key: str) -> dict | None:
        """One concept: its details, every page that mentions it, and its direct links."""
        entity = self.store.get_entity(key)
        if entity is None:
            return None
        mentions = [
            {'book_id': str(row['book_id']), 'page_number': int(row['page_number'])}
            for row in self.store.mentions([key], None)
        ]
        rows = self.store.neighbours([key])
        others = sorted({row['target'] if row['source'] == key else row['source'] for row in rows})
        names = {row['key']: row['name'] for row in self.store.find_entities(others)}
        links = []
        for row in rows:
            outgoing = row['source'] == key
            other = row['target'] if outgoing else row['source']
            links.append(
                {
                    'key': other,
                    'name': names.get(other, other),
                    'relationship': row['relationship'],
                    'direction': 'out' if outgoing else 'in',
                    'evidence': (row.get('evidence') or '').strip(),
                    'book_id': row.get('book_id'),
                    'page_number': row.get('page_number'),
                }
            )
        return {**entity, 'mentions': mentions, 'links': links}

    def close(self):
        self.store.close()
