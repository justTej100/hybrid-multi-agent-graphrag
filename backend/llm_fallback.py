from __future__ import annotations

"""What happens when a model fails: try the next one, or stop and say why.

The next one is tried when the provider is busy, out of quota, too slow or
down. A refused key or a refused request is a mistake to fix, so it stops there
and is logged.

Free keys for the same model take turns, one call each. Paid keys do not: a paid
backup is only used when the ones before it fail.
"""

import logging
import threading
import time
from itertools import count, groupby

from ingestion.errors import describe, is_outage, status_code
from llm_providers import NEEDS_STRUCTURED, NEEDS_TOOLS, Choice

logger = logging.getLogger(__name__)

COOLDOWN_SECONDS = 60
# How long to wait for a model when there is another one behind it.
HURRY_SECONDS = 45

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
            turns += sorted(keys, key=lambda choice: _last_turn.get(_id(choice), 0)) if free else keys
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


def move_on(role: str, choice: Choice, exc: Exception, more: bool) -> bool:
    """Log the failure. True when the next model should be tried."""
    code = _status(exc)
    what = f'{type(exc).__name__} ({code})' if code else describe(exc)
    if not _temporary(exc):
        logger.error('%s agent: %s refused or misread the request, no other model tried: %s', role, choice.label, what)
        return False
    _resting[_id(choice)] = time.monotonic() + COOLDOWN_SECONDS
    logger.warning('%s agent: %s failed: %s. %s', role, choice.label, what, 'Trying the next model.' if more else 'No model left.')
    return more


def explain(role: str, choice: Choice, exc: Exception) -> ModelError:
    code = _status(exc)
    who = f'{choice.label} (used by the {role} agent)'
    if code in (402, 429):
        return ModelError('The answer model has reached its limit. Try again later.', 429, f'{who} is out of quota or credit.')
    if _temporary(exc):
        return ModelError('The answer model is not answering right now. Try again in a minute.', 503, f'{who} is not answering.')
    if code in (401, 403):
        return ModelError('The answer model is not set up correctly.', 502, f'{who} refused its key.')
    needs = 'tool calls' if role in NEEDS_TOOLS else 'structured output' if role in NEEDS_STRUCTURED else ''
    hint = f' This agent needs a model that supports {needs}.' if needs else ''
    did = 'did not answer in the form it was asked for' if isinstance(exc, NoStructuredAnswer) else 'refused the request'
    return ModelError('The answer model could not handle this request.', 502, f'{who} {did}{f" ({code})" if code else ""}.{hint}')
