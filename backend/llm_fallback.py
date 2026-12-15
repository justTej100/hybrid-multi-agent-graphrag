from __future__ import annotations

"""What happens when a model fails: try the next one, or stop and say why.

The next one is tried when the provider is busy, out of quota, too slow or
down. A refused request is a mistake to fix, so it stops there and is logged.
So is a refused key, unless the same model has another free key.

Free keys for the same model take turns, one call each. Paid keys do not: a paid
backup is only used when the ones before it fail.

There can be any number of keys. They help against a quota, not against an outage,
so when a service is down only two of its keys are tried.
"""

import logging
import random
import threading
import time
from collections import Counter
from itertools import count, groupby

from ingestion.errors import describe, is_outage, status_code
from llm_providers import NEEDS_STRUCTURED, NEEDS_TOOLS, Choice

logger = logging.getLogger(__name__)

COOLDOWN_SECONDS = 60
REFUSED_KEY_SECONDS = 3600  # a refused key does not mend itself
# How long to wait for a model when there is another one behind it.
HURRY_SECONDS = 45
TRIES_WHEN_DOWN = 2  # keys of one model to try when the service itself is down

_resting: dict[tuple[str, int, str], float] = {}
# When each key last had its turn, as a running number.
_turns = count(1)
_last_turn: dict[tuple[str, int, str], int] = {}
_turn_lock = threading.Lock()  # pages are read in several threads


class ModelError(Exception):
    """A model could not do its job. `str()` is safe for anyone, `detail` is for the admin. Neither quotes the provider."""

    def __init__(self, message: str, status_code: int, detail: str):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


class NoStructuredAnswer(Exception):
    """The model answered, but not in the form it was asked for."""


def _id(choice: Choice) -> tuple[str, int, str]:
    return choice.provider.name, choice.key.number, choice.model


def in_order(choices: list[Choice]) -> list[Choice]:
    """The order for one call: as configured, with free keys for the same model taking turns, and
    with models that failed a moment ago moved to the end."""
    now = time.monotonic()
    with _turn_lock:
        turns: list[Choice] = []
        for (_, _, free), keys in groupby(choices, key=lambda choice: (choice.provider.name, choice.model, choice.key.free)):
            # Keys that had no turn yet come in any order: the server restarts often, and
            # always starting with the first key would wear that one out.
            turns += sorted(keys, key=lambda choice: (_last_turn.get(_id(choice), 0), random.random())) if free else keys
        order = sorted(turns, key=lambda choice: _resting.get(_id(choice), 0) > now)
        if order:
            _last_turn[_id(order[0])] = next(_turns)
    return order


def forget_failures() -> None:
    """Forget failures and whose turn it is (tests)."""
    _resting.clear()
    _last_turn.clear()


def _status(exc: BaseException | None) -> int | None:
    """The HTTP status, also when a library wrapped the error in its own."""
    while exc is not None:
        if code := status_code(exc):
            return code
        exc = exc.__cause__
    return None


def _temporary(exc: BaseException) -> bool:
    code = _status(exc)
    if code is not None:
        return code in (402, 408, 429) or code >= 500
    while exc is not None:
        if is_outage(exc):
            return True
        exc = exc.__cause__
    return False


def _key_refused(exc: BaseException | None) -> bool:
    if _status(exc) in (401, 403):
        return True
    while exc is not None:
        if any(sign in str(exc) for sign in ('API_KEY_INVALID', 'API key not valid')):  # Gemini says 400
            return True
        exc = exc.__cause__
    return False


class Attempts:
    """The models to try for one call, in order: `for choice, more in attempts`. Tell it about each failure."""

    def __init__(self, role: str, choices: list[Choice]):
        self.role = role
        self._left = in_order(choices)
        self._down: Counter = Counter()

    def __iter__(self):
        while self._left:
            choice = self._left.pop(0)
            yield choice, bool(self._left)

    def failed(self, choice: Choice, exc: Exception) -> bool:
        """Log the failure. True when the next model should be tried."""
        code = _status(exc)
        what = f'{type(exc).__name__} ({code})' if code else describe(exc)

        def same_model(other: Choice) -> bool:
            return (other.provider.name, other.model) == (choice.provider.name, choice.model)

        if choice.key.free and _key_refused(exc):
            spare = [other for other in self._left if same_model(other) and other.key.free]
            if spare:
                _resting[_id(choice)] = time.monotonic() + REFUSED_KEY_SECONDS
                logger.error('%s agent: %s refused its key (%s). Trying the next free key.', self.role, choice.label, what)
                self._left = spare + [other for other in self._left if other not in spare]
                return True
        if not _temporary(exc):
            logger.error('%s agent: %s refused or misread the request, no other model tried: %s', self.role, choice.label, what)
            return False
        _resting[_id(choice)] = time.monotonic() + COOLDOWN_SECONDS
        if code not in (402, 429):
            self._down[choice.provider.name, choice.model] += 1
            if self._down[choice.provider.name, choice.model] >= TRIES_WHEN_DOWN:
                self._left = [other for other in self._left if not same_model(other)]
        more = bool(self._left)
        logger.warning(
            '%s agent: %s failed: %s. %s', self.role, choice.label, what, 'Trying the next model.' if more else 'No model left.'
        )
        return more


def explain(role: str, choice: Choice, exc: Exception) -> ModelError:
    code = _status(exc)
    who = f'{choice.label} (used by the {role} agent)'
    if code in (402, 429):
        return ModelError('The answer model has reached its limit. Try again later.', 429, f'{who} is out of quota or credit.')
    if _temporary(exc):
        return ModelError('The answer model is not answering right now. Try again in a minute.', 503, f'{who} is not answering.')
    if _key_refused(exc):
        return ModelError('The answer model is not set up correctly.', 502, f'{who} refused its key.')
    needs = 'tool calls' if role in NEEDS_TOOLS else 'structured output' if role in NEEDS_STRUCTURED else ''
    hint = f' This agent needs a model that supports {needs}.' if needs else ''
    did = 'did not answer in the form it was asked for' if isinstance(exc, NoStructuredAnswer) else 'refused the request'
    return ModelError('The answer model could not handle this request.', 502, f'{who} {did}{f" ({code})" if code else ""}.{hint}')
