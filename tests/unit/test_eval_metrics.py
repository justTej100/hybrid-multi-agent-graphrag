from __future__ import annotations

import pytest

from evaluation.metrics import hit_at_k, ndcg_at_k, recall_at_k, reciprocal_rank, score_ranking
from evaluation.report import paired_bootstrap

GOLD = {('a', 5), ('a', 9)}


def test_hit_at_k() -> None:
    ranked = [('a', 1), ('a', 2), ('a', 5)]
    assert hit_at_k(ranked, GOLD, 2) == 0.0
    assert hit_at_k(ranked, GOLD, 3) == 1.0


def test_recall_counts_gold_pages_found() -> None:
    ranked = [('a', 5), ('a', 1), ('a', 9)]
    assert recall_at_k(ranked, GOLD, 1) == 0.5
    assert recall_at_k(ranked, GOLD, 3) == 1.0


def test_reciprocal_rank_uses_first_gold_page() -> None:
    assert reciprocal_rank([('a', 1), ('a', 9), ('a', 5)], GOLD) == pytest.approx(0.5)
    assert reciprocal_rank([('a', 1)], GOLD) == 0.0
    assert reciprocal_rank([('a', 1), ('a', 5)], GOLD, k=1) == 0.0


def test_ndcg_is_one_for_a_perfect_ranking_and_lower_when_late() -> None:
    assert ndcg_at_k([('a', 5), ('a', 9)], GOLD, 2) == pytest.approx(1.0)
    assert ndcg_at_k([('a', 1), ('a', 2), ('a', 5)], GOLD, 3) < 0.5


def test_pages_in_other_books_do_not_match() -> None:
    assert hit_at_k([('b', 5)], GOLD, 5) == 0.0


def test_page_slack_accepts_neighbouring_pages_in_the_same_book() -> None:
    assert hit_at_k([('a', 6)], GOLD, 1, slack=0) == 0.0
    assert hit_at_k([('a', 6)], GOLD, 1, slack=1) == 1.0
    assert hit_at_k([('b', 6)], GOLD, 1, slack=1) == 0.0


def test_empty_ranking_scores_zero_everywhere() -> None:
    scores = score_ranking([], GOLD, [1, 5])
    assert set(scores) == {'mrr', 'hit@1', 'recall@1', 'ndcg@1', 'hit@5', 'recall@5', 'ndcg@5'}
    assert all(value == 0.0 for value in scores.values())


def test_paired_bootstrap_is_deterministic_and_brackets_the_mean() -> None:
    diffs = [1.0, 1.0, 0.0, 0.0, 1.0, 0.0, 1.0, 1.0]
    first = paired_bootstrap(diffs)
    assert first == paired_bootstrap(diffs)
    mean, low, high = first
    assert low <= mean <= high
    assert paired_bootstrap([]) == (0.0, 0.0, 0.0)
