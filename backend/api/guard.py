from __future__ import annotations

"""Checks made on every request before any route sees it, and headers added to every answer.

  1. In production only the Cloudflare Worker may call the API. It proves itself with PROXY_SECRET.
  2. Other websites cannot make a visitor's browser change anything.
  3. Each visitor has a limit on requests, and a lower one on sign-ins.
  4. A body over the limit is refused before it is read into memory.

/health skips the first and third: Render calls it directly.
"""

import logging
import os

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders

import config
from api.ip_limit import came_through_worker, limit_all_requests
from storage import MAX_PDF_BYTES, storage_backend

logger = logging.getLogger(__name__)

# Room for the longest list of pages or deck of cards. Questions have their own, lower limit.
MAX_BODY_BYTES = 512 * 1024
_READING = {'GET', 'HEAD', 'OPTIONS'}

HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    # The site's own, stricter policy is in frontend/public/_headers. This one also suits a site served from here.
    'Content-Security-Policy': "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
}


def _body_limit(request: Request) -> int:
    # PDFs only pass through the API with local storage. In production the browser sends them to Supabase.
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
        # Browsers write this header themselves; a page cannot change it. Other programs do not send it.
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
            # Content-Length can be missing, so the bytes are counted as well.
            nonlocal read
            message = await receive()
            read += len(message.get('body', b''))
            if read > limit:
                raise _too_large()
            return message

        await self.app(scope, receive_limited, send_with_headers)
