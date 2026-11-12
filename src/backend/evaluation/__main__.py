"""Command line for the retrieval benchmark.

Run from src/backend:

    python -m evaluation demo                      # offline smoke test, no keys needed
    python -m evaluation generate --out ../../eval/questions.json --single 20 --cross-chapter 10 --cross-book 10
    python -m evaluation review   ../../eval/questions.json
    python -m evaluation run      ../../eval/questions.json --modes vector,graph,hybrid
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

from evaluation.dataset import DatasetError, Question, load_questions, save_questions
from evaluation.report import render_markdown, score_run, write_outputs
from evaluation.runner import run_benchmark
from retrieval import MODES, GraphUnavailable

DEFAULT_OUT = Path(__file__).resolve().parents[3] / 'eval' / 'results'


def _csv_ints(text: str) -> list[int]:
    return sorted({int(part) for part in text.split(',') if part.strip()})


def _csv_modes(text: str) -> list[str]:
    modes = [part.strip() for part in text.split(',') if part.strip()]
    bad = [mode for mode in modes if mode not in MODES]
    if bad:
        raise argparse.ArgumentTypeError(f'unknown mode(s) {bad}; use {list(MODES)}')
    return modes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='python -m evaluation', description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)

    run = sub.add_parser('run', help='score retrieval modes on a question file')
    run.add_argument('questions', type=Path)
    run.add_argument('--modes', type=_csv_modes, default=list(MODES))
    run.add_argument('--ks', type=_csv_ints, default=[1, 3, 5, 10], help='cutoffs to report (default 1,3,5,10)')
    run.add_argument('--primary-k', type=int, default=5, help='cutoff used in the headline tables (default 5)')
    run.add_argument('--scope', choices=['library', 'document'], default='library')
    run.add_argument('--page-slack', type=int, default=0, help='count pages within N of a gold page (default 0)')
    run.add_argument('--baseline', default='vector')
    run.add_argument('--include-drafts', action='store_true', help='also run questions not yet reviewed')
    run.add_argument('--types', default='', help='comma list: single-fact,cross-chapter,cross-book')
    run.add_argument('--concurrency', type=int, default=1)
    run.add_argument('--out', type=Path, default=None, help='output folder (default eval/results/<timestamp>)')

    gen = sub.add_parser('generate', help='draft questions from your books with an LLM')
    gen.add_argument('--out', type=Path, required=True, help='question file to create or extend')
    gen.add_argument('--single', type=int, default=0)
    gen.add_argument('--cross-chapter', type=int, default=0)
    gen.add_argument('--cross-book', type=int, default=0)
    gen.add_argument('--provider', default=None, help='gemini or deepseek (default: LLM_PROVIDER or gemini)')
    gen.add_argument('--seed', type=int, default=0)

    rev = sub.add_parser('review', help='approve, edit or delete drafted questions')
    rev.add_argument('questions', type=Path)

    sub.add_parser('demo', help='run the benchmark on a tiny built-in library (no keys needed)')
    return parser


def _print(message: str) -> None:
    print(message, flush=True)


async def _run(args: argparse.Namespace, questions: list[Question], out_dir: Path | None) -> int:
    if args.primary_k not in args.ks:
        args.ks = sorted({*args.ks, args.primary_k})
    run = await run_benchmark(
        questions,
        args.modes,
        depth=max(args.ks),
        scope=args.scope,
        concurrency=args.concurrency,
    )
    rows = score_run(run, args.ks, args.page_slack)
    markdown = render_markdown(run, rows, args.ks, args.primary_k, args.baseline, args.page_slack, args.scope)
    _print(markdown)
    if out_dir is not None:
        config = {
            'modes': args.modes,
            'ks': args.ks,
            'primary_k': args.primary_k,
            'scope': args.scope,
            'page_slack': args.page_slack,
            'questions': len(questions),
        }
        paths = write_outputs(out_dir, run, rows, markdown, config)
        _print('\nWrote: ' + ', '.join(str(path) for path in paths))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    questions = load_questions(args.questions)
    if args.types:
        wanted = {t.strip() for t in args.types.split(',') if t.strip()}
        questions = [q for q in questions if q.type in wanted]
    if not args.include_drafts:
        skipped = [q for q in questions if not q.reviewed]
        questions = [q for q in questions if q.reviewed]
        if skipped:
            _print(f'Skipping {len(skipped)} unreviewed draft(s). Run `review`, or pass --include-drafts.\n')
    if not questions:
        _print('No questions to run.')
        return 1
    out_dir = args.out or DEFAULT_OUT / datetime.now().strftime('%Y%m%d-%H%M%S')
    return asyncio.run(_run(args, questions, out_dir))


def cmd_generate(args: argparse.Namespace) -> int:
    from agents.LangGraphPipeline import get_llm
    from evaluation.generate import generate_questions

    per_type = {
        'single-fact': args.single,
        'cross-chapter': args.cross_chapter,
        'cross-book': args.cross_book,
    }
    if not any(per_type.values()):
        _print('Nothing to do. Pass --single, --cross-chapter or --cross-book.')
        return 1
    existing = load_questions(args.out) if args.out.exists() else []
    drafts = asyncio.run(
        generate_questions(get_llm(args.provider), per_type=per_type, existing=existing, seed=args.seed, progress=_print)
    )
    save_questions(args.out, existing + drafts)
    _print(f'\nSaved {len(drafts)} draft(s) to {args.out}. Next: python -m evaluation review {args.out}')
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    from evaluation.generate import review_questions

    questions = load_questions(args.questions)
    kept, approved = review_questions(questions)
    save_questions(args.questions, kept)
    _print(f'\nApproved {approved}. {len(kept)} question(s) saved.')
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from evaluation.demo import build_demo_library

    async def go() -> int:
        await build_demo_library()
        questions = load_questions(Path(__file__).with_name('sample_questions.json'))
        ns = argparse.Namespace(
            modes=list(MODES), ks=[1, 3, 5], primary_k=3, scope='library', page_slack=0, baseline='vector', concurrency=1
        )
        _print('DEMO: toy library, keyword-overlap stand-in for embeddings. Numbers show the plumbing works, not how good retrieval is.\n')
        return await _run(ns, questions, None)

    return asyncio.run(go())


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {'run': cmd_run, 'generate': cmd_generate, 'review': cmd_review, 'demo': cmd_demo}
    try:
        return handlers[args.command](args)
    except (DatasetError, GraphUnavailable, RuntimeError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
