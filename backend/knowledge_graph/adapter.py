from __future__ import annotations

import logging

from config import concept_match_threshold

from .ranking import (
    DEFAULT_DECAY,
    add_meaning,
    query_ngrams,
    rank_pages,
    seed_weights,
    spread,
    strongest_neighbours,
)
from .relationships import RELATIONSHIPS
from .resolver import EntityResolver

logger = logging.getLogger(__name__)

# Hub entities such as "data" touch hundreds of others. Cap how many
# neighbours each hop may add so one hub cannot swamp the ranking.
MAX_NEIGHBOURS_PER_HOP = 40
# Concepts a question may reach by meaning alone.
MAX_SIMILAR = 5


class KnowledgeGraphAdapter:
    def __init__(self, store, extractor=None, hops: int = 2, decay: float = DEFAULT_DECAY):
        """`store` is PostgresGraph in the app, MemoryGraph in tests and the offline demo.

        Without an `extractor` the graph can be read but not added to.
        """
        self.store = store
        self.extractor = extractor
        self.can_extract = extractor is not None
        # 'ai' or 'free' (ingestion/free_extractor.py). Kept with every page it reads.
        self.builder = getattr(extractor, 'builder', 'ai')
        self.resolver = EntityResolver()
        self.hops = hops
        self.decay = decay

    # ------------------------------------------------------------------ ingest

    def read_page(self, text: str, title: str = '', pages: tuple[str, ...] = ()) -> dict:
        """Ask the extractor about one page and tidy its answer, without saving anything.

        `pages` is the text of the whole book, which only the free builder uses.

        Returns {'entities': [{key, name, type, description}], 'edges': [{source, target, type, evidence}],
                 'listed': how many of the entities the model named itself}.
        """
        if self.extractor is None:
            raise RuntimeError('Graph extraction needs DEEPSEEK_API_KEY or GRAPH_LLM.')
        extra = (pages,) if self.builder == 'free' else ()
        graph = self.extractor.extract(text, title, *extra) or {}
        entities = self.resolver.resolve_entities(graph.get('entities') or [])
        listed = len(entities)
        known = {entity['key'] for entity in entities}
        edges: dict[tuple[str, str, str], dict] = {}
        for relationship in graph.get('relationships') or []:
            if not isinstance(relationship, dict):
                continue
            kind = str(relationship.get('type') or '').strip().upper().replace(' ', '_')
            if kind not in RELATIONSHIPS:
                continue
            names = [str(relationship.get(end) or '').strip() for end in ('source', 'target')]
            source, target = (self.resolver.key(name) for name in names)
            if len(source) < 2 or len(target) < 2 or source == target:
                continue
            # The model sometimes names an endpoint it did not list as an entity.
            for key, name in zip((source, target), names):
                if key not in known:
                    entities.append({'key': key, 'name': name, 'type': 'concept', 'description': ''})
                    known.add(key)
            edges[(source, target, kind)] = {
                'source': source,
                'target': target,
                'type': kind,
                'evidence': str(relationship.get('evidence') or '').strip(),
            }
        return {'entities': entities, 'edges': list(edges.values()), 'listed': listed}

    def extract_and_store(self, text: str, book_id: str, page_number: int, title: str = '') -> dict:
        """Read one page and save what it says."""
        page = self.read_page(text, title)
        self.store.save_page(str(book_id), int(page_number), page['entities'], page['edges'])
        return {'entities': page['entities'][: page['listed']], 'relationships': page['edges']}

    def delete_book(self, book_id: str) -> None:
        self.store.delete_book(str(book_id))

    # --------------------------------------------------------------- retrieval

    def retrieve_pages(
        self,
        query: str,
        book_ids: list[str] | None = None,
        limit: int = 10,
        vector: list[float] | None = None,
        model: str = '',
    ) -> dict:
        """Rank pages for a question.

        It starts from the concepts the question names. With the question's
        `vector` (made by `model`), also from concepts close to it in meaning.

        Returns {'pages': [{document_id, page_number, score, entities}],
                 'facts': [str], 'edges': [{source, relationship, target, evidence}],
                 'seeds': [entity key], 'by_meaning': [the seeds the question did not name]}.
        """
        empty = {'pages': [], 'facts': [], 'edges': [], 'seeds': [], 'by_meaning': []}
        grams = query_ngrams(query)
        matched_keys = [row['key'] for row in self.store.find_entities(grams)]
        similar: dict[str, float] = {}
        threshold = concept_match_threshold()
        if vector is not None:
            near = self.store.nearest_entities(vector, model, book_ids, MAX_SIMILAR, threshold)
            similar = {row['key']: row['similarity'] for row in near}
        if not matched_keys and not similar:
            return empty

        seed_mentions = self.store.mentions(sorted({*matched_keys, *similar}), book_ids)
        counts: dict[str, int] = {}
        for row in seed_mentions:
            counts[row['key']] = counts.get(row['key'], 0) + 1
        in_scope = [key for key in matched_keys if counts.get(key)]
        seeds = seed_weights({key: len(key.split()) for key in in_scope}, counts)
        named = set(seeds)
        seeds = add_meaning(seeds, similar, counts, threshold)
        if not seeds:
            return empty

        hops: list[dict[str, set[str]]] = []
        edges_seen: list[dict] = []
        frontier = sorted(seeds)
        visited = set(seeds)
        weights = dict(seeds)
        for _ in range(self.hops):
            rows = self.store.neighbours(frontier)
            edges_seen.extend(rows)
            neighbours: dict[str, set[str]] = {}
            for row in rows:
                neighbours.setdefault(row['source'], set()).add(row['target'])
                neighbours.setdefault(row['target'], set()).add(row['source'])
            hops.append(neighbours)
            frontier = strongest_neighbours(rows, weights, visited, book_ids, MAX_NEIGHBOURS_PER_HOP)
            weights = {
                key: self.decay * max(weights[near] for near in neighbours[key] if near in weights) for key in frontier
            }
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
        return {'pages': pages, 'facts': facts, 'edges': edge_rows, 'seeds': sorted(seeds), 'by_meaning': sorted(set(seeds) - named)}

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

    def search_related_concepts(
        self, concept: str, limit: int = 10, book_id: str | None = None, vector: list[float] | None = None, model: str = ''
    ):
        """Relationship rows for the concepts a query names or means (used by the LLM's graph tool)."""
        book_ids = [book_id] if book_id else None
        return self.retrieve_pages(concept, book_ids, 1, vector, model)['edges'][:limit]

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
        seen: set[tuple] = set()
        for row in rows:
            # Several pages may state the same relationship. Show it once, from the first.
            marker = (row['source'], row['relationship'], row['target'])
            if marker in seen:
                continue
            seen.add(marker)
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
