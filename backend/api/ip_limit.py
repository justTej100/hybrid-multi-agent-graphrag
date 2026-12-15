from __future__ import annotations

"""Per-visitor limit for the public graph pages, kept in memory.

One API instance runs, so memory is enough. The table is bounded: past
MAX_VISITORS the visitor seen longest ago is forgotten.

Whose address counts? In production a request travels
browser -> Cloudflare Worker -> Render -> this app, so the socket address is
always Render's proxy. The Worker sends the visitor's address in
X-OpenBook-Client-IP together with a secret only it and this app know
(PROXY_SECRET). Without the right secret the header is ignored, because anyone
can call Render directly with any header they like, X-Forwarded-For included.
Requests that skip the Worker therefore share one allowance per socket address.

The limitation: if PROXY_SECRET is not set on both sides, every visitor looks
like the same address and shares one allowance.
"""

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
    """Requests one visitor may make per minute (GRAPH_RATE_LIMIT_PER_MINUTE, 0 turns the limit off)."""
    try:
        return max(0, int(os.environ.get('GRAPH_RATE_LIMIT_PER_MINUTE', '60').strip()))
    except ValueError:
        return 60


def _group(address: str) -> str | None:
    """The address to count. IPv6 is grouped by /64, since one home gets a whole /64 to itself."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return None
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f'{ip}/64', strict=False))
    return str(ip)


def visitor_key(request: Request) -> str:
    """Who to count this request against. See the module docstring for what is trusted and why."""
    secret = os.environ.get('PROXY_SECRET', '').strip()
    given = request.headers.get(PROXY_SECRET_HEADER, '')
    if secret and hmac.compare_digest(given.encode(), secret.encode()):
        visitor = _group(request.headers.get(CLIENT_IP_HEADER, ''))
        if visitor:
            return f'visitor:{visitor}'
    host = request.client.host if request.client else ''
    return f'direct:{_group(host) or host or "unknown"}'


class SlidingWindow:
    """Counts hits per key over the last minute, for at most `max_keys` keys."""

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
        """Record a request. Returns 0 when allowed, else the seconds to wait. Refused requests are not counted."""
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


def reset_ip_limits() -> None:
    """Forget every visitor (tests)."""
    _window.clear()


async def limit_public_graph(request: Request) -> None:
    """Route dependency: 429 once a visitor passes the limit."""
    limit = limit_per_minute()
    if not limit:
        return
    wait = _window.hit(visitor_key(request), limit)
    if wait:
        raise HTTPException(
            status_code=429,
            detail=f'Too many requests. Try again in {wait} seconds.',
            headers={'Retry-After': str(wait)},
        )
