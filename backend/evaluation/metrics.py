from __future__ import annotations

import math

Page = tuple[str, int]


def _matches(page: Page, gold: set[Page], slack: int) -> bool:
    if page in gold:
        return True
    if slack <= 0:
        return False
    return any(page[0] == doc and abs(page[1] - number) <= slack for doc, number in gold)


def hit_at_k(ranked: list[Page], gold: set[Page], k: int, slack: int = 0) -> float:
    return 1.0 if any(_matches(page, gold, slack) for page in ranked[:k]) else 0.0


def recall_at_k(ranked: list[Page], gold: set[Page], k: int, slack: int = 0) -> float:
    if not gold:
        return 0.0
    top = ranked[:k]
    covered = sum(1 for target in gold if any(_matches(page, {target}, slack) for page in top))
    return covered / len(gold)


def reciprocal_rank(ranked: list[Page], gold: set[Page], k: int | None = None, slack: int = 0) -> float:
    limit = len(ranked) if k is None else k
    for rank, page in enumerate(ranked[:limit], start=1):
        if _matches(page, gold, slack):
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: list[Page], gold: set[Page], k: int, slack: int = 0) -> float:
    gains = [1.0 if _matches(page, gold, slack) else 0.0 for page in ranked[:k]]
    dcg = sum(gain / math.log2(position + 2) for position, gain in enumerate(gains))
    ideal_hits = min(len(gold), k)
    ideal = sum(1.0 / math.log2(position + 2) for position in range(ideal_hits))
    return min(1.0, dcg / ideal) if ideal else 0.0


def score_ranking(ranked: list[Page], gold: set[Page], ks: list[int], slack: int = 0) -> dict[str, float]:
    scores: dict[str, float] = {'mrr': reciprocal_rank(ranked, gold, max(ks), slack)}
    for k in ks:
        scores[f'hit@{k}'] = hit_at_k(ranked, gold, k, slack)
        scores[f'recall@{k}'] = recall_at_k(ranked, gold, k, slack)
        scores[f'ndcg@{k}'] = ndcg_at_k(ranked, gold, k, slack)
    return scores
