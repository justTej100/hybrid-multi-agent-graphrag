"""Ingestion from the command line. Run from backend/, or with backend/ on PYTHONPATH.

    python -m ingestion reembed      embed every chunk again after a model change
        --minutes 300                stop starting new work after this long
        --drop-old                   then delete the old 3072-dimension vectors

It can be stopped at any time. The next run carries on.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from ingestion.logs import public_logging

logger = logging.getLogger('ingestion')


async def _reembed(minutes: float, drop_old: bool) -> int:
    from data.chunks import drop_old_vectors
    from ingestion.embeddings import get_embedder
    from ingestion.pacing import EmbeddingBudget
    from ingestion.reembed import reembed

    embedder = get_embedder()
    finished = await reembed(embedder, EmbeddingBudget(), minutes * 60)
    if drop_old:
        dropped = finished and await drop_old_vectors(embedder.model)
        logger.info('Old vectors deleted' if dropped else 'Old vectors kept: some chunks still need new ones')
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='python -m ingestion', description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    again = commands.add_parser('reembed', help='embed every chunk again after a model change')
    again.add_argument('--minutes', type=float, default=300)
    again.add_argument('--drop-old', action='store_true', help='then delete the old 3072-dimension vectors')
    return parser


async def _main(args: argparse.Namespace) -> int:
    from config import gemini_api_key
    from data.connection import init_schema, shutdown, using_postgres

    if not using_postgres():
        logger.info('DATABASE_URL is not set, so there is nothing to do')
        return 0
    await init_schema()
    try:
        if not gemini_api_key():
            logger.info('GEMINI_API_KEY is not set')
            return 1
        return await _reembed(args.minutes, args.drop_old)
    finally:
        await shutdown()


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    public_logging()
    return asyncio.run(_main(args))


if __name__ == '__main__':
    sys.exit(main())
