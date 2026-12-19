from __future__ import annotations

import math
import re
from collections import defaultdict

STOPWORDS = frozenset(
    '''a an and are as at be by can do does for from has have how i if in is it its of on or
    that the their then there these this to was what when where which who why will with
    about between compare difference explain use used using vs versus you your we our
    tell me show define meaning means mean'''.split()
)

MAX_NGRAM = 4
MIN_KEY_LENGTH = 3
DEFAULT_DECAY = 0.5


def entity_key(name: str) -> str:
    text = re.sub(r'[^a-z0-9\s\-]', ' ', (name or '').lower())
    words = text.split()
    if not words:
        return ''
    last = words[-1]
    if len(last) > 3 and last.endswith('s') and not last.endswith(('ss', 'us', 'is', 'as')):
        words[-1] = last[:-1]
    return ' '.join(words)


def query_ngrams(query: str) -> list[str]:
    tokens = re.findall(r'[a-z0-9][a-z0-9\-]*', (query or '').lower())
    seen: set[str] = set()
    grams: list[str] = []
    for size in range(min(MAX_NGRAM, len(tokens)), 0, -1):
        for start in range(len(tokens) - size + 1):
            window = tokens[start : start + size]
            if size == 1 and window[0] in STOPWORDS:
                continue
            if window[0] in STOPWORDS or window[-1] in STOPWORDS:
                continue
            key = entity_key(' '.join(window))
            if len(key) < MIN_KEY_LENGTH or key in seen:
                continue
            seen.add(key)
            grams.append(key)
    return grams


def seed_weights(matched: dict[str, int], mention_counts: dict[str, int]) -> dict[str, float]:
    weights: dict[str, float] = {}
    for key, words in matched.items():
        mentions = max(1, mention_counts.get(key, 1))
        rarity = 1.0 / (1.0 + math.log(mentions))
        weights[key] = rarity * (1.0 + 0.25 * (words - 1))
    return weights


def add_meaning(
    seeds: dict[str, float], similar: dict[str, float], mention_counts: dict[str, int], threshold: float
) -> dict[str, float]:
    most = 0.5 if seeds else 1.0
    combined = dict(seeds)
    plain = seed_weights(dict.fromkeys(similar, 1), mention_counts)
    for key, similarity in similar.items():
        if key not in seeds:
            closeness = 0.5 + 0.5 * (similarity - threshold) / max(1.0 - threshold, 1e-6)
            combined[key] = most * closeness * plain[key]
    return combined


def spread(
    seeds: dict[str, float],
    neighbours_by_hop: list[dict[str, set[str]]],
    decay: float = DEFAULT_DECAY,
) -> dict[str, float]:
    scores: dict[str, float] = defaultdict(float)
    for key, weight in seeds.items():
        scores[key] += weight
    frontier = dict(seeds)
    for hop, neighbours in enumerate(neighbours_by_hop, start=1):
        next_frontier: dict[str, float] = defaultdict(float)
        for key, weight in frontier.items():
            for other in neighbours.get(key, ()):
                share = weight * decay
                next_frontier[other] = max(next_frontier[other], share)
        for key, share in next_frontier.items():
            scores[key] += share
        frontier = next_frontier
    return dict(scores)


def strongest_neighbours(
    rows: list[dict], weights: dict[str, float], seen: set[str], book_ids: list[str] | None, limit: int
) -> list[str]:
    allowed = {str(book) for book in book_ids} if book_ids is not None else None
    support: dict[str, float] = {}
    for row in rows:
        in_scope = allowed is None or row.get('book_id') is None or str(row['book_id']) in allowed
        for here, other in ((row['source'], row['target']), (row['target'], row['source'])):
            if here in weights and other not in seen:
                support[other] = support.get(other, 0.0) + (weights[here] if in_scope else 0.0)
    return sorted(support, key=lambda key: (-support[key], key))[:limit]


def rank_pages(
    entity_scores: dict[str, float],
    mentions: list[tuple[str, str, int]],
) -> list[dict]:
    page_scores: dict[tuple[str, int], float] = defaultdict(float)
    page_entities: dict[tuple[str, int], list[str]] = defaultdict(list)
    for key, book_id, page in mentions:
        score = entity_scores.get(key)
        if not score:
            continue
        page_scores[(book_id, page)] += score
        if key not in page_entities[(book_id, page)]:
            page_entities[(book_id, page)].append(key)
    ranked = sorted(page_scores.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    return [
        {
            'document_id': book_id,
            'page_number': page,
            'score': round(score, 6),
            'entities': page_entities[(book_id, page)],
        }
        for (book_id, page), score in ranked
    ]
