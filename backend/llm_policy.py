"""Which answer models a person may use.

    signed-in guests : free models only (Gemini, plus any key marked free)
    admin            : everything with a key, DeepSeek first when its key is set

A guest's request never reaches a paid model, not even as a backup, unless
GUESTS_MAY_USE_PAID_MODELS=yes.

Settings (optional):
    ADMIN_LLM_PROVIDER   default for the admin (default: deepseek if configured, else gemini)
"""

from __future__ import annotations

import os

from llm_providers import (
    AGENTS,
    DEEPSEEK,
    GEMINI,
    GRAPH,
    Choice,
    Provider,
    guests_may_use_paid,
    listed,
    providers,
    why_not,
    with_keys,
)


class ProviderNotAllowed(PermissionError):
    """The person asked for a model they may not use."""


def _may_pick(provider: Provider, is_admin: bool) -> bool:
    return any(is_admin or key.free for key in provider.keys)


def allowed_providers(is_admin: bool) -> list[str]:
    """Providers this person may pick right now: permitted and configured."""
    return [name for name, provider in providers().items() if _may_pick(provider, is_admin)]


def default_provider(is_admin: bool) -> str:
    allowed = allowed_providers(is_admin)
    wanted = [os.environ.get('ADMIN_LLM_PROVIDER', '').strip().lower(), DEEPSEEK] if is_admin else []
    return next((name for name in [*wanted, GEMINI, *allowed] if name in allowed), GEMINI)


def choose_provider(is_admin: bool, requested: str | None) -> str | None:
    """The provider this person picked, or None to use the defaults. Raises ProviderNotAllowed."""
    if not requested or requested == 'default':
        return None
    requested = requested.lower()
    if requested not in allowed_providers(is_admin):
        raise ProviderNotAllowed(f'The {requested!r} model is not available to your account.')
    return requested


def models_for(role: str, *, is_admin: bool, picked: str | None = None) -> list[Choice]:
    """The models an agent may use for this person, in the order to try them."""
    known = providers()

    def usable(choices: list[Choice]) -> list[Choice]:
        return [
            choice
            for choice in choices
            if (is_admin or choice.key.free or guests_may_use_paid()) and not why_not(choice.provider, role)
        ]

    first = usable(with_keys(known[picked])) if picked in known else []
    then = usable(listed(role))
    choices = first + [choice for choice in then if choice not in first]
    # The usual model, or a built-in one if the usual one cannot do this agent's job.
    for name in (default_provider(is_admin), GEMINI, DEEPSEEK):
        choices = choices or usable(with_keys(known[name]))
    return choices


def graph_models() -> list[Choice]:
    """The models that read pages for the concept graph. Only the admin's uploads get there."""
    return listed(GRAPH) or with_keys(providers()[DEEPSEEK])


def overview() -> dict:
    """Which model each agent uses, for the admin. Says whether a key is set, never what it is."""

    def labels(choices: list[Choice]) -> list[str]:
        return [choice.label for choice in choices]

    return {
        'providers': [
            {
                'name': provider.name,
                'model': provider.model,
                'key_set': bool(provider.keys),
                'keys': len(provider.keys),
                'free': [key.free for key in provider.keys],
            }
            for provider in providers().values()
        ],
        'agents': [
            {
                'agent': role,
                'admin': labels(models_for(role, is_admin=True)),
                'guests': labels(models_for(role, is_admin=False)),
            }
            for role in AGENTS
        ]
        + [{'agent': GRAPH, 'admin': labels(graph_models()), 'guests': []}],
    }
