from __future__ import annotations

"""Gets a worker going after something was queued: on GitHub Actions, or inside this process."""

import asyncio
import logging
import os

from config import ingest_runner
from data.connection import using_postgres
from data.pages import has_work
from ingestion.dispatch import dispatch_workflow
from ingestion.errors import describe

logger = logging.getLogger(__name__)

_task: asyncio.Task | None = None
_again = False


def _inline() -> bool:
    """Tests set OPENBOOK_INGEST_INLINE=1 to finish ingestion before the response."""
    return os.environ.get('OPENBOOK_INGEST_INLINE', '').strip().lower() in {'1', 'true', 'yes'}


async def _work() -> None:
    from ingestion.worker import Worker  # slow to load, and the GitHub setup never needs it here

    global _again
    while True:
        _again = False
        try:
            await Worker(seconds=24 * 60 * 60).run()
        except Exception as exc:
            logger.error('Ingestion stopped (%s)', describe(exc))
        if not _again:
            return


async def start_ingestion() -> str:
    """'running' when a worker is on it now, 'waiting' when the next scheduled run will pick it up."""
    global _task, _again
    if ingest_runner() == 'github':
        return 'running' if await asyncio.to_thread(dispatch_workflow) else 'waiting'
    if _inline():
        await _work()
        return 'running'
    if _task is not None and not _task.done():
        _again = True  # it may already have looked past the new pages
    else:
        _task = asyncio.create_task(_work())
    return 'running'


async def resume_unfinished() -> None:
    """At API start, carry on with whatever the last process left behind."""
    if ingest_runner() == 'local' and not _inline() and using_postgres() and await has_work():
        await start_ingestion()


async def stop_local_worker() -> None:
    """Stop at shutdown. The worker gives its pages back on the way out."""
    global _task
    if _task is not None and not _task.done():
        _task.cancel()
        await asyncio.gather(_task, return_exceptions=True)
    _task = None
