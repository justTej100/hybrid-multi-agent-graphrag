from __future__ import annotations

"""What a failed call to Cloudflare, DeepSeek or storage means, in words that are safe to log.

GitHub Actions logs are public, and exception messages can quote the request:
book text, addresses, keys. So nothing here ever repeats an exception's message.
Only its type and status code get out.
"""


class ServiceBlocked(Exception):
    """A service will not take more work now: a limit, no credit, a bad key. Trying other pages will not help."""

    def __init__(self, service: str, reason: str, *, daily: bool = False):
        super().__init__(f'{service}: {reason}')
        self.daily = daily  # nothing will change before the next day (UTC)
        self.service = service
        self.reason = reason


_REASONS = {
    401: 'the API key was refused',
    402: 'the account has no credit left',
    403: 'the API key was refused',
    429: 'the rate limit or daily quota was reached',
}
_NETWORK = {'TransportError', 'TimeoutException', 'APIConnectionError', 'PoolTimeout', 'OperationalError'}


def status_code(exc: BaseException) -> int | None:
    """The HTTP status carried by an OpenAI, Cloudflare, Gemini, Supabase or httpx error, if any."""
    for name in ('status_code', 'code', 'status'):
        value = getattr(exc, name, None)
        if isinstance(value, int) and 100 <= value < 600:
            return value
        if isinstance(value, str) and value.isdigit() and 100 <= int(value) < 600:
            return int(value)
    return None


def describe(exc: BaseException) -> str:
    """The error's type and status code, and nothing else."""
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    if isinstance(exc, ServiceBlocked):
        return str(exc)
    code = status_code(exc)
    return f'{type(exc).__name__} ({code})' if code else type(exc).__name__


def as_blocked(service: str, exc: BaseException) -> ServiceBlocked | None:
    """ServiceBlocked when every other page would fail the same way, else None."""
    if isinstance(exc, ServiceBlocked):
        return exc
    code = status_code(exc)
    if code in _REASONS:
        return ServiceBlocked(service, _REASONS[code])
    if code == 400 and 'API_KEY_INVALID' in str(exc):  # how Gemini reports a bad key
        return ServiceBlocked(service, _REASONS[401])
    return None


def is_outage(exc: BaseException) -> bool:
    """True for failures that say more about the service or the network than about this page."""
    code = status_code(exc)
    if code is not None:
        return code >= 500
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    return any(cls.__name__ in _NETWORK for cls in type(exc).__mro__)
