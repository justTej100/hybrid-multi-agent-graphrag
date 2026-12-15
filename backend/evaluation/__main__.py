"""Command line for the retrieval benchmark.

Run from backend:

    python -m evaluation demo                      # offline smoke test, no keys needed
    python -m evaluation generate --out ../eval/questions.json --single 20 --cross-chapter 10 --cross-book 10
    python -m evaluation review   ../eval/questions.json
    python -m evaluation run      ../eval/questions.json --modes vector,graph,hybrid
    python -m evaluation answers  ../eval/questions.json --modes vector,hybrid
    python -m evaluation embedders ../eval/questions.json --models bge,gemini
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

from evaluation.answers import ask_app, render, run_answers
from evaluation.dataset import TYPES, DatasetError, Question, load_questions, save_questions
from evaluation.report import render_markdown, score_run, write_outputs
from evaluation.runner import Run, compare_embedders, run_benchmark
from retrieval import MODES, GraphUnavailable

DEFAULT_OUT = Path(__file__).resolve().parents[2] / 'eval' / 'results'


def _csv_ints(text: str) -> list[int]:
    return sorted({int(part) for part in text.split(',') if part.strip()})


def _csv(text: str) -> list[str]:
    return [part.strip() for part in text.split(',') if part.strip()]


def _csv_modes(text: str) -> list[str]:
    modes = _csv(text)
    bad = [mode for mode in modes if mode not in MODES]
    if bad:
        raise argparse.ArgumentTypeError(f'unknown mode(s) {bad}; use {list(MODES)}')
    return modes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='python -m evaluation', description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)

    run = sub.add_parser('run', help='score retrieval modes on a question file')
    run.add_argument('--modes', type=_csv_modes, default=list(MODES))
    run.add_argument('--baseline', default='vector')
    run.add_argument('--concurrency', type=int, default=1)
    run.add_argument('--no-rerank', action='store_true', help='score the order before the reranker')

    embedders = sub.add_parser('embedders', help='compare embedding models on a question file')
    embedders.add_argument('--models', type=_csv, default=['bge', 'gemini'], help='the first one is the baseline')

    answers = sub.add_parser('answers', help='how often the app says the books do not cover a question')
    answers.add_argument('--modes', type=_csv_modes, default=list(MODES))
    answers.add_argument('--study', choices=['chat', 'quiz', 'flashcards'], default='chat', help='what to ask for')
    answers.add_argument('--provider', default=None, help='answer with this provider (default: the models set for the admin)')

    for command in (run, embedders, answers):
        command.add_argument('questions', type=Path)
        command.add_argument('--include-drafts', action='store_true', help='also run questions not yet reviewed')
        command.add_argument('--types', default='', help='comma list: ' + ','.join(TYPES))
        command.add_argument('--out', type=Path, default=None, help='output folder (default eval/results/<timestamp>)')

    for command in (run, embedders):
        command.add_argument('--ks', type=_csv_ints, default=[1, 3, 5, 10], help='cutoffs to report (default 1,3,5,10)')
        command.add_argument('--primary-k', type=int, default=5, help='cutoff used in the headline tables (default 5)')
        command.add_argument('--scope', choices=['library', 'document'], default='library')
        command.add_argument('--page-slack', type=int, default=0, help='count pages within N of a gold page (default 0)')

    gen = sub.add_parser('generate', help='draft questions from your books with an LLM')
    gen.add_argument('--out', type=Path, required=True, help='question file to create or extend')
    gen.add_argument('--single', type=int, default=0)
    gen.add_argument('--cross-chapter', type=int, default=0)
    gen.add_argument('--cross-book', type=int, default=0)
    gen.add_argument('--provider', default=None, help='gemini, deepseek or one you added (default: LLM_PROVIDER or gemini)')
    gen.add_argument('--seed', type=int, default=0)

    rev = sub.add_parser('review', help='approve, edit or delete drafted questions')
    rev.add_argument('questions', type=Path)

    sub.add_parser('demo', help='run the benchmark on a tiny built-in library (no keys needed)')
    return parser


def _print(message: str) -> None:
    print(message, flush=True)


async def _run(args: argparse.Namespace, questions: list[Question], out_dir: Path | None) -> int:
    run = await run_benchmark(
        questions,
        args.modes,
        depth=max(*args.ks, args.primary_k),
        scope=args.scope,
        concurrency=args.concurrency,
        rerank=not args.no_rerank,
    )
    return _report(args, run, args.baseline, out_dir)


async def _embedders(args: argparse.Namespace, questions: list[Question], out_dir: Path) -> int:
    depth = max(*args.ks, args.primary_k)
    folder = DEFAULT_OUT / 'embeddings'
    run = await compare_embedders(questions, args.models, folder, depth=depth, scope=args.scope, progress=_print)
    return _report(args, run, args.models[0], out_dir)


async def _answers(args: argparse.Namespace, questions: list[Question], out_dir: Path) -> int:
    async def ask(question: Question, mode: str) -> bool:
        return await ask_app(question, mode, args.provider, args.study)

    _print(f'Asking {len(questions)} questions in {len(args.modes)} mode(s). Each takes at least 2 model calls.')
    markdown = render(await run_answers(questions, args.modes, ask, _print), args.modes)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'answers.md').write_text(markdown + '\n', encoding='utf-8')
    _print(f'{markdown}\nWrote: {out_dir / "answers.md"}')
    return 0


def _with_pages(questions: list[Question]) -> list[Question]:
    """The questions a search can be scored on. The others have no right page to find."""
    kept = [question for question in questions if question.answerable]
    if len(kept) < len(questions):
        _print(f'{len(questions) - len(kept)} unanswerable question(s) left out. `answers` uses them.\n')
    return kept


def _report(args: argparse.Namespace, run: Run, baseline: str, out_dir: Path | None) -> int:
    if args.primary_k not in args.ks:
        args.ks = sorted({*args.ks, args.primary_k})
    rows = score_run(run, args.ks, args.page_slack)
    markdown = render_markdown(run, rows, args.ks, args.primary_k, baseline, args.page_slack, args.scope)
    _print(markdown)
    if out_dir is not None:
        config = {
            'modes': run.modes,
            'ks': args.ks,
            'primary_k': args.primary_k,
            'scope': args.scope,
            'page_slack': args.page_slack,
            'questions': len(run.questions),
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
    if args.command != 'answers':
        questions = _with_pages(questions)
    if not questions:
        _print('No questions to run.')
        return 1
    out_dir = args.out or DEFAULT_OUT / datetime.now().strftime('%Y%m%d-%H%M%S')
    start = {'run': _run, 'embedders': _embedders, 'answers': _answers}[args.command]
    return asyncio.run(start(args, questions, out_dir))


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
    os.environ['DATABASE_URL'] = ''  # the toy books stay in memory, whatever .env says

    from evaluation.demo import build_demo_library

    async def go() -> int:
        await build_demo_library()
        questions = _with_pages(load_questions(Path(__file__).with_name('sample_questions.json')))
        ns = argparse.Namespace(
            modes=list(MODES), ks=[1, 3, 5], primary_k=3, scope='library', page_slack=0, baseline='vector', concurrency=1,
            no_rerank=True,
        )
        _print('DEMO: toy library, keyword-overlap stand-in for embeddings. Numbers show the plumbing works, not how good retrieval is.\n')
        return await _run(ns, questions, None)

    return asyncio.run(go())


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {'run': cmd_run, 'embedders': cmd_run, 'answers': cmd_run, 'generate': cmd_generate, 'review': cmd_review, 'demo': cmd_demo}
    try:
        return handlers[args.command](args)
    except (DatasetError, GraphUnavailable, RuntimeError) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
