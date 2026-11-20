"""Which answer models a person may use.

    signed-in guests : Gemini only (its free tier)
    admin            : Gemini or DeepSeek, with DeepSeek as the default when its key is set

Settings (optional):
    ADMIN_LLM_PROVIDER   default for the admin (default: deepseek if configured, else gemini)
"""

from __future__ import annotations

import os

from config import deepseek_api_key, gemini_api_key

FREE_PROVIDERS = ('gemini',)
ALL_PROVIDERS = ('gemini', 'deepseek')


class ProviderNotAllowed(PermissionError):
    """The person asked for a model they may not use."""


def is_configured(provider: str) -> bool:
    if provider == 'gemini':
        return bool(gemini_api_key())
    if provider == 'deepseek':
        return bool(deepseek_api_key())
    return False


def allowed_providers(is_admin: bool) -> list[str]:
    """Providers this person may pick right now: permitted and configured."""
    pool = ALL_PROVIDERS if is_admin else FREE_PROVIDERS
    return [provider for provider in pool if is_configured(provider)]


def default_provider(is_admin: bool) -> str:
    if not is_admin:
        return 'gemini'
    wanted = os.environ.get('ADMIN_LLM_PROVIDER', '').strip().lower()
    if wanted in ALL_PROVIDERS and is_configured(wanted):
        return wanted
    return 'deepseek' if is_configured('deepseek') else 'gemini'


def choose_provider(is_admin: bool, requested: str | None) -> str:
    """The provider for one request. Raises ProviderNotAllowed for a guest asking for DeepSeek,
    or for anyone asking for a model whose key is not set."""
    if not requested or requested == 'default':
        return default_provider(is_admin)
    requested = requested.lower()
    permitted = ALL_PROVIDERS if is_admin else FREE_PROVIDERS
    if requested not in permitted:
        raise ProviderNotAllowed(f'The {requested!r} model is not available to your account.')
    if requested == 'deepseek' and not is_configured('deepseek'):
        raise ProviderNotAllowed('DeepSeek is not configured on this server.')
    return requested
