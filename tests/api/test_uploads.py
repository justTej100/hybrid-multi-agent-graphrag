"""Uploading, choosing pages, and carrying on: the admin routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import storage
from data import memory
from fakes import make_pdf
from storage import MAX_PDF_BYTES

MISSING = '99999999-9999-4999-8999-999999999999'
START = {'title': 'Garden Book', 'filename': 'garden.pdf', 'size': 1000}


class FakeBucket:
    """Supabase Storage, as far as uploads need it."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.signed: list[str] = []

    def create_signed_upload_url(self, path):
        self.signed.append(path)
        return {'signed_url': f'https://storage.example/{path}?token=t', 'path': path, 'token': 't'}

    def info(self, path):
        if path not in self.files:
            error = Exception('Object not found')
            error.status = 400
            raise error
        return {'size': len(self.files[path])}

    def download(self, path):
        return self.files[path]

    def remove(self, paths):
        for path in paths:
            self.files.pop(path, None)


@pytest.fixture
def bucket(monkeypatch: pytest.MonkeyPatch, authenticated_client: TestClient) -> FakeBucket:
    bucket = FakeBucket()
    monkeypatch.setenv('STORAGE_BACKEND', 'supabase')
    monkeypatch.setattr(storage, '_bucket', lambda: bucket)
    monkeypatch.setattr(storage, '_ensure_bucket', lambda: None)
    return bucket


def _pdf(count: int = 4) -> bytes:
    return make_pdf(*[f'Page {number} explains how plants grow in spring.' for number in range(1, count + 1)])


def _direct(client: TestClient, **data):
    return client.post('/documents', files={'file': ('g.pdf', _pdf(), 'application/pdf')}, data={'title': 'G', **data})


def _listed(client: TestClient, document_id: str) -> dict:
    return next(row for row in client.get('/documents').json() if row['id'] == document_id)


def test_signed_upload_from_start_to_ready(authenticated_client: TestClient, bucket: FakeBucket) -> None:
    started = authenticated_client.post('/documents/uploads', json={**START, 'description': 'Plants', 'shared': True}).json()
    assert started['mode'] == 'signed'
    path = f"documents/{started['id']}/book.pdf"  # chosen by the server, not from the file's name
    assert bucket.signed == [path] and started['upload_url'].startswith('https://storage.example/')
    assert authenticated_client.get('/documents').json() == []  # no book until the file is there

    complete = f"/documents/uploads/{started['id']}/complete"
    choice = {'page_count': 4, 'skipped_pages': [1, 4]}
    assert authenticated_client.post(complete, json=choice).status_code == 409  # not arrived
    bucket.files[path] = _pdf()
    done = authenticated_client.post(complete, json=choice)
    assert done.status_code == 200, done.text
    assert done.json()['id'] == started['id']

    book = _listed(authenticated_client, started['id'])
    assert (book['status'], book['total_pages'], book['shared'], book['description']) == ('ready', 4, True, 'Plants')
    assert (book['ingestion']['pages'], book['ingestion']['skipped'], book['ingestion']['embedded']) == (2, 2, 2)
    assert {chunk['page_number'] for chunk in memory.chunks} == {2, 3}
    assert authenticated_client.post(complete, json=choice).status_code == 200  # a second click changes nothing
    assert len(authenticated_client.get('/documents').json()) == 1


@pytest.mark.parametrize(
    'extra',
    [
        {'storage_path': 'documents/someone-else/book.pdf'},
        {'storage_path': '../../etc/passwd'},
        {'path': 'C:/Windows/win.ini'},
    ],
)
def test_the_browser_cannot_name_a_storage_path(authenticated_client: TestClient, bucket: FakeBucket, extra: dict) -> None:
    assert authenticated_client.post('/documents/uploads', json={**START, **extra}).status_code == 422
    started = authenticated_client.post('/documents/uploads', json=START).json()
    complete = f"/documents/uploads/{started['id']}/complete"
    assert authenticated_client.post(complete, json={'page_count': 1, **extra}).status_code == 422


@pytest.mark.parametrize('upload_id', [MISSING, '..%2F..%2Fetc', 'not-a-uuid'])
def test_only_uploads_this_server_started_can_be_confirmed(authenticated_client, bucket: FakeBucket, upload_id: str) -> None:
    bucket.files[f'documents/{upload_id}/book.pdf'] = _pdf()  # there, but nobody asked for it
    response = authenticated_client.post(f'/documents/uploads/{upload_id}/complete', json={'page_count': 1})
    assert response.status_code in {404, 405, 422}
    assert authenticated_client.get('/documents').json() == []


def test_the_size_limit_is_checked_before_and_after(authenticated_client, bucket: FakeBucket, monkeypatch) -> None:
    too_big = authenticated_client.post('/documents/uploads', json={**START, 'size': MAX_PDF_BYTES + 1})
    assert too_big.status_code == 413 and '50 MB' in too_big.json()['detail']
    assert authenticated_client.post('/documents/uploads', json={**START, 'filename': 'a.exe'}).status_code == 400

    started = authenticated_client.post('/documents/uploads', json=START).json()  # says 1000 bytes
    path = bucket.signed[-1]
    bucket.files[path] = _pdf()
    monkeypatch.setattr(bucket, 'info', lambda path: {'size': MAX_PDF_BYTES + 1})
    complete = authenticated_client.post(f"/documents/uploads/{started['id']}/complete", json={'page_count': 4})
    assert complete.status_code == 413
    assert path not in bucket.files  # and it does not stay in storage


def test_a_storage_failure_is_reported_without_details(authenticated_client, bucket: FakeBucket, monkeypatch) -> None:
    def broken(path):
        raise RuntimeError('service key sb_secret_x refused')

    monkeypatch.setattr(bucket, 'create_signed_upload_url', broken)
    response = authenticated_client.post('/documents/uploads', json=START)
    assert response.status_code == 503 and 'sb_secret' not in response.text


def test_local_storage_uploads_through_the_api(authenticated_client: TestClient) -> None:
    assert authenticated_client.post('/documents/uploads', json=START).json() == {'mode': 'direct'}
    document_id = _direct(authenticated_client, skipped_pages='1, 2').json()['id']
    book = _listed(authenticated_client, document_id)
    assert (book['status'], book['ingestion']['pages'], book['ingestion']['skipped']) == ('ready', 2, 2)
    # No database and no DeepSeek key here: said clearly, not left waiting.
    assert (book['ingestion']['graph_not_built'], book['ingestion']['graph_left']) == (2, 0)


@pytest.mark.parametrize('skipped', ['0', '5', '-1', 'x', '1,2,3,4', '1.5'])
def test_a_bad_choice_of_pages_is_refused(authenticated_client: TestClient, skipped: str) -> None:
    assert _direct(authenticated_client, skipped_pages=skipped).status_code == 422
    assert authenticated_client.get('/documents').json() == []


def test_a_file_that_is_not_really_a_pdf_is_refused(authenticated_client: TestClient) -> None:
    response = authenticated_client.post('/documents', files={'file': ('g.pdf', b'hello', 'application/pdf')}, data={'title': 'G'})
    assert response.status_code == 400


def test_pages_can_be_changed_later(authenticated_client: TestClient) -> None:
    document_id = _direct(authenticated_client, skipped_pages='4').json()['id']
    url = f'/documents/{document_id}/pages'
    assert authenticated_client.get(url).json() == {'page_count': 4, 'skipped_pages': [4], 'solution_pages': []}
    changed = authenticated_client.put(url, json={'skipped_pages': [2, 1, 2]})
    assert changed.status_code == 200 and changed.json()['skipped_pages'] == [1, 2]
    assert {chunk['page_number'] for chunk in memory.chunks} == {3, 4}
    assert _listed(authenticated_client, document_id)['status'] == 'ready'
    for bad in ([5], [0], [1, 2, 3, 4], ['a'], [True, 'x']):
        assert authenticated_client.put(url, json={'skipped_pages': bad}).status_code == 422
    assert authenticated_client.get(url).json()['skipped_pages'] == [1, 2]


def test_retry_and_resume(authenticated_client: TestClient) -> None:
    document_id = _direct(authenticated_client).json()['id']
    row = memory.pages[document_id][2]
    row.update(embed_status='failed', embed_tries=3, last_error='ValueError')
    assert _listed(authenticated_client, document_id)['ingestion']['failed_pages'] == [
        {'page_number': 2, 'step': 'embedding', 'error': 'ValueError'}
    ]
    assert authenticated_client.post(f'/documents/{document_id}/ingestion/resume').status_code == 200
    assert _listed(authenticated_client, document_id)['ingestion']['failed'] == 1
    assert authenticated_client.post(f'/documents/{document_id}/ingestion/retry').status_code == 200
    assert _listed(authenticated_client, document_id)['ingestion']['failed'] == 0
    assert authenticated_client.post(f'/documents/{MISSING}/ingestion/retry').status_code == 404
    assert authenticated_client.post(f'/documents/{document_id}/ingestion/explode').status_code == 422


@pytest.mark.parametrize('who', ['guest', 'nobody'])
def test_all_of_it_is_admin_only(client: TestClient, who: str) -> None:
    from conftest import _session

    if who == 'guest':
        _session(client, 'guest@example.com')
    expected = 403 if who == 'guest' else 401
    calls = [
        ('POST', '/documents/uploads', START),
        ('POST', f'/documents/uploads/{MISSING}/complete', {'page_count': 1}),
        ('GET', f'/documents/{MISSING}/pages', None),
        ('PUT', f'/documents/{MISSING}/pages', {'skipped_pages': []}),
        ('POST', f'/documents/{MISSING}/ingestion/retry', None),
        ('POST', f'/documents/{MISSING}/ingestion/resume', None),
    ]
    for method, url, body in calls:
        assert client.request(method, url, json=body).status_code == expected, url


def test_guests_do_not_see_ingestion_details(admin_and_guest) -> None:
    admin, guest = admin_and_guest
    _direct(admin)
    (row,) = guest.get('/documents').json()
    assert not {'ingestion', 'ingest_note', 'ingest_tries', 'storage_path'} & set(row)
