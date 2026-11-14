"""Which answer models a person may use.

    guests : free models only (Gemini's free tier, or a local Ollama server)
    admin  : everything, with DeepSeek as the default when its key is set

Settings (all optional):
    GUEST_LLM_PROVIDER   default for guests (default: gemini)
    ADMIN_LLM_PROVIDER   default for the admin (default: deepseek if configured, else gemini)
    OLLAMA_BASE_URL      e.g. http://localhost:11434/v1. Enables the 'ollama' choice.
    OLLAMA_MODEL         model name served by Ollama (default: llama3.1)

A deployed backend cannot reach Ollama on your laptop. Point OLLAMA_BASE_URL at a
machine the backend can reach, or leave it unset.
"""

from __future__ import annotations

import os

from config import deepseek_api_key, gemini_api_key

FREE_PROVIDERS = ('gemini', 'ollama')
ALL_PROVIDERS = ('gemini', 'ollama', 'deepseek')


class ProviderNotAllowed(PermissionError):
    """The person asked for a model they may not use."""


def ollama_base_url() -> str:
    return os.environ.get('OLLAMA_BASE_URL', '').strip()


def is_configured(provider: str) -> bool:
    if provider == 'gemini':
        return bool(gemini_api_key())
    if provider == 'deepseek':
        return bool(deepseek_api_key())
    if provider == 'ollama':
        return bool(ollama_base_url())
    return False


def allowed_providers(is_admin: bool) -> list[str]:
    """Providers this person may pick right now: permitted and configured."""
    pool = ALL_PROVIDERS if is_admin else FREE_PROVIDERS
    return [provider for provider in pool if is_configured(provider)]


def default_provider(is_admin: bool) -> str:
    if is_admin:
        wanted = os.environ.get('ADMIN_LLM_PROVIDER', '').strip().lower()
        if wanted in ALL_PROVIDERS:
            return wanted
        return 'deepseek' if is_configured('deepseek') else 'gemini'
    wanted = os.environ.get('GUEST_LLM_PROVIDER', '').strip().lower()
    return wanted if wanted in FREE_PROVIDERS else 'gemini'


def choose_provider(is_admin: bool, requested: str | None) -> str:
    """The provider for one request. Raises ProviderNotAllowed for a guest asking for a paid model."""
    if not requested or requested == 'default':
        return default_provider(is_admin)
    requested = requested.lower()
    permitted = ALL_PROVIDERS if is_admin else FREE_PROVIDERS
    if requested not in permitted:
        raise ProviderNotAllowed(f'The {requested!r} model is not available to your account.')
    return requested
