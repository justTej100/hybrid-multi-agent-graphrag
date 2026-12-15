from __future__ import annotations

"""Works through the page queue: embed every page, read each one for the concept graph, then embed the concepts.

Embedding goes first so a book can be searched early. It is held back by
a daily allowance, not by this machine, so the graph is built alongside it, several
pages at a time (INGEST_CONCURRENCY), for whichever pages are already embedded.

Everything is saved page by page (data/pages.py), so the worker may stop
anywhere: out of time, at a rate limit, or killed. The next run carries on, and
only the pages that were in progress at a kill are done again.
"""

import asyncio
import logging
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass

from config import ingest_concurrency, ingest_runner
from data.connection import using_postgres
from data.documents import get_document
from data.exercises import due_matches, list_manuals, match_failed, save_match
from data.figures import keep_if_same
from data.pages import (
    Claim,
    EmbeddedPage,
    book_failed,
    books_to_open,
    claim_pages,
    fail_page,
    mark_graph_not_built,
    page_choice,
    release_pages,
    save_embedded,
    save_graph,
    seconds_until_due,
    set_note,
    set_pages,
    settle,
    skipped_pages,
)
from data.uploads import forget_upload, stale_uploads
from extraction.reader import PageReader
from ingestion.chunking import chunk_pages
from ingestion.embeddings import MAX_BATCH, SERVICE, get_embedder
from ingestion.errors import ServiceBlocked, as_blocked, describe, is_outage
from ingestion.exercises import SKIP, SOLUTIONS, STUDY, Exercise, Page, Result, make_pages, match
from ingestion.furniture import strip_page_furniture
from ingestion.pacing import EmbeddingBudget
from ingestion.pdf import UnreadablePdf, extract_pages, looks_like_scan
from ingestion.reembed import embed_concepts
from knowledge_graph.service import get_kg_adapter
from storage import delete_pdf, download_pdf

logger = logging.getLogger(__name__)

# Longer than any one page should take, so a live worker never loses its lease.
LEASE_SECONDS = 15 * 60
EMBED_PAGES = 32
RETRY_SECONDS = 30
# Failures in a row, with no success between them, that mean the service is down rather than the page bad.
OUTAGE = 3
BOOKS_IN_MEMORY = 3
# How long one batch of pages may be read slowly. With one more page on top it stays inside the lease.
READ_SECONDS = 4 * 60


@dataclass
class Book:
    title: str
    pages: dict[int, str]
    texts: tuple[str, ...]  # the same, for the free graph builder, without the pages the admin left out
    raw: list[dict]  # as they are in the PDF, for matching exercises
    plain: dict[int, str]  # `pages` before the slow reader put equations and tables in
    studied_before: bool = False


class _Unopened(Exception):
    def __init__(self, message: str, final: bool):
        super().__init__(message)
        self.final = final


def _row(item: Exercise) -> dict:
    """An exercise as data/exercises.py stores it."""
    row = asdict(item)
    row['page_number'] = row.pop('page')
    if row['solution']:
        row['solution']['page_number'] = row['solution'].pop('page')
        row['solution']['document_id'] = row['solution'].pop('document')
    return row


class _Service:
    """Decides what a failure means for one service: this page's fault, or a reason to stop using it this run."""

    def __init__(self, name: str, stage: str, held: dict[Claim, str], retry_seconds: float):
        self.name = name
        self.stage = stage
        self.blocked: ServiceBlocked | None = None
        self._held = held
        self._retry_seconds = retry_seconds
        # Pages that failed while the service may have been down. Not counted against them until we know.
        self._suspects: list[tuple[Claim, str]] = []

    async def _fail(self, claim: Claim, message: str) -> None:
        self._held.pop(claim, None)
        await fail_page(claim, self.stage, message, self._retry_seconds)
        logger.info('Page %d: %s failed (%s)', claim.page_number, self.stage, message)

    async def judge_suspects(self) -> bool:
        """The service works, so these pages really failed. False when there were none."""
        suspects, self._suspects = self._suspects, []
        for claim, message in suspects:
            await self._fail(claim, message)
        return bool(suspects)

    async def block(self, reason: ServiceBlocked) -> None:
        """Stop using the service for this run. No page loses a try over it."""
        if self.blocked:
            return
        self.blocked = reason
        await self.give_back([claim for claim, _ in self._suspects])
        self._suspects = []
        if ingest_runner() == 'github':
            # The times are those of the schedule in .github/workflows/ingest.yml.
            then = 'It carries on by itself ' + (
                'after 00:00 UTC (5pm MST).' if reason.daily else 'at 5am or 5pm MST. Press Resume to carry on sooner.'
            )
        else:
            then = f'Press Resume{" after 00:00 UTC" if reason.daily else ""} to carry on.'
        await set_note(f'Paused. {reason}. {then}', self.stage)
        logger.info('Pausing the %s step. %s', self.stage, reason)

    async def give_back(self, claims: list[Claim]) -> None:
        for claim in claims:
            self._held.pop(claim, None)
        await release_pages(claims, self.stage)

    async def failed(self, claim: Claim, exc: Exception) -> None:
        reason = as_blocked(self.name, exc)
        if reason:
            await self.give_back([claim])
            await self.block(reason)
        elif self.blocked:
            await self.give_back([claim])
        elif is_outage(exc):
            self._suspects.append((claim, describe(exc)))
            if len(self._suspects) >= OUTAGE:
                await self.block(ServiceBlocked(self.name, 'the service is not answering'))
        else:
            await self._fail(claim, describe(exc))


class Worker:
    def __init__(
        self,
        seconds: float,
        *,
        budget: EmbeddingBudget | None = None,
        concurrency: int | None = None,
        retry_seconds: float = RETRY_SECONDS,
        clock=time.monotonic,
        reader: PageReader | None = None,
    ):
        self._clock = clock
        self._deadline = clock() + seconds
        self._concurrency = concurrency or ingest_concurrency()
        self._budget = budget or EmbeddingBudget.for_books()
        self._held: dict[Claim, str] = {}
        self._embedding = _Service(SERVICE, 'embed', self._held, retry_seconds)
        self._graph = _Service('The graph model', 'graph', self._held, retry_seconds)
        self._embed_done = asyncio.Event()
        self._books: OrderedDict[str, Book | None] = OrderedDict()
        self._opening = asyncio.Lock()
        self._reader = reader or PageReader(self._opening)
        self._unusable: set[str] = set()
        self._threads = ThreadPoolExecutor(self._concurrency, thread_name_prefix='graph')
        self.embedded = 0
        self.graphed = 0

    def _out_of_time(self) -> bool:
        return self._clock() >= self._deadline

    async def run(self) -> None:
        """Do everything there is to do, or as much as time and quotas allow."""
        try:
            await set_note(None)
            await settle()
            await self._clear_stale_uploads()
            await self._reader.pick_up()
            for document_id in await books_to_open():
                if not self._out_of_time():
                    await self._book(document_id)
            await self._match_exercises()
            async with asyncio.TaskGroup() as group:
                group.create_task(self._embed_all())
                group.create_task(self._graph_all())
            await self._embed_concepts()
        finally:
            self._threads.shutdown(wait=False, cancel_futures=True)
            await asyncio.to_thread(self._reader.close)
            for stage in ('embed', 'graph'):
                await release_pages([claim for claim, held_for in self._held.items() if held_for == stage], stage)
            self._held.clear()
            await settle()
        logger.info('Finished: %d pages embedded, %d pages read for the graph', self.embedded, self.graphed)

    async def _embed_concepts(self) -> None:
        """Last, because pages matter more when the day's allowance is short."""
        if not using_postgres() or self._embedding.blocked:
            return
        try:
            embedder = get_embedder()
        except ServiceBlocked:
            return
        await embed_concepts(embedder, self._budget, self._out_of_time)

    async def _clear_stale_uploads(self) -> None:
        for upload in await stale_uploads():
            try:
                await asyncio.to_thread(delete_pdf, upload['storage_path'])
                await forget_upload(upload['id'])
            except Exception as exc:
                logger.info('An abandoned upload could not be deleted (%s)', describe(exc))

    # ---------------------------------------------------------------- books

    async def _book(self, document_id: str) -> Book | None:
        """The book's cleaned text, read once per run. None if it was deleted or cannot be opened."""
        async with self._opening:
            if document_id in self._books:
                self._books.move_to_end(document_id)
                return self._books[document_id]
            if document_id in self._unusable:
                return None
            book = await self._open(document_id)
            if book is None:
                self._unusable.add(document_id)
                return None
            self._books[document_id] = book
            while len(self._books) > BOOKS_IN_MEMORY:
                self._books.popitem(last=False)
            return book

    async def _open(self, document_id: str) -> Book | None:
        document = await get_document(document_id)
        if not document:
            return None
        try:
            data = await asyncio.to_thread(download_pdf, document.get('storage_path') or '')
            pages = await asyncio.to_thread(extract_pages, data, document_id)
        except Exception as exc:
            final = isinstance(exc, (UnreadablePdf, FileNotFoundError))
            message = str(exc) if isinstance(exc, UnreadablePdf) else f'The PDF could not be loaded ({describe(exc)}).'
            await book_failed(document_id, message, final)
            logger.info('A book could not be opened (%s)', describe(exc))
            return None
        # The browser counted the pages. This count is the one that matters.
        if not await set_pages(document_id, len(pages), scan_warning=looks_like_scan(pages)):
            return None
        logger.info('Opened a book of %d pages', len(pages))
        clean = await asyncio.to_thread(strip_page_furniture, pages)
        texts = {page['page_number']: page['text'].strip() for page in clean}
        skipped = await skipped_pages(document_id)
        studied = tuple(text for number, text in texts.items() if number not in skipped)
        read = await self._reader.open(document_id, data, pages)
        return Book(document['title'], {**texts, **read}, studied, pages, texts, document['status'] == 'ready')

    # ---------------------------------------------------------------- exercises

    async def _match_exercises(self) -> None:
        """Before the slow steps: it needs no service, only the text of the book and its manuals."""
        for run in await due_matches():
            if self._out_of_time():
                return
            document_id, wanted = run['document_id'], run['wanted']
            try:
                result = await self._matched(document_id, run['trusted'])
                if result and await save_match(document_id, wanted, [_row(item) for item in result.exercises], result.report):
                    solved = sum(item.solution is not None for item in result.exercises)
                    logger.info('Found %d exercises, %d with a solution', len(result.exercises), solved)
            except _Unopened as reason:
                await match_failed(document_id, wanted, str(reason), reason.final)
            except Exception as exc:
                # The rest of the book does not depend on this.
                logger.warning('Matching exercises failed (%s)', describe(exc))
                await match_failed(document_id, wanted, f'Matching failed ({describe(exc)}).')

    async def _matched(self, document_id: str, trusted: bool) -> Result:
        async def pages(book_id: str, title: str, default: str) -> list[Page]:
            book = await self._book(book_id)
            if book is None:
                document = await get_document(book_id)
                raise _Unopened(f'"{title}" could not be opened.', not document or document['status'] == 'error')
            skipped, solutions = await page_choice(book_id)
            roles = {**dict.fromkeys(skipped, SKIP), **dict.fromkeys(solutions, SOLUTIONS)}
            return await asyncio.to_thread(make_pages, book.raw, roles, default)

        own = await pages(document_id, 'The book', STUDY)
        manuals = [
            (manual['id'], manual['title'], await pages(manual['id'], manual['title'], SOLUTIONS))
            for manual in await list_manuals(document_id)
        ]
        return await asyncio.to_thread(match, document_id, own, manuals, trusted)

    async def _claim(self, stage: str, limit: int) -> list[Claim]:
        claims = await claim_pages(stage, limit, LEASE_SECONDS, self._unusable)
        self._held.update(dict.fromkeys(claims, stage))
        return claims

    async def _texts(self, service: _Service, claims: list[Claim]) -> list[tuple[Claim, Book]]:
        """The claims whose book can be read. The others are given back."""
        found = []
        for claim in claims:
            book = await self._book(claim.document_id)
            if book is None:
                await service.give_back([claim])
            else:
                found.append((claim, book))
        return found

    async def _more_later(self, service: _Service) -> bool:
        """Nothing can be claimed now. Wait for a page that is held or resting; False when there is none."""
        if await service.judge_suspects():
            return True
        seconds = await seconds_until_due(service.stage, self._unusable)
        if seconds is None:
            return False
        await asyncio.sleep(min(max(seconds, 0) + 0.05, 15))
        return True

    # ---------------------------------------------------------------- embedding

    async def _embed_all(self) -> None:
        try:
            embedder = None
            if using_postgres():  # without a database there is nowhere to keep vectors
                try:
                    embedder = get_embedder()
                except ServiceBlocked as reason:
                    await self._embedding.block(reason)
            while not self._out_of_time() and not self._embedding.blocked:
                claims = await self._claim('embed', EMBED_PAGES)
                if claims:
                    await self._embed(embedder, claims)
                    await settle()
                elif not await self._more_later(self._embedding):
                    break
            await settle()
        finally:
            self._embed_done.set()

    async def _embed(self, embedder, claims: list[Claim]) -> None:
        batches: list[tuple[str, list[EmbeddedPage]]] = []
        size = 0
        started = self._clock()
        for claim, book in await self._texts(self._embedding, claims):
            if self._reader.needs(claim):
                if self._out_of_time() or self._clock() - started > READ_SECONDS:
                    await self._embedding.give_back([claim])
                    continue
                book.pages[claim.page_number] = await self._reader.read(claim, book.plain.get(claim.page_number, ''))
            page = {
                'document_id': claim.document_id,
                'page_number': claim.page_number,
                'text': book.pages.get(claim.page_number, ''),
            }
            chunks = chunk_pages([page])
            if book.studied_before and await keep_if_same(EmbeddedPage(claim, chunks), embedder.model if embedder else ''):
                self._held.pop(claim, None)
                self.embedded += 1
                continue
            # One request covers many pages, but whole pages of one book, so each is saved complete.
            same_book = batches and batches[-1][1][-1].claim.document_id == claim.document_id
            if not same_book or size + len(chunks) > MAX_BATCH:
                batches.append((book.title, []))
                size = 0
            batches[-1][1].append(EmbeddedPage(claim, chunks))
            size += len(chunks)

        for title, pages in batches:
            if self._embedding.blocked or self._out_of_time():
                await self._embedding.give_back([page.claim for page in pages])
                continue
            try:
                await self._add_vectors(embedder, title, pages)
            except Exception as exc:
                if as_blocked(SERVICE, exc) or len(pages) == 1:
                    await self._embedding.failed(pages[0].claim, exc)
                    await self._embedding.give_back([page.claim for page in pages[1:]])
                    continue
                # Something in the batch is bad. Go one page at a time to find it.
                for page in pages:
                    if self._embedding.blocked:
                        await self._embedding.give_back([page.claim])
                        continue
                    try:
                        await self._add_vectors(embedder, title, [page])
                    except Exception as page_exc:
                        await self._embedding.failed(page.claim, page_exc)
                    else:
                        await self._save_embedded(embedder, [page])
            else:
                await self._save_embedded(embedder, pages)

    async def _add_vectors(self, embedder, title: str, pages: list[EmbeddedPage]) -> None:
        texts = [chunk['content'] for page in pages for chunk in page.chunks]
        if embedder is None or not texts:
            return
        vectors: list[list[float]] = []
        for start in range(0, len(texts), MAX_BATCH):
            vectors += await self._budget.documents(embedder, texts[start : start + MAX_BATCH], title)
        await self._embedding.judge_suspects()
        for page in pages:
            page.vectors, vectors = vectors[: len(page.chunks)], vectors[len(page.chunks) :]

    async def _save_embedded(self, embedder, pages: list[EmbeddedPage]) -> None:
        self.embedded += await save_embedded(pages, embedder.model if embedder else None)
        for page in pages:
            self._held.pop(page.claim, None)

    # ---------------------------------------------------------------- the concept graph

    async def _graph_all(self) -> None:
        kg = get_kg_adapter()
        if kg is None or not kg.can_extract:
            await self._embed_done.wait()
            if count := await mark_graph_not_built():
                logger.info('No concept graph for %d pages: no model is set up to read pages', count)
            return
        running: set[asyncio.Task] = set()
        try:
            while True:
                stop = self._out_of_time() or self._graph.blocked
                room = self._concurrency - len(running)
                claims = [] if stop or not room else await self._claim('graph', room)
                running |= {asyncio.create_task(self._read_page(kg, claim)) for claim in claims}
                if running:
                    # Wake now and then to pick up pages that were embedded in the meantime.
                    finished, running = await asyncio.wait(running, timeout=2, return_when=asyncio.FIRST_COMPLETED)
                    for task in finished:
                        task.result()
                elif stop:
                    break
                elif self._embed_done.is_set():
                    if not await self._more_later(self._graph):
                        break
                else:
                    try:
                        await asyncio.wait_for(self._embed_done.wait(), timeout=1)
                    except TimeoutError:
                        pass
        finally:
            for task in running:
                task.cancel()

    async def _read_page(self, kg, claim: Claim) -> None:
        for _, book in await self._texts(self._graph, [claim]):
            # The text rules know words, not LaTeX.
            pages = book.plain if kg.builder == 'free' else book.pages
            text = pages.get(claim.page_number, '')
            try:
                page = await asyncio.get_running_loop().run_in_executor(
                    self._threads, kg.read_page, text, book.title, book.texts
                )
            except Exception as exc:
                await self._graph.failed(claim, exc)
                return
            await self._graph.judge_suspects()
            # This answer has been paid for, so a hiccup in the database should not lose it.
            for attempt in range(3):
                try:
                    self.graphed += await save_graph(claim, page['entities'], page['edges'], kg.builder)
                    break
                except Exception as exc:
                    if attempt == 2 or not is_outage(exc):
                        raise
                    await asyncio.sleep(2**attempt)
            self._held.pop(claim, None)
            if self.graphed % 25 == 0 and self.graphed:
                logger.info('%d pages read for the graph', self.graphed)
