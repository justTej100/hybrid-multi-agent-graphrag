"""The ingestion worker against the in-memory queue, with stand-ins for Cloudflare, DeepSeek and storage."""

from __future__ import annotations

import asyncio
import threading
import time
from collections import Counter
from datetime import timedelta

import pytest

from data import memory, pages
from data.documents import delete_document, get_document
from data.graph_memory import MemoryGraph
from data.uploads import confirm_upload, create_upload
from fakes import FakeGraphExtractor, HashEmbedder, make_pdf, word
from ingestion import worker as module
from ingestion.embeddings import set_embedder
from ingestion.worker import Worker
from knowledge_graph.adapter import KnowledgeGraphAdapter
from knowledge_graph.service import set_kg_adapter

BOOK = '11111111-1111-4111-8111-111111111111'


class ServiceError(Exception):
    def __init__(self, code: int):
        super().__init__('secret request text')
        self.status_code = code


class CountingEmbedder(HashEmbedder):
    """Counts how often each page is embedded, and fails on demand."""

    def __init__(self) -> None:
        self.seen: Counter[str] = Counter()
        self.concepts: Counter[str] = Counter()
        self.requests: list[int] = []
        self.fail = lambda texts: None

    def embed_documents(self, texts, title=''):
        if not texts[0].startswith('Page'):  # concepts, which come after the pages
            self.concepts.update(texts)
            return super().embed_documents(texts, title)
        self.requests.append(len(texts))
        if error := self.fail(texts):
            raise error
        self.seen.update(texts)
        return super().embed_documents(texts, title)


class CountingExtractor(FakeGraphExtractor):
    """Counts how often each page is read, and how many at once."""

    def __init__(self, seconds: float = 0) -> None:
        self.seen: Counter[str] = Counter()
        self.titles: set[str] = set()
        self.seconds = seconds
        self.fail = lambda text: None
        self.running = self.most_at_once = 0
        self._lock = threading.Lock()

    def extract(self, text, title=''):
        with self._lock:
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
            self.seen[text] += 1
            self.titles.add(title)
        try:
            time.sleep(self.seconds)
            if error := self.fail(text):
                raise error
            return super().extract(text, title)
        finally:
            with self._lock:
                self.running -= 1


@pytest.fixture
def embedder(monkeypatch: pytest.MonkeyPatch):
    embedder = CountingEmbedder()
    memory.reset()
    # The queue stays in memory, but the worker makes embeddings as it does with Postgres.
    monkeypatch.setattr(module, 'using_postgres', lambda: True)
    set_embedder(embedder)
    yield embedder
    set_embedder(None)
    memory.reset()


@pytest.fixture
def extractor():
    extractor = CountingExtractor()
    set_kg_adapter(KnowledgeGraphAdapter(MemoryGraph(), extractor))
    yield extractor
    set_kg_adapter(None)


async def _queue(monkeypatch: pytest.MonkeyPatch, count: int, skipped=(), book: str = BOOK) -> None:
    data = make_pdf(*[f'Page{number} explains the {word(number)} plant.' for number in range(1, count + 1)])
    monkeypatch.setattr(module, 'download_pdf', lambda path: data)
    await create_upload(book, 'Garden Book', None, False, f'documents/{book}/book.pdf')
    assert await confirm_upload(book, count, list(skipped))


def _worker(**options) -> Worker:
    return Worker(options.pop('seconds', 60), retry_seconds=0, **options)


async def _progress(book: str = BOOK) -> dict:
    return (await pages.progress())[book]


def _numbers(seen: Counter[str]) -> dict[int, int]:
    return {int(text.split()[0].removeprefix('Page')): count for text, count in seen.items()}


async def test_a_whole_book(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 40, skipped=[1, 2, 40])
    await _worker().run()
    state = await _progress()
    assert (state['pages'], state['skipped'], state['embedded'], state['graph_built']) == (37, 3, 37, 37)
    assert (await get_document(BOOK))['status'] == 'ready'
    # Skipped pages were never sent anywhere, and nothing was sent twice.
    assert _numbers(embedder.seen) == _numbers(extractor.seen) == dict.fromkeys(range(3, 40), 1)
    assert {chunk['page_number'] for chunk in memory.chunks} == set(range(3, 40))
    assert len(embedder.requests) == 2  # 37 pages, up to 32 in one request
    assert extractor.titles == {'Garden Book'}


async def test_interrupted_mid_book_then_resumed_without_repeating_a_page(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 40)
    extractor.seconds = 0.02
    run = asyncio.create_task(_worker(concurrency=2).run())
    while (await _progress())['graph_built'] < 5:
        await asyncio.sleep(0.005)
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    halfway = await _progress()
    assert 5 <= halfway['graph_built'] < 40
    assert not halfway['active']  # the pages in progress were given back
    finished = {number for number, row in memory.pages[BOOK].items() if row['graph_status'] == 'done'}

    await asyncio.sleep(0.05)  # let the abandoned threads end
    first = Counter(extractor.seen)
    await _worker().run()
    assert (await _progress())['graph_built'] == 40
    assert set(_numbers(embedder.seen).values()) == {1}
    again = _numbers(extractor.seen - first)
    assert not finished & set(again)  # no finished page was paid for twice
    assert sum(_numbers(extractor.seen).values()) <= 40 + 2  # at most the pages in progress


async def test_pages_of_a_killed_worker_come_back_when_the_lease_ends(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 3)
    dead = await pages.claim_pages('embed', 2, seconds=60)
    assert [claim.page_number for claim in dead] == [1, 2]
    assert [claim.page_number for claim in await pages.claim_pages('embed', 9, seconds=60)] == [3]
    assert await pages.claim_pages('embed', 9, seconds=60) == []  # all held
    for row in memory.pages[BOOK].values():
        row['lease_until'] -= timedelta(seconds=61)
    fresh = await pages.claim_pages('embed', 9, seconds=60)
    assert [claim.page_number for claim in fresh] == [1, 2, 3]
    # The first worker was only slow. Its late result is refused, because the page is no longer its own.
    assert await pages.save_embedded([pages.EmbeddedPage(dead[0])], None) == 0
    assert await pages.save_embedded([pages.EmbeddedPage(fresh[0])], None) == 1


async def test_a_page_whose_worker_keeps_dying_is_marked_failed(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 2)
    for _ in range(pages.MAX_TRIES):
        (claim,) = await pages.claim_pages('embed', 1, seconds=-1)
        assert claim.page_number == 1
    await _worker().run()
    state = await _progress()
    assert state['failed_pages'] == [{'page_number': 1, 'step': 'embedding', 'error': pages.CRASHED}]
    assert (await get_document(BOOK))['status'] == 'ready'  # the rest of the book works


async def test_a_bad_page_fails_after_three_tries_and_retry_gives_it_another_chance(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 5)
    embedder.fail = lambda texts: ValueError('Page2 secret') if any('Page2 ' in text for text in texts) else None
    extractor.fail = lambda text: ValueError('secret') if 'Page4 ' in text else None
    await _worker().run()
    state = await _progress()
    assert state['failed_pages'] == [
        {'page_number': 2, 'step': 'embedding', 'error': 'ValueError'},  # the type only, never the message
        {'page_number': 4, 'step': 'graph', 'error': 'ValueError'},
    ]
    assert _numbers(extractor.seen)[4] == pages.MAX_TRIES
    assert (await get_document(BOOK))['status'] == 'ready'

    embedder.fail = extractor.fail = lambda _: None
    assert await pages.requeue(BOOK, failed=False)  # resume leaves failed pages alone
    assert (await _progress())['failed'] == 2
    assert await pages.requeue(BOOK, failed=True)
    await _worker().run()
    state = await _progress()
    assert (state['failed'], state['graph_built']) == (0, 5)


async def test_a_rate_limit_saves_progress_and_costs_no_tries(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 40)
    embedder.fail = lambda texts: ServiceError(429) if len(embedder.requests) == 2 else None
    extractor.fail = lambda text: ServiceError(429) if extractor.seen.total() > 10 else None
    await _worker(concurrency=1).run()
    state = await _progress()
    assert (state['embedded'], state['graph_built'], state['failed']) == (32, 10, 0)
    assert all(row['embed_tries'] == 0 for row in memory.pages[BOOK].values() if row['embed_status'] == 'pending')
    assert all(row['graph_tries'] == 0 for row in memory.pages[BOOK].values() if row['graph_status'] == 'pending')
    assert 'rate limit' in memory.documents[BOOK]['ingest_note']
    assert (await get_document(BOOK))['status'] == 'processing'  # 8 pages cannot be searched yet

    embedder.fail = extractor.fail = lambda _: None
    await _worker().run()
    assert (await _progress())['graph_built'] == 40
    assert memory.documents[BOOK]['ingest_note'] is None


async def test_an_outage_stops_the_run_and_blames_no_page(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 10)
    extractor.fail = lambda text: ServiceError(503)
    await _worker(concurrency=2).run()
    state = await _progress()
    assert (state['embedded'], state['graph_built'], state['failed']) == (10, 0, 0)
    assert extractor.seen.total() <= 4
    assert all(row['graph_tries'] == 0 for row in memory.pages[BOOK].values())
    assert (await get_document(BOOK))['status'] == 'ready'


async def test_one_page_that_always_times_out_does_not_stop_the_others(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 10)
    extractor.fail = lambda text: TimeoutError() if 'Page3 ' in text else None
    await _worker(concurrency=2).run()
    state = await _progress()
    assert [page['page_number'] for page in state['failed_pages']] == [3]
    assert state['graph_built'] == 9


async def test_running_out_of_time_leaves_the_rest_for_later(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 40)
    await _worker(seconds=0).run()
    assert embedder.requests == []
    assert (await _progress())['embed_left'] == 40


async def test_without_deepseek_the_missing_graph_is_recorded_and_can_be_built_later(embedder, monkeypatch) -> None:
    await _queue(monkeypatch, 4)
    await _worker().run()
    state = await _progress()
    assert (state['graph_not_built'], state['graph_built'], state['graph_left']) == (4, 0, 0)
    assert (await get_document(BOOK))['status'] == 'ready'
    assert not await pages.has_work()

    extractor = CountingExtractor()
    set_kg_adapter(KnowledgeGraphAdapter(MemoryGraph(), extractor))
    try:
        await pages.requeue(BOOK, failed=False)
        await _worker().run()
    finally:
        set_kg_adapter(None)
    assert (await _progress())['graph_built'] == 4
    assert len(embedder.requests) == 1  # nothing was embedded again


async def test_deleting_a_book_while_it_is_processed(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 40)
    extractor.seconds = 0.01
    run = asyncio.create_task(_worker(concurrency=2).run())
    while (await _progress())['graph_built'] < 3:
        await asyncio.sleep(0.005)
    await delete_document(BOOK)
    await run  # no error
    from data import graph

    assert memory.documents == {} and memory.pages == {} and memory.chunks == []
    assert graph.get_store().entities == {} and graph.get_store().edges == {}


async def test_a_damaged_pdf_is_an_error_with_a_reason(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 2)
    monkeypatch.setattr(module, 'download_pdf', lambda path: b'not a pdf')
    await _worker().run()
    book = await get_document(BOOK)
    assert (book['status'], book['error_message']) == ('error', 'The PDF could not be opened.')
    assert not await pages.has_work()


async def test_a_ready_book_stays_ready_when_its_pdf_is_gone(embedder, extractor, monkeypatch) -> None:
    from data.figures import read_again

    await _queue(monkeypatch, 2)
    await _worker().run()
    chunks = len(memory.chunks)
    assert await read_again(BOOK) == 2

    def gone(path):
        raise FileNotFoundError

    monkeypatch.setattr(module, 'download_pdf', gone)
    await _worker().run()
    assert (await get_document(BOOK))['status'] == 'ready'
    assert len(memory.chunks) == chunks > 0
    assert {row['embed_status'] for row in memory.pages[BOOK].values()} == {'failed'}
    assert not await pages.has_work()


async def test_the_real_page_count_wins_over_the_browsers(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 3)
    await pages.set_pages(BOOK, 9)
    await _worker().run()
    state = await _progress()
    assert (state['pages'], state['graph_built']) == (3, 3)


async def test_graph_pages_overlap_up_to_the_limit(embedder, monkeypatch) -> None:
    async def run(concurrency: int) -> tuple[float, int]:
        memory.reset()
        extractor = CountingExtractor(seconds=0.1)
        set_kg_adapter(KnowledgeGraphAdapter(MemoryGraph(), extractor))
        await _queue(monkeypatch, 24)
        started = time.perf_counter()
        await _worker(concurrency=concurrency).run()
        assert (await _progress())['graph_built'] == 24
        return time.perf_counter() - started, extractor.most_at_once

    try:
        one, alone = await run(1)
        eight, together = await run(8)
    finally:
        set_kg_adapter(None)
    print(f'24 pages at 0.1 s each: {one:.2f} s one at a time, {eight:.2f} s eight at a time')
    assert (alone, together) == (1, 8)
    assert eight < one / 2


async def test_changing_the_pages_after_processing(embedder, extractor, monkeypatch) -> None:
    from data import graph

    await _queue(monkeypatch, 4, skipped=[4])
    await _worker().run()
    store = graph.get_store()
    edge = ('variance', 'data', 'ESTIMATES')
    assert {page for _, page in store.edges[edge]} == {1, 2, 3}

    await pages.set_skipped(BOOK, [1, 2])  # leave out two finished pages, take in page 4
    assert {chunk['page_number'] for chunk in memory.chunks} == {3}
    assert {page for _, page in store.edges[edge]} == {3}  # page 3 also says so, so it stays
    assert 'variance' in store.entities
    assert (await _progress())['failed'] == 0
    before = Counter(embedder.seen)
    await _worker().run()
    assert _numbers(embedder.seen - before) == {4: 1}  # only the new page
    assert await pages.skipped_pages(BOOK) == [1, 2]

    await pages.set_skipped(BOOK, [3, 4, 1])  # now only page 2, which was removed and must be queued again
    assert store.entities == {} and store.edges == {}
    assert (await get_document(BOOK))['status'] == 'processing'
    await _worker().run()
    assert (await get_document(BOOK))['status'] == 'ready'


async def test_a_page_skipped_while_it_is_read_is_not_brought_back(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 2)
    (claim, _) = await pages.claim_pages('embed', 2, seconds=60)
    await pages.set_skipped(BOOK, [1])
    assert await pages.save_embedded([pages.EmbeddedPage(claim, [{'chunk_id': 'x', 'page_number': 1, 'content': 'x'}])], None) == 0
    assert memory.chunks == []


async def test_the_daily_allowance_pauses_the_book_and_the_next_day_finishes_it(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 40)
    embedder.neurons = lambda texts: 100.0 * len(texts)
    monkeypatch.setenv('INGEST_NEURONS_PER_DAY', '3500')  # room for the first 32 pages
    monkeypatch.setenv('INGEST_RUNNER', 'github')
    await _worker().run()
    state = await _progress()
    assert (state['embedded'], state['embed_left'], state['failed']) == (32, 8, 0)
    assert 'after 00:00 UTC' in (await get_document(BOOK))['ingest_note']
    assert len(embedder.requests) == 1  # stopped before calling

    memory.neurons.clear()  # a new day
    await _worker().run()
    assert (await _progress())['embedded'] == 40
    assert set(_numbers(embedder.seen).values()) == {1}
    assert (await get_document(BOOK))['ingest_note'] is None


async def test_concepts_are_embedded_after_the_pages_and_only_once(embedder, extractor, monkeypatch) -> None:
    await _queue(monkeypatch, 3)
    await _worker().run()
    assert embedder.concepts == {'variance: spread of data': 1, 'data: observations': 1}
    await _worker().run()
    assert set(embedder.concepts.values()) == {1}


async def test_a_whole_book_without_a_model(embedder, monkeypatch) -> None:
    from ingestion.free_extractor import FreeExtractor

    texts = ['The osmotic pressure rises in the root cap.', 'The osmotic pressure falls in the root cap.', 'Osmotic pressure.']
    monkeypatch.setattr(module, 'download_pdf', lambda path: make_pdf(*texts))
    await create_upload(BOOK, 'Garden Book', None, False, f'documents/{BOOK}/book.pdf')
    assert await confirm_upload(BOOK, 3, [3])
    store = MemoryGraph()
    set_kg_adapter(KnowledgeGraphAdapter(store, FreeExtractor()))
    try:
        await _worker().run()
    finally:
        set_kg_adapter(None)
    state = await _progress()
    assert (state['graph_built'], state['graph_free'], state['failed']) == (2, 2, 0)
    assert {'osmotic pressure', 'root cap'} <= set(store.entities)
