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
    pass


def _may_pick(provider: Provider, is_admin: bool) -> bool:
    return any(is_admin or key.free for key in provider.keys)


def allowed_providers(is_admin: bool) -> list[str]:
    return [name for name, provider in providers().items() if _may_pick(provider, is_admin)]


def default_provider(is_admin: bool) -> str:
    allowed = allowed_providers(is_admin)
    wanted = [os.environ.get('ADMIN_LLM_PROVIDER', '').strip().lower(), DEEPSEEK] if is_admin else []
    return next((name for name in [*wanted, GEMINI, *allowed] if name in allowed), GEMINI)


def choose_provider(is_admin: bool, requested: str | None) -> str | None:
    if not requested or requested == 'default':
        return None
    requested = requested.lower()
    if requested not in allowed_providers(is_admin):
        raise ProviderNotAllowed(f'The {requested!r} model is not available to your account.')
    return requested


def models_for(role: str, *, is_admin: bool, picked: str | None = None) -> list[Choice]:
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
    for name in (default_provider(is_admin), GEMINI, DEEPSEEK):
        choices = choices or usable(with_keys(known[name]))
    return choices


def graph_models() -> list[Choice]:
    return listed(GRAPH) or with_keys(providers()[DEEPSEEK])


def overview() -> dict:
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
