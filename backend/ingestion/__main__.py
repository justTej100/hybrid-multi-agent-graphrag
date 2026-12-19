from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from ingestion.logs import public_logging

logger = logging.getLogger('ingestion')

DEFAULT_MINUTES = 300


async def _run(minutes: float) -> int:
    import llm_providers
    from ingestion.worker import Worker

    try:
        llm_providers.check()
    except llm_providers.ConfigError as reason:
        logger.error('%s', reason)
        return 1
    await Worker(minutes * 60).run()
    return 0


async def _pending() -> int:
    from data.figures import has_unread
    from data.graph import concepts_missing
    from data.pages import has_work, settle
    from ingestion.embeddings import EMBED_MODEL

    await settle()
    print('yes' if await has_work() or await has_unread() or await concepts_missing(EMBED_MODEL) else 'no')
    return 0


async def _reembed(minutes: float, drop_old: bool) -> int:
    from data.chunks import drop_old_vectors
    from ingestion.embeddings import get_embedder
    from ingestion.errors import ServiceBlocked
    from ingestion.pacing import EmbeddingBudget
    from ingestion.reembed import reembed

    try:
        embedder = get_embedder()
    except ServiceBlocked as reason:
        logger.error('%s', reason)
        return 1
    finished = await reembed(embedder, EmbeddingBudget.for_books(), minutes * 60)
    if drop_old:
        dropped = finished and await drop_old_vectors(embedder.model)
        logger.info('Old vectors deleted' if dropped else 'Old vectors kept: some chunks still need new ones')
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='python -m ingestion', description='Ingestion from the command line. Run from backend/.')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('pending', help='print yes or no: is anything queued?')
    for name, summary in (
        ('run', 'process every queued page'),
        ('reembed', 'embed every chunk and concept again after a model change'),
    ):
        command = commands.add_parser(name, help=summary)
        command.add_argument('--minutes', type=float, default=DEFAULT_MINUTES)
    command.add_argument('--drop-old', action='store_true', help='then delete the old 3072-dimension vectors')
    return parser


async def _main(args: argparse.Namespace) -> int:
    from data.connection import init_schema, shutdown, using_postgres

    if not using_postgres():
        logger.error('DATABASE_URL is not set')
        return 1
    await init_schema()
    try:
        if args.command == 'pending':
            return await _pending()
        if args.command == 'run':
            return await _run(args.minutes)
        return await _reembed(args.minutes, args.drop_old)
    finally:
        await shutdown()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    public_logging(sys.stderr if args.command == 'pending' else sys.stdout)
    return asyncio.run(_main(args))


if __name__ == '__main__':
    sys.exit(main())
