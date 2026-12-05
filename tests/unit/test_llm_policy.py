from __future__ import annotations

import pytest

from llm_policy import ProviderNotAllowed, allowed_providers, choose_provider, default_provider


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'DEEPSEEK_API_KEY', 'ADMIN_LLM_PROVIDER'):
        monkeypatch.delenv(name, raising=False)


def test_guests_only_ever_see_gemini(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    assert allowed_providers(is_admin=False) == ['gemini']
    assert allowed_providers(is_admin=True) == ['gemini', 'deepseek']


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


def test_the_admin_default_never_names_an_unconfigured_model(monkeypatch) -> None:
    monkeypatch.setenv('ADMIN_LLM_PROVIDER', 'deepseek')
    assert default_provider(True) == 'gemini'


def test_a_guest_cannot_pick_deepseek_but_the_admin_can(monkeypatch) -> None:
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    with pytest.raises(ProviderNotAllowed):
        choose_provider(False, 'deepseek')
    assert choose_provider(True, 'deepseek') == 'deepseek'
    assert choose_provider(False, None) is None and choose_provider(False, 'default') is None  # nothing picked
    assert default_provider(False) == 'gemini'


def test_ollama_is_no_longer_a_choice() -> None:
    with pytest.raises(ProviderNotAllowed):
        choose_provider(False, 'ollama')
    with pytest.raises(ProviderNotAllowed):
        choose_provider(True, 'ollama')


def test_asking_for_deepseek_without_its_key_is_refused() -> None:
    with pytest.raises(ProviderNotAllowed):
        choose_provider(True, 'deepseek')
