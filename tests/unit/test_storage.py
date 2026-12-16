from __future__ import annotations

from pathlib import Path

import pytest


def test_publishable_key_is_not_used_for_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('SUPABASE_URL', 'https://example.supabase.co')
    monkeypatch.setenv('SUPABASE_KEY', 'sb_publishable_test_key')
    monkeypatch.delenv('SUPABASE_SERVICE_KEY', raising=False)
    monkeypatch.delenv('SUPABASE_SERVICE_ROLE_KEY', raising=False)

    import storage

    assert storage.supabase_write_key() is None
    assert storage._use_supabase_storage() is False


def test_service_key_alias_is_preferred(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('SUPABASE_URL', 'https://example.supabase.co')
    monkeypatch.setenv('SUPABASE_KEY', 'sb_publishable_test_key')
    monkeypatch.setenv('SUPABASE_SERVICE_KEY', 'sb_secret_service_key')
    monkeypatch.setenv('STORAGE_BACKEND', 'supabase')

    import storage

    assert storage.supabase_write_key() == 'sb_secret_service_key'
    assert storage._use_supabase_storage() is True


def test_upload_pdf_falls_back_to_local_with_publishable_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv('SUPABASE_URL', 'https://example.supabase.co')
    monkeypatch.setenv('SUPABASE_KEY', 'sb_publishable_test_key')
    monkeypatch.delenv('SUPABASE_SERVICE_KEY', raising=False)
    monkeypatch.setenv('STORAGE_BACKEND', 'local')

    import storage

    monkeypatch.setattr(storage, 'LOCAL_UPLOAD_DIR', tmp_path)

    path = storage.upload_pdf('doc-123', 'book.pdf', b'%PDF-1.4 test')
    assert path == str(tmp_path / 'doc-123.pdf')
    assert Path(path).read_bytes() == b'%PDF-1.4 test'


def test_storage_backend_defaults_local_in_development(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('STORAGE_BACKEND', raising=False)
    monkeypatch.setenv('ENVIRONMENT', 'development')
    import storage

    assert storage.storage_backend() == 'local'


def test_storage_backend_supabase_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('STORAGE_BACKEND', raising=False)
    monkeypatch.setenv('ENVIRONMENT', 'production')
    import storage

    assert storage.storage_backend() == 'supabase'


def test_upload_requires_service_key_when_supabase_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('STORAGE_BACKEND', 'supabase')
    monkeypatch.setenv('SUPABASE_URL', 'https://example.supabase.co')
    monkeypatch.delenv('SUPABASE_SERVICE_KEY', raising=False)
    monkeypatch.delenv('SUPABASE_SERVICE_ROLE_KEY', raising=False)
    monkeypatch.delenv('SUPABASE_KEY', raising=False)

    import storage

    with pytest.raises(storage.StorageError, match='SUPABASE_SERVICE_KEY'):
        storage.upload_pdf('doc-1', 'book.pdf', b'%PDF-1.4')


def test_a_bucket_that_was_made_public_is_made_private_again() -> None:
    from types import SimpleNamespace

    import storage

    changed: list = []

    class Buckets:
        def __init__(self, public: bool | None):
            self.public = public

        def get_bucket(self, name):
            if self.public is None:
                raise RuntimeError('not found')
            return SimpleNamespace(public=self.public)

        def create_bucket(self, name, options):
            changed.append(('create', options['public']))

        def update_bucket(self, name, options):
            changed.append(('update', options['public']))

    for public in (None, False, True):
        storage.ensure_private_bucket(Buckets(public), 'books', 10, 'application/pdf')
    assert changed == [('create', False), ('update', False)]
