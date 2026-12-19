from __future__ import annotations

import hmac
import ipaddress
import math
import os
import time
from collections import OrderedDict, deque

from fastapi import HTTPException, Request

CLIENT_IP_HEADER = 'x-openbook-client-ip'
PROXY_SECRET_HEADER = 'x-openbook-proxy-secret'
WINDOW_SECONDS = 60.0
MAX_VISITORS = 10_000


def limit_per_minute() -> int:
    return _limit('GRAPH_RATE_LIMIT_PER_MINUTE', 60)


def _limit(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, '').strip() or default))
    except ValueError:
        return default


def _group(address: str) -> str | None:
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return None
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f'{ip}/64', strict=False))
    return str(ip)


def came_through_worker(request: Request) -> bool:
    secret = os.environ.get('PROXY_SECRET', '').strip()
    given = request.headers.get(PROXY_SECRET_HEADER, '')
    return bool(secret) and hmac.compare_digest(given.encode(), secret.encode())


def visitor_key(request: Request) -> str:
    if came_through_worker(request):
        visitor = _group(request.headers.get(CLIENT_IP_HEADER, ''))
        if visitor:
            return f'visitor:{visitor}'
    host = request.client.host if request.client else ''
    return f'direct:{_group(host) or host or "unknown"}'


class SlidingWindow:
    def __init__(self, max_keys: int = MAX_VISITORS, window: float = WINDOW_SECONDS, clock=time.monotonic):
        self.max_keys = max_keys
        self.window = window
        self.clock = clock
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._hits)

    def clear(self) -> None:
        self._hits.clear()

    def hit(self, key: str, limit: int) -> int:
        now = self.clock()
        hits = self._hits.setdefault(key, deque())
        self._hits.move_to_end(key)
        while len(self._hits) > self.max_keys:
            self._hits.popitem(last=False)
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, math.ceil(hits[0] + self.window - now))
        hits.append(now)
        return 0


_window = SlidingWindow()
_requests = SlidingWindow()
_sign_ins = SlidingWindow()
_emails = SlidingWindow(window=60 * 60)
_all_emails = SlidingWindow(window=24 * 60 * 60)
_books = SlidingWindow(window=60 * 60)
_all_books = SlidingWindow(window=24 * 60 * 60)

SIGN_INS_PER_MINUTE = 30
EMAILS_PER_HOUR = 5
BOOKS_PER_HOUR = 10
BOOKS_PER_DAY = 100
EMAILS_PER_DAY = 100


def reset_ip_limits() -> None:
    for window in (_window, _requests, _sign_ins, _emails, _all_emails, _books, _all_books):
        window.clear()


def _refuse_over(window: SlidingWindow, key: str, limit: int) -> None:
    wait = window.hit(key, limit) if limit else 0
    if wait:
        raise HTTPException(
            status_code=429,
            detail=f'Too many requests. Try again in {wait} seconds.',
            headers={'Retry-After': str(wait)},
        )


def limit_all_requests(request: Request) -> None:
    key = visitor_key(request)
    _refuse_over(_requests, key, _limit('API_RATE_LIMIT_PER_MINUTE', 300))
    if request.url.path.startswith('/auth/'):
        _refuse_over(_sign_ins, key, SIGN_INS_PER_MINUTE)


def may_email(email: str) -> bool:
    return not _emails.hit(email.strip().lower(), EMAILS_PER_HOUR) and not _all_emails.hit('all', EMAILS_PER_DAY)


def may_download(email: str) -> bool:
    return not _books.hit(email.strip().lower(), BOOKS_PER_HOUR) and not _all_books.hit('all', BOOKS_PER_DAY)


async def limit_public_graph(request: Request) -> None:
    _refuse_over(_window, visitor_key(request), limit_per_minute())
