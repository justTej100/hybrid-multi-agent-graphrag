from __future__ import annotations

import logging
import os

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders

import config
from api.ip_limit import came_through_worker, limit_all_requests
from storage import MAX_PDF_BYTES, storage_backend

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 512 * 1024
_READING = {'GET', 'HEAD', 'OPTIONS'}

HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'Content-Security-Policy': "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
}


def _body_limit(request: Request) -> int:
    if request.method == 'POST' and request.url.path == '/documents' and storage_backend() == 'local':
        return MAX_PDF_BYTES + 1024 * 1024
    return MAX_BODY_BYTES


def _too_large() -> HTTPException:
    return HTTPException(status_code=413, detail='This request is too large.')


def _check(request: Request) -> None:
    if request.url.path != '/health':
        if config.is_production() and os.environ.get('PROXY_SECRET', '').strip() and not came_through_worker(request):
            raise HTTPException(status_code=403, detail='Open the site at its own address. This one only answers the site.')
        limit_all_requests(request)
    if request.method not in _READING:
        site = request.headers.get('sec-fetch-site', 'same-origin')
        if site not in {'same-origin', 'none'} and request.headers.get('origin') not in config.cors_origins():
            raise HTTPException(status_code=403, detail='This request came from another site.')
        length = request.headers.get('content-length', '')
        if length.isdigit() and int(length) > _body_limit(request):
            raise _too_large()


class Guard:
    def __init__(self, app):
        self.app = app
        if config.is_production() and not os.environ.get('PROXY_SECRET', '').strip():
            logger.warning('PROXY_SECRET is not set: anyone can call this API around the site, and all visitors share one limit.')

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        request = Request(scope)
        try:
            _check(request)
        except HTTPException as exc:
            answer = JSONResponse({'detail': exc.detail}, exc.status_code, exc.headers)
            return await answer(scope, receive, send_with_headers)

        limit, read = _body_limit(request), 0

        async def receive_limited():
            nonlocal read
            message = await receive()
            read += len(message.get('body', b''))
            if read > limit:
                raise _too_large()
            return message

        await self.app(scope, receive_limited, send_with_headers)
