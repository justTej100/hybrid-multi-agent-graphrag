from __future__ import annotations

class ServiceBlocked(Exception):
    def __init__(self, service: str, reason: str, *, daily: bool = False):
        super().__init__(f'{service}: {reason}')
        self.daily = daily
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
    for name in ('status_code', 'code', 'status'):
        value = getattr(exc, name, None)
        if isinstance(value, int) and 100 <= value < 600:
            return value
        if isinstance(value, str) and value.isdigit() and 100 <= int(value) < 600:
            return int(value)
    return None


def describe(exc: BaseException) -> str:
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    if isinstance(exc, ServiceBlocked):
        return str(exc)
    code = status_code(exc)
    return f'{type(exc).__name__} ({code})' if code else type(exc).__name__


def as_blocked(service: str, exc: BaseException) -> ServiceBlocked | None:
    if isinstance(exc, ServiceBlocked):
        return exc
    code = status_code(exc)
    if code in _REASONS:
        return ServiceBlocked(service, _REASONS[code])
    if code == 400 and 'API_KEY_INVALID' in str(exc):
        return ServiceBlocked(service, _REASONS[401])
    return None


def is_outage(exc: BaseException) -> bool:
    code = status_code(exc)
    if code is not None:
        return code >= 500
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    return any(cls.__name__ in _NETWORK for cls in type(exc).__mro__)
