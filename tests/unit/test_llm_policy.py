from __future__ import annotations

import pytest

from llm_policy import ProviderNotAllowed, allowed_providers, choose_provider, default_provider


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'DEEPSEEK_API_KEY', 'OLLAMA_BASE_URL', 'GUEST_LLM_PROVIDER', 'ADMIN_LLM_PROVIDER'):
        monkeypatch.delenv(name, raising=False)


def test_guests_only_ever_see_free_models(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    monkeypatch.setenv('OLLAMA_BASE_URL', 'http://box:11434/v1')
    assert allowed_providers(is_admin=False) == ['gemini', 'ollama']
    assert allowed_providers(is_admin=True) == ['gemini', 'ollama', 'deepseek']


def test_unconfigured_providers_are_not_offered(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    assert allowed_providers(is_admin=True) == ['gemini']


def test_defaults_follow_the_account_type(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    assert default_provider(False) == 'gemini'
    assert default_provider(True) == 'gemini'  # no DeepSeek key yet
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    assert default_provider(True) == 'deepseek'
    assert default_provider(False) == 'gemini'
    monkeypatch.setenv('ADMIN_LLM_PROVIDER', 'gemini')
    assert default_provider(True) == 'gemini'


def test_a_guest_cannot_pick_deepseek_but_the_admin_can() -> None:
    with pytest.raises(ProviderNotAllowed):
        choose_provider(False, 'deepseek')
    assert choose_provider(True, 'deepseek') == 'deepseek'
    assert choose_provider(False, 'ollama') == 'ollama'
    assert choose_provider(False, None) == 'gemini'
    assert choose_provider(False, 'default') == 'gemini'


def test_a_nonsense_guest_default_falls_back_to_gemini(monkeypatch) -> None:
    monkeypatch.setenv('GUEST_LLM_PROVIDER', 'deepseek')
    assert default_provider(False) == 'gemini'
