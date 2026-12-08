"""The page queue on real Postgres: claims, leases, page changes, uploads and re-embedding."""

from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from psycopg.rows import dict_row

from fakes import FakeGraphExtractor, HashEmbedder, make_pdf, word
from integration_services import POSTGRES_URL

pytestmark = pytest.mark.integration


def _rows(sql: str, *params) -> list[dict]:
    with psycopg.connect(POSTGRES_URL, row_factory=dict_row, autocommit=True) as conn:
        cursor = conn.execute(sql, params)
        return cursor.fetchall() if cursor.description else []


@pytest.fixture
def database(integration_client):
    """The schema applied and emptied, for tests that call the data layer directly."""
    return integration_client


def _run(coroutine):
    return asyncio.run(coroutine)


async def _book(pages: int, skipped=(), solutions=(), manual_for=None) -> str:
    from data.uploads import confirm_upload, create_upload

    book = str(uuid.uuid4())
    await create_upload(book, 'Garden Book', None, False, f'documents/{book}/book.pdf', manual_for)
    assert await confirm_upload(book, pages, list(skipped), list(solutions))
    assert not await confirm_upload(book, pages, [])  # once only
    return book


def _embedded(claim, text='some text', model='hash-embedder'):
    from data.pages import EmbeddedPage

    chunk = {'chunk_id': f'{claim.document_id}_p{claim.page_number}_c0', 'page_number': claim.page_number, 'content': text}
    return EmbeddedPage(claim, [chunk], [HashEmbedder().embed_query(text)])


def _edge(evidence: str) -> tuple[list[dict], list[dict]]:
    entities = [{'key': key, 'name': key, 'type': 'concept', 'description': ''} for key in ('leaf', 'light')]
    return entities, [{'source': 'leaf', 'target': 'light', 'type': 'REQUIRES', 'evidence': evidence}]


def test_the_schema_can_be_applied_again_and_again(database) -> None:
    from data.connection import init_schema

    _run(init_schema())
    _run(init_schema())


def test_an_older_database_keeps_its_vectors_until_told_otherwise(database) -> None:
    from data.chunks import drop_old_vectors, embedding_status
    from data.connection import init_schema

    _rows('CREATE TABLE vector_chunks (chunk_id TEXT PRIMARY KEY, document_id UUID, embedding vector(3072))')
    _rows('ALTER TABLE vector_chunks ENABLE ROW LEVEL SECURITY')
    book = _run(_book(1))
    _rows("INSERT INTO chunks (chunk_id, document_id, page_number, content) VALUES ('old', %s, 1, 'text')", book)
    _run(init_schema())
    assert _run(embedding_status('hash-embedder')) == {'model': 'hash-embedder', 'missing': 1, 'old_vectors': True}
    assert _run(drop_old_vectors('hash-embedder')) is False  # a chunk still has no new vector
    assert _run(embedding_status('hash-embedder'))['old_vectors'] is True

    _reembed()
    assert _run(drop_old_vectors('hash-embedder')) is True
    assert _run(embedding_status('hash-embedder')) == {'model': 'hash-embedder', 'missing': 0, 'old_vectors': False}


def _reembed(embedder=None) -> bool:
    from ingestion.pacing import EmbeddingBudget
    from ingestion.reembed import reembed

    return _run(reembed(embedder or HashEmbedder(), EmbeddingBudget.for_books(), 60))


def test_reembedding_replaces_vectors_and_search_never_mixes_models(database) -> None:
    from data.chunks import nearest_chunks
    from data.pages import claim_pages, save_embedded

    class NewModel(HashEmbedder):
        model = 'new-model'

    async def prepare() -> str:
        book = await _book(3)
        claims = await claim_pages('embed', 9, 60)
        await save_embedded([_embedded(claim, f'plant {word(claim.page_number)}') for claim in claims], 'hash-embedder')
        return book

    book = _run(prepare())
    query = HashEmbedder().embed_query('plant')
    assert len(_run(nearest_chunks(query, 'hash-embedder', [book]))) == 3
    assert _run(nearest_chunks(query, 'new-model', [book])) == []
    assert _reembed(NewModel()) is True
    assert len(_run(nearest_chunks(query, 'new-model', [book]))) == 3
    assert _run(nearest_chunks(query, 'hash-embedder', [book])) == []


def test_two_workers_never_claim_the_same_page(database) -> None:
    from data.pages import _Postgres

    _run(_book(60, skipped=[1, 2]))
    with ThreadPoolExecutor(4) as pool:
        batches = list(pool.map(lambda _: _Postgres().claim('embed', 5, 60, []), range(16)))
    claimed = [claim.page_number for batch in batches for claim in batch]
    assert sorted(claimed) == list(range(3, 61))
    assert len({batch[0].token for batch in batches if batch}) == sum(bool(batch) for batch in batches)


def test_a_claim_skips_pages_another_transaction_has_locked(database) -> None:
    from data.pages import _Postgres

    _run(_book(3))
    with psycopg.connect(POSTGRES_URL) as other:
        other.execute('SELECT 1 FROM ingestion_pages WHERE page_number = 1 FOR UPDATE')
        assert [claim.page_number for claim in _Postgres().claim('embed', 9, 60, [])] == [2, 3]


def test_a_lease_runs_out_and_the_late_worker_is_refused(database) -> None:
    from data import pages

    async def scenario() -> None:
        await _book(2)
        (slow,) = await pages.claim_pages('embed', 1, 60)
        assert [claim.page_number for claim in await pages.claim_pages('embed', 9, 60)] == [2]
        assert 0 < await pages.seconds_until_due('embed') <= 60
        await asyncio.to_thread(_rows, "UPDATE ingestion_pages SET lease_until = NOW() - interval '1 second' WHERE page_number = 1")
        (fast,) = await pages.claim_pages('embed', 9, 60)
        assert fast.page_number == 1
        assert await pages.save_embedded([_embedded(slow, 'late')], 'hash-embedder') == 0
        assert await pages.save_embedded([_embedded(fast, 'in time')], 'hash-embedder') == 1

    _run(scenario())
    assert [row['content'] for row in _rows('SELECT content FROM chunks')] == ['in time']


def test_tries_run_out_and_releasing_costs_none(database) -> None:
    from data import pages

    async def scenario() -> str:
        book = await _book(2)
        for _ in range(pages.MAX_TRIES):
            claims = await pages.claim_pages('embed', 9, 60)
            await pages.fail_page(claims[0], 'embed', 'ValueError', 0)
            await pages.release_pages(claims[1:], 'embed')
        (left,) = await pages.claim_pages('embed', 9, 60)
        assert left.page_number == 2
        await pages.save_embedded([_embedded(left)], 'hash-embedder')
        await pages.settle()
        return book

    book = _run(scenario())
    state = _run(pages.progress())[book]
    assert state['failed_pages'] == [{'page_number': 1, 'step': 'embedding', 'error': 'ValueError'}]
    assert (state['embedded'], state['graph_left'], state['active']) == (1, 1, False)
    assert _rows('SELECT status FROM documents')[0]['status'] == 'ready'
    assert _run(pages.requeue(book, failed=True))
    assert _run(pages.progress())[book]['embed_left'] == 1
    assert _run(pages.has_work()) is True


def test_changing_pages_keeps_what_other_pages_say(database) -> None:
    from data import pages

    async def scenario() -> str:
        book = await _book(3, skipped=[3])
        claims = await pages.claim_pages('embed', 9, 60)
        await pages.save_embedded([_embedded(claim) for claim in claims], 'hash-embedder')
        for claim in await pages.claim_pages('graph', 9, 60):
            assert await pages.save_graph(claim, *_edge(f'page {claim.page_number}'))
        await pages.settle()
        return book

    book = _run(scenario())
    assert len(_rows('SELECT 1 FROM kg_edges')) == 2
    _run(pages.set_skipped(book, [1]))
    assert [row['evidence'] for row in _rows('SELECT evidence FROM kg_edges')] == ['page 2']
    assert [row['page_number'] for row in _rows('SELECT page_number FROM chunks')] == [2]
    assert len(_rows('SELECT 1 FROM chunk_embeddings')) == 1
    assert len(_rows('SELECT 1 FROM kg_entities')) == 2
    assert _rows('SELECT status FROM documents')[0]['status'] == 'ready'
    assert _run(pages.progress())[book]['embed_left'] == 1  # page 3 is queued now

    _run(pages.set_skipped(book, [1, 2]))
    assert _rows('SELECT 1 FROM kg_edges') == _rows('SELECT 1 FROM kg_entities') == _rows('SELECT 1 FROM chunks') == []
    assert _rows('SELECT status FROM documents')[0]['status'] == 'processing'


def test_nothing_is_saved_for_a_deleted_book(database) -> None:
    from data import pages
    from data.documents import delete_document

    async def scenario() -> None:
        book = await _book(2)
        first, second = await pages.claim_pages('embed', 9, 60)
        await pages.save_embedded([_embedded(first)], 'hash-embedder')
        (graph_claim,) = await pages.claim_pages('graph', 9, 60)
        await delete_document(book)
        assert await pages.save_embedded([_embedded(second)], 'hash-embedder') == 0
        assert await pages.save_graph(graph_claim, *_edge('late')) is False
        await pages.fail_page(second, 'embed', 'late')
        assert await pages.set_pages(book, 2) is False

    _run(scenario())
    for table in ('documents', 'ingestion_pages', 'chunks', 'kg_entities', 'kg_edges'):
        assert _rows(f'SELECT 1 FROM {table}') == [], table


def test_saving_and_clearing_the_graph_at_the_same_time_is_safe(database) -> None:
    """Two books share every concept while one of them is cleared again and again."""
    from data import graph

    async def ids() -> tuple[str, str]:
        return await _book(1), await _book(1)

    one, two = _run(ids())
    store = graph.PostgresGraph()

    def save(_):
        store.save_page(one, 1, *_edge('one'))

    def clear(_):
        store.save_page(two, 1, *_edge('two'))
        store.delete_book(two)

    with ThreadPoolExecutor(4) as pool:
        for job in [pool.submit(work, turn) for turn in range(25) for work in (save, clear)]:
            job.result()
    store.save_page(one, 1, *_edge('one'))
    assert [row['evidence'] for row in _rows('SELECT evidence FROM kg_edges')] == ['one']


def test_a_book_from_upload_to_graph_with_real_pages(database, monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker is stopped mid-book, a second one finishes, and no page is embedded or read twice."""
    from collections import Counter

    from data import pages
    from ingestion import worker as module
    from ingestion.embeddings import set_embedder
    from ingestion.pacing import EmbeddingBudget
    from knowledge_graph.service import set_kg_extractor

    read: Counter[str] = Counter()
    embedded: Counter[str] = Counter()

    class Limited(Exception):
        status_code = 429

    class Extractor(FakeGraphExtractor):
        limit = 7

        def extract(self, text, title=''):
            if read.total() >= self.limit:
                raise Limited
            read[text] += 1
            return super().extract(text, title)

    class Embedder(HashEmbedder):
        def embed_documents(self, texts, title=''):
            embedded.update(texts)
            return super().embed_documents(texts, title)

    data = make_pdf(*[f'About the {word(number)} plant.' for number in range(1, 41)])
    monkeypatch.setattr(module, 'download_pdf', lambda path: data)
    set_embedder(Embedder())
    extractor = Extractor()
    set_kg_extractor(extractor)

    async def work() -> dict:
        await module.Worker(60, budget=EmbeddingBudget.for_books(), concurrency=1).run()
        return (await pages.progress())[book]

    book = _run(_book(40, skipped=[1]))
    state = _run(work())
    assert (state['embedded'], state['graph_built'], state['failed']) == (39, 7, 0)
    assert 'rate limit' in _rows('SELECT ingest_note FROM documents')[0]['ingest_note']
    extractor.limit = 1000
    state = _run(work())
    assert (state['embedded'], state['graph_built'], state['graph_left']) == (39, 39, 0)
    assert set(read.values()) == set(embedded.values()) == {1}
    assert _run(pages.has_work()) is False


def test_abandoned_uploads_are_found_after_two_days(database) -> None:
    from data.uploads import create_upload, forget_upload, get_upload, stale_uploads

    upload = str(uuid.uuid4())
    _run(create_upload(upload, 'Book', None, False, 'documents/x/book.pdf'))
    assert _run(get_upload(upload))['storage_path'] == 'documents/x/book.pdf'
    assert _run(stale_uploads()) == []
    _rows("UPDATE pending_uploads SET created_at = NOW() - interval '3 days'")
    assert _run(get_upload(upload)) is None
    assert [row['id'] for row in _run(stale_uploads())] == [upload]
    _run(forget_upload(upload))
    assert _run(stale_uploads()) == []


def test_choosing_pages_through_the_api(integration_client) -> None:
    response = integration_client.post(
        '/documents',
        files={'file': ('g.pdf', make_pdf(*[f'The {word(n)} plant grows well.' for n in range(1, 5)]), 'application/pdf')},
        data={'title': 'Garden', 'skipped_pages': '1'},
    )
    assert response.status_code == 200, response.text
    book = response.json()['id']
    assert integration_client.put(f'/documents/{book}/pages', json={'skipped_pages': [4]}).status_code == 200
    choice = {'page_count': 4, 'skipped_pages': [4], 'solution_pages': []}
    assert integration_client.get(f'/documents/{book}/pages').json() == choice
    (row,) = integration_client.get('/documents').json()
    assert (row['status'], row['ingestion']['embedded'], row['ingestion']['graph_built']) == ('ready', 3, 3)
    assert integration_client.get('/admin/stats').json()['embedding']['old_vectors'] is False


def test_the_embedding_allowance_is_shared_and_never_passed(database) -> None:
    """Eight processes at once, room for ten requests: exactly ten get through."""
    from data.usage import _give_back, _spend

    with ThreadPoolExecutor(8) as pool:
        days = list(pool.map(lambda _: _spend(9, 95), range(30)))
    taken = [day for day in days if day]
    assert len(taken) == 10
    assert _rows('SELECT neurons FROM embedding_usage') == [{'neurons': 90.0}]
    _give_back(9, taken[0])
    assert _spend(9, 95) is not None
    assert _spend(9, 95) is None


def test_two_models_poolings_are_two_models(database) -> None:
    from data.chunks import nearest_chunks
    from data.pages import claim_pages, save_embedded

    async def prepare() -> str:
        book = await _book(1)
        (claim,) = await claim_pages('embed', 1, 60)
        await save_embedded([_embedded(claim, model='bge#mean')], 'bge#mean')
        return book

    book = _run(prepare())
    query = HashEmbedder().embed_query('some text')
    assert _run(nearest_chunks(query, 'bge#cls', [book])) == []
    assert len(_run(nearest_chunks(query, 'bge#mean', [book]))) == 1


def test_the_benchmark_reads_stored_vectors_of_one_model_only(database) -> None:
    from data.chunks import chunks_with_vectors
    from data.pages import claim_pages, save_embedded

    async def prepare() -> str:
        book = await _book(1)
        (claim,) = await claim_pages('embed', 1, 60)
        await save_embedded([_embedded(claim)], 'hash-embedder')
        return book

    book = _run(prepare())
    (chunk,) = _run(chunks_with_vectors([book], 'hash-embedder'))
    assert chunk['title'] == 'Garden Book'
    assert chunk['vector'] == pytest.approx(HashEmbedder().embed_query('some text'), abs=1e-3)
    (other,) = _run(chunks_with_vectors([book], 'other-model'))
    assert other['vector'] is None


def test_concepts_are_found_by_meaning_and_their_vectors_follow_them(database) -> None:
    from data.graph import PostgresGraph, concepts_missing
    from ingestion.embeddings import EMBED_MODEL

    book, other = _run(_book(2)), _run(_book(1))
    store = PostgresGraph()
    leaf = {'key': 'leaf', 'name': 'Leaf', 'type': 'concept', 'description': ''}
    root = {'key': 'root', 'name': 'Root', 'type': 'concept', 'description': 'drinks water'}
    store.save_page(book, 1, [leaf, root], [])
    assert store.next_unembedded('hash-embedder', 9) == [
        {'key': 'leaf', 'text': 'Leaf'}, {'key': 'root', 'text': 'Root: drinks water'},
    ]
    assert _reembed() is True
    assert store.count_unembedded('hash-embedder') == 0
    assert _run(concepts_missing(EMBED_MODEL)) == 2  # another model has made none

    query = HashEmbedder().embed_query('water drinks root')
    (found,) = store.nearest_entities(query, 'hash-embedder', [book], 5, 0.7)
    assert found['key'] == 'root' and found['similarity'] == pytest.approx(1.0, abs=1e-3)
    assert store.nearest_entities(query, 'hash-embedder', None, 5, 0.7) == [found]
    assert store.nearest_entities(query, 'hash-embedder', [other], 5, 0.0) == []
    assert store.nearest_entities(query, EMBED_MODEL, [book], 5, 0.0) == []

    # A description that arrives later makes the old vector out of date.
    store.save_page(book, 2, [{**leaf, 'description': 'catches light'}], [])
    assert store.next_unembedded('hash-embedder', 9) == [{'key': 'leaf', 'text': 'Leaf: catches light'}]
    store.save_embeddings([{'key': 'gone', 'text': 'Gone'}], [query], 'hash-embedder')  # deleted meanwhile
    store.delete_book(book)
    assert _rows('SELECT * FROM kg_entity_embeddings') == []


def test_saving_concept_vectors_while_books_are_deleted_never_deadlocks(database) -> None:
    from data.graph import PostgresGraph

    book = _run(_book(1))
    store = PostgresGraph()
    entities = [{'key': f'k{n}', 'name': f'k{n}', 'type': 'concept', 'description': ''} for n in range(30)]
    vector = HashEmbedder().embed_query('x')

    def work(turn: int) -> None:
        if turn % 3 == 0:
            store.delete_book(book)
        elif turn % 3 == 1:
            store.save_page(book, 1, entities, [])
        else:
            store.save_embeddings([{'key': e['key'], 'text': e['name']} for e in reversed(entities)], [vector] * 30, 'm')

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(work, range(45)))


def test_each_page_remembers_what_built_its_graph(database) -> None:
    from data import pages

    async def scenario() -> str:
        book = await _book(3)
        claims = await pages.claim_pages('embed', 9, 60)
        await pages.save_embedded([_embedded(claim) for claim in claims], 'hash-embedder')
        first, second, _ = await pages.claim_pages('graph', 9, 60)
        assert await pages.save_graph(first, *_edge('one'), 'free')
        assert await pages.save_graph(second, *_edge('two'))
        return book

    book = _run(scenario())
    rows = _rows('SELECT graph_builder FROM ingestion_pages ORDER BY page_number')
    assert [row['graph_builder'] for row in rows] == ['free', 'ai', None]
    assert _run(pages.progress())[book]['graph_free'] == 1
    _run(pages.set_skipped(book, [1]))
    assert _run(pages.progress())[book]['graph_free'] == 0
    assert _run(pages.skipped_pages(book)) == [1]
