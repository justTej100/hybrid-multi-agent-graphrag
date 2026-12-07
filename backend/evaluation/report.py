"""Turn a Run into scores, a comparison table, and a readable report."""

from __future__ import annotations

import csv
import io
import json
import random
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from evaluation.metrics import score_ranking
from evaluation.runner import Run


def score_run(run: Run, ks: list[int], slack: int = 0) -> list[dict]:
    """One row per (question, mode) with every metric."""
    by_id = {question.id: question for question in run.questions}
    rows = []
    for result in run.results:
        question = by_id[result.question_id]
        scores = score_ranking(result.ranked, run.gold[question.id], ks, slack)
        rows.append(
            {
                'id': question.id,
                'type': question.type,
                'hops': question.hop_group,
                'mode': result.mode,
                'latency_ms': result.latency_ms,
                'error': result.error,
                'graph': result.meta.get('graph'),
                'rerank': result.meta.get('rerank'),
                **scores,
            }
        )
    return rows


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def summarize(rows: list[dict], modes: list[str], metrics: list[str]) -> dict[str, dict[str, dict]]:
    """{'all', type or hop group: {mode: {metric: mean, 'n': count, 'p50_ms': latency}}}"""
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups['all'].append(row)
        groups[row['type']].append(row)
        groups[row['hops']].append(row)
    summary: dict[str, dict[str, dict]] = {}
    for group, group_rows in groups.items():
        summary[group] = {}
        for mode in modes:
            mode_rows = [row for row in group_rows if row['mode'] == mode]
            entry = {metric: _mean([row[metric] for row in mode_rows]) for metric in metrics}
            entry['n'] = len(mode_rows)
            latencies = [row['latency_ms'] for row in mode_rows]
            entry['p50_ms'] = statistics.median(latencies) if latencies else 0.0
            summary[group][mode] = entry
    return summary


def paired_bootstrap(differences: list[float], iterations: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Mean difference and a 95% bootstrap interval, resampling questions."""
    if not differences:
        return 0.0, 0.0, 0.0
    rng = random.Random(seed)
    n = len(differences)
    means = sorted(sum(rng.choices(differences, k=n)) / n for _ in range(iterations))
    return _mean(differences), means[int(0.025 * iterations)], means[int(0.975 * iterations) - 1]


def compare(rows: list[dict], baseline: str, mode: str, metric: str, group: str | None = None) -> dict:
    """Paired comparison of `mode` against `baseline` on one metric, for one type or hop group or for all."""
    rows = [row for row in rows if group in (None, row['type'], row.get('hops'))]
    base = {r['id']: r[metric] for r in rows if r['mode'] == baseline}
    other = {r['id']: r[metric] for r in rows if r['mode'] == mode}
    shared = sorted(set(base) & set(other))
    diffs = [other[qid] - base[qid] for qid in shared]
    mean, low, high = paired_bootstrap(diffs)
    return {
        'n': len(shared),
        'mean_diff': mean,
        'ci_low': low,
        'ci_high': high,
        'wins': sum(1 for d in diffs if d > 0),
        'losses': sum(1 for d in diffs if d < 0),
        'ties': sum(1 for d in diffs if d == 0),
    }


def _fmt(value: float) -> str:
    return f'{value:.3f}'


def render_markdown(
    run: Run,
    rows: list[dict],
    ks: list[int],
    primary_k: int,
    baseline: str,
    slack: int,
    scope_label: str,
) -> str:
    metrics = [f'hit@{primary_k}', f'recall@{primary_k}', 'mrr', f'ndcg@{max(ks)}']
    summary = summarize(rows, run.modes, metrics)
    type_counts: dict[str, int] = defaultdict(int)
    for question in run.questions:
        type_counts[question.type] += 1

    out: list[str] = ['# Retrieval benchmark', '']
    out.append(
        f'{len(run.questions)} questions ({", ".join(f"{n} {t}" for t, n in sorted(type_counts.items()))}), '
        f'modes: {", ".join(run.modes)}, scope: {scope_label}, retrieval depth: {run.depth} pages, '
        f'page slack: {slack}. Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.'
    )
    out.append('')
    out.append(
        'hit@k = a gold page is in the top k. recall@k = share of gold pages found in the top k. '
        'MRR = 1 / rank of the first gold page. nDCG rewards gold pages ranked higher. '
        'Higher is better for all four.'
    )
    out.append('')

    hop_groups = [group for group in ('single-hop', 'multi-hop') if group in summary]
    order = ['all', *hop_groups] + sorted(t for t in summary if t not in ('all', *hop_groups))
    for group in order:
        n = summary[group][run.modes[0]]['n']
        out.append(f'## {"All questions" if group == "all" else group} (n={n})')
        out.append('')
        out.append('| mode | ' + ' | '.join(metrics) + ' | p50 latency |')
        out.append('|---|' + '---|' * (len(metrics) + 1))
        for mode in run.modes:
            entry = summary[group][mode]
            out.append(f'| {mode} | ' + ' | '.join(_fmt(entry[m]) for m in metrics) + f' | {entry["p50_ms"]:.0f} ms |')
        out.append('')

    others = [mode for mode in run.modes if mode != baseline]
    if baseline in run.modes and others:
        out.append(f'## Against the {baseline} baseline (paired, on hit@{primary_k})')
        out.append('')
        out.append('| mode | group | n | mean diff | 95% interval | wins / losses / ties |')
        out.append('|---|---|---|---|---|---|')
        for mode in others:
            for group in order:
                result = compare(rows, baseline, mode, f'hit@{primary_k}', None if group == 'all' else group)
                if not result['n']:
                    continue
                out.append(
                    f'| {mode} | {group} | {result["n"]} | {result["mean_diff"]:+.3f} | '
                    f'[{result["ci_low"]:+.3f}, {result["ci_high"]:+.3f}] | '
                    f'{result["wins"]} / {result["losses"]} / {result["ties"]} |'
                )
        out.append('')
        out.append(
            'An interval that includes 0 means the difference could be chance. '
            'With fewer than about 30 questions per group, treat every difference as a hint, not a result.'
        )
        out.append('')

    errors = [row for row in rows if row['error']]
    if errors:
        out.append('## Errors')
        out.append('')
        out.append(f'{len(errors)} retrieval call(s) failed and were scored as misses:')
        for row in errors[:10]:
            out.append(f'- {row["id"]} ({row["mode"]}): {row["error"]}')
        out.append('')

    states = Counter(row['rerank'] for row in rows if row['rerank'])
    if states['ok'] or states['skipped']:
        out.append('## Reranking')
        out.append('')
        out.append(
            f'Reranked: {states["ok"]} calls. Skipped because it failed or the daily allowance was short: '
            f'{states["skipped"]}. If any were skipped, run again before comparing modes.'
        )
        out.append('')

    if 'graph' in run.modes or 'hybrid' in run.modes:
        graph_rows = [r for r in rows if r['mode'] in ('graph', 'hybrid') and r['graph'] == 'no_entity_match']
        if graph_rows:
            share = len(graph_rows) / max(1, sum(1 for r in rows if r['mode'] in ('graph', 'hybrid')))
            out.append('## Graph coverage')
            out.append('')
            out.append(
                f'In {share:.0%} of graph/hybrid calls the question named no entity the graph knows, so the graph '
                'added nothing. If this is high, the graph (extraction or name matching) is the bottleneck, '
                'not the retrieval idea.'
            )
            out.append('')

    misses = defaultdict(list)
    for row in rows:
        if row[f'hit@{primary_k}'] == 0:
            misses[row['id']].append(row['mode'])
    stuck = [qid for qid, missed in misses.items() if len(missed) == len(run.modes)]
    if stuck:
        out.append(f'## Missed by every mode ({len(stuck)})')
        out.append('')
        out.append('Check these first: the gold pages may be wrong, or the question may need a different chunking.')
        for qid in sorted(stuck):
            out.append(f'- {qid}')
        out.append('')
    return '\n'.join(out)


def write_outputs(
    out_dir: Path,
    run: Run,
    rows: list[dict],
    markdown: str,
    config: dict,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    by_id = {question.id: question for question in run.questions}

    raw = {
        'config': config,
        'books': run.titles,
        'results': [
            {
                'id': result.question_id,
                'question': by_id[result.question_id].question,
                'type': by_id[result.question_id].type,
                'hops': by_id[result.question_id].hops,
                'mode': result.mode,
                'gold': sorted([list(page) for page in run.gold[result.question_id]]),
                'ranked': [list(page) for page in result.ranked],
                'latency_ms': round(result.latency_ms, 1),
                'meta': result.meta,
                'error': result.error,
            }
            for result in run.results
        ],
    }
    json_path = out_dir / 'results.json'
    json_path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    buffer = io.StringIO()
    fieldnames = list(rows[0].keys()) if rows else ['id']
    writer = csv.DictWriter(buffer, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    csv_path = out_dir / 'per_question.csv'
    csv_path.write_text(buffer.getvalue(), encoding='utf-8')

    md_path = out_dir / 'report.md'
    md_path.write_text(markdown + '\n', encoding='utf-8')
    return [md_path, csv_path, json_path]
