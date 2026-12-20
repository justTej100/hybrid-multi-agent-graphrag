from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections.abc import AsyncIterator
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

LOCAL_UPLOAD_DIR = Path(__file__).parent / 'uploaded_pdfs'
DEFAULT_BUCKET = 'openbook-pdfs'
MAX_PDF_MB = 50
MAX_PDF_BYTES = MAX_PDF_MB * 1024 * 1024
_PIECE = 256 * 1024
_PUBLISHABLE_KEY_WARNING_EMITTED = False
_clients = threading.local()


class StorageError(RuntimeError):
    pass


def _bucket_name() -> str:
    return os.environ.get('SUPABASE_BUCKET', DEFAULT_BUCKET)


def _is_publishable_supabase_key(key: str) -> bool:
    lowered = key.lower()
    return lowered.startswith('sb_publishable_') or lowered.startswith('publishable_')


def supabase_write_key() -> str | None:
    for env_name in ('SUPABASE_SERVICE_KEY', 'SUPABASE_SERVICE_ROLE_KEY'):
        value = os.environ.get(env_name, '').strip()
        if value:
            return value

    key = os.environ.get('SUPABASE_KEY', '').strip()
    if not key or _is_publishable_supabase_key(key):
        return None
    return key


def storage_backend() -> str:
    explicit = os.environ.get('STORAGE_BACKEND', '').strip().lower()
    if explicit in {'supabase', 'local'}:
        return explicit
    env = os.environ.get('ENVIRONMENT', '').strip().lower()
    if env in {'prod', 'production'}:
        return 'supabase'
    return 'local'


def _use_supabase_storage() -> bool:
    return storage_backend() == 'supabase'


def _require_supabase_config() -> None:
    if not os.environ.get('SUPABASE_URL', '').strip():
        raise StorageError(
            'STORAGE_BACKEND=supabase requires SUPABASE_URL. '
            'See .env.example for Supabase setup.'
        )
    if not supabase_write_key():
        raise StorageError(
            'STORAGE_BACKEND=supabase requires SUPABASE_SERVICE_KEY (service_role). '
            'Publishable keys cannot upload files.'
        )


def _warn_if_publishable_key_configured() -> None:
    global _PUBLISHABLE_KEY_WARNING_EMITTED
    if _PUBLISHABLE_KEY_WARNING_EMITTED:
        return
    key = os.environ.get('SUPABASE_KEY', '').strip()
    if os.environ.get('SUPABASE_URL', '').strip() and key and _is_publishable_supabase_key(key):
        _PUBLISHABLE_KEY_WARNING_EMITTED = True
        logger.warning(
            'SUPABASE_KEY is a publishable key and cannot upload to Storage. '
            'Set SUPABASE_SERVICE_KEY to your service_role secret.'
        )


def _bucket():
    return _client().storage.from_(_bucket_name())


def _client():
    from supabase import create_client

    _require_supabase_config()
    account = (os.environ['SUPABASE_URL'], supabase_write_key() or '')
    if getattr(_clients, 'account', None) != account:
        _clients.client = create_client(*account)
        _clients.account = account
    return _clients.client


def ensure_private_bucket(storage, name: str, max_bytes: int, mime_type: str) -> None:
    options = {'public': False, 'file_size_limit': max_bytes, 'allowed_mime_types': [mime_type]}
    try:
        bucket = storage.get_bucket(name)
    except Exception:
        storage.create_bucket(name, options=options)
        return
    if getattr(bucket, 'public', False) is True:
        logger.warning('The storage bucket %s was public. Making it private.', name)
        storage.update_bucket(name, options)


def _ensure_bucket() -> None:
    ensure_private_bucket(_client().storage, _bucket_name(), MAX_PDF_BYTES, 'application/pdf')


def _upload_local(document_id: str, data: bytes) -> str:
    LOCAL_UPLOAD_DIR.mkdir(exist_ok=True)
    path = LOCAL_UPLOAD_DIR / f'{document_id}.pdf'
    path.write_bytes(data)
    return str(path)


def _upload_supabase(document_id: str, filename: str, data: bytes) -> str:
    safe_name = Path(filename).name or f'{document_id}.pdf'
    storage_path = f'documents/{document_id}/{safe_name}'
    _ensure_bucket()
    _bucket().upload(storage_path, data, {'content-type': 'application/pdf', 'upsert': 'true'})
    return storage_path


def create_upload_url(document_id: str) -> tuple[str, str]:
    storage_path = f'documents/{document_id}/book.pdf'
    _ensure_bucket()
    return _bucket().create_signed_upload_url(storage_path)['signed_url'], storage_path


def stored_size(storage_path: str) -> int | None:
    try:
        info = _bucket().info(storage_path)
    except StorageError:
        raise
    except Exception as exc:
        if str(getattr(exc, 'status', '')) in {'400', '404'}:
            return None
        raise StorageError('Supabase Storage did not answer.') from exc
    return int(info.get('size') or 0)


def upload_pdf(document_id: str, filename: str, data: bytes) -> str:
    if _use_supabase_storage():
        return _upload_supabase(document_id, filename, data)

    _warn_if_publishable_key_configured()
    if os.environ.get('SUPABASE_URL', '').strip() and supabase_write_key():
        try:
            return _upload_supabase(document_id, filename, data)
        except Exception as exc:
            logger.warning('Supabase upload failed (%s); using local storage.', exc)

    return _upload_local(document_id, data)


def download_pdf(storage_path: str) -> bytes:
    path = Path(storage_path)
    if path.exists():
        return path.read_bytes()

    if storage_backend() == 'local' and not supabase_write_key():
        raise FileNotFoundError(storage_path)

    return _bucket().download(storage_path)


def _private_address(storage_path: str) -> str:
    try:
        return _bucket().create_signed_url(storage_path, 60)['signedURL']
    except StorageError:
        raise
    except Exception as exc:
        if str(getattr(exc, 'status', '')) in {'400', '404'}:
            raise FileNotFoundError(storage_path) from None
        raise StorageError('Supabase Storage did not answer.') from exc


async def read_pdf(storage_path: str) -> AsyncIterator[bytes]:
    path = Path(storage_path)
    if path.is_file():
        with path.open('rb') as file:
            while piece := await asyncio.to_thread(file.read, _PIECE):
                yield piece
        return
    if storage_backend() == 'local' and not supabase_write_key():
        raise FileNotFoundError(storage_path)
    address = await asyncio.to_thread(_private_address, storage_path)
    try:
        async with httpx.AsyncClient(timeout=30) as client, client.stream('GET', address) as answer:
            if answer.status_code in {400, 404}:
                raise FileNotFoundError(storage_path)
            if answer.status_code != 200:
                raise StorageError('Supabase Storage did not answer.')
            async for piece in answer.aiter_bytes(_PIECE):
                yield piece
    except httpx.HTTPError:
        raise StorageError('Supabase Storage did not answer.') from None


def delete_pdf(storage_path: str) -> None:
    if not storage_path:
        return

    path = Path(storage_path)
    if path.exists():
        path.unlink(missing_ok=True)

    if not storage_path.startswith('documents/'):
        return

    if not _use_supabase_storage() and not supabase_write_key():
        return

    try:
        _bucket().remove([storage_path])
    except StorageError:
        if _use_supabase_storage():
            raise
    except Exception as exc:
        if _use_supabase_storage():
            raise StorageError(f'Failed to delete from Supabase Storage: {exc}') from exc
        logger.warning('Supabase delete failed (%s)', exc)


def supabase_project_ref() -> str | None:
    url = os.environ.get('SUPABASE_URL', '').strip()
    if not url:
        return os.environ.get('SUPABASE_PROJECT_REF', '').strip() or None
    explicit = os.environ.get('SUPABASE_PROJECT_REF', '').strip()
    if explicit:
        return explicit
    host = url.replace('https://', '').replace('http://', '').split('/')[0]
    ref = host.split('.')[0] if host else ''
    return ref or None


def supabase_dashboard_urls() -> dict[str, str | None]:
    ref = supabase_project_ref()
    if not ref:
        return {'tableEditorUrl': None, 'storageUrl': None}
    bucket = _bucket_name()
    return {
        'tableEditorUrl': f'https://supabase.com/dashboard/project/{ref}/editor',
        'storageUrl': f'https://supabase.com/dashboard/project/{ref}/storage/buckets/{bucket}',
    }
