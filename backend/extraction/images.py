from __future__ import annotations

import logging
import os

import storage

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 2 * 1024 * 1024
_bucket_checked = False


def _bucket():
    name = os.environ.get('SUPABASE_FIGURES_BUCKET', '').strip() or 'openbook-figures'
    client = storage._client().storage
    global _bucket_checked
    if not _bucket_checked:
        storage.ensure_private_bucket(client, name, MAX_IMAGE_BYTES, 'image/webp')
        _bucket_checked = True
    return client.from_(name)


def _folder():
    return storage.LOCAL_UPLOAD_DIR / 'figures'


def save_images(images: dict[str, bytes]) -> None:
    if storage.storage_backend() == 'local':
        for path, data in images.items():
            target = _folder() / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return
    bucket = _bucket() if images else None
    for path, data in images.items():
        bucket.upload(path, data, {'content-type': 'image/webp', 'upsert': 'true'})


def load_image(path: str) -> bytes:
    if storage.storage_backend() == 'local':
        return (_folder() / path).read_bytes()
    return _bucket().download(path)


def delete_images(paths: list[str]) -> None:
    if not paths:
        return
    try:
        if storage.storage_backend() == 'local':
            for path in paths:
                (_folder() / path).unlink(missing_ok=True)
        else:
            _bucket().remove(paths)
    except Exception as exc:
        logger.warning('Some figure files could not be deleted (%s)', type(exc).__name__)


def delete_book_images(document_id: str) -> None:
    try:
        if storage.storage_backend() == 'local':
            folder = _folder() / document_id
            for file in folder.glob('*.webp'):
                file.unlink(missing_ok=True)
            if folder.is_dir():
                folder.rmdir()
            return
        bucket = _bucket()
        while names := [item['name'] for item in bucket.list(document_id, {'limit': 100})]:
            if not bucket.remove([f'{document_id}/{name}' for name in names]):
                break
    except Exception as exc:
        logger.warning('The figure files of a deleted book could not be removed (%s)', type(exc).__name__)
