"""Retrieval metrics over ranked (document_id, page) lists. No LLM involved.

`ranked` is the retrieval output, best first. `gold` is the set of pages that
answer the question. With `slack` > 0, a retrieved page also counts when it is
within that many pages of a gold page in the same book (answers often spill
onto the next page).
"""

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
    """1.0 if any gold page appears in the top k, else 0.0."""
    return 1.0 if any(_matches(page, gold, slack) for page in ranked[:k]) else 0.0


def recall_at_k(ranked: list[Page], gold: set[Page], k: int, slack: int = 0) -> float:
    """Fraction of gold pages covered by the top k."""
    if not gold:
        return 0.0
    top = ranked[:k]
    covered = sum(1 for target in gold if any(_matches(page, {target}, slack) for page in top))
    return covered / len(gold)


def reciprocal_rank(ranked: list[Page], gold: set[Page], k: int | None = None, slack: int = 0) -> float:
    """1 / rank of the first gold page (0.0 if none within the cutoff)."""
    limit = len(ranked) if k is None else k
    for rank, page in enumerate(ranked[:limit], start=1):
        if _matches(page, gold, slack):
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: list[Page], gold: set[Page], k: int, slack: int = 0) -> float:
    """Binary-relevance nDCG: rewards putting gold pages near the top."""
    gains = [1.0 if _matches(page, gold, slack) else 0.0 for page in ranked[:k]]
    dcg = sum(gain / math.log2(position + 2) for position, gain in enumerate(gains))
    ideal_hits = min(len(gold), k)
    ideal = sum(1.0 / math.log2(position + 2) for position in range(ideal_hits))
    return min(1.0, dcg / ideal) if ideal else 0.0


def score_ranking(ranked: list[Page], gold: set[Page], ks: list[int], slack: int = 0) -> dict[str, float]:
    """Every metric for one question and one retrieval mode."""
    scores: dict[str, float] = {'mrr': reciprocal_rank(ranked, gold, max(ks), slack)}
    for k in ks:
        scores[f'hit@{k}'] = hit_at_k(ranked, gold, k, slack)
        scores[f'recall@{k}'] = recall_at_k(ranked, gold, k, slack)
        scores[f'ndcg@{k}'] = ndcg_at_k(ranked, gold, k, slack)
    return scores
