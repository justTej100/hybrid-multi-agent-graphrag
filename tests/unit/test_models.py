"""The model names in use, and that DeepSeek's thinking mode stays off."""

from __future__ import annotations

import pytest

import config

# Names the providers have retired. They must not come back as defaults.
RETIRED = {'deepseek-chat', 'deepseek-reasoner', 'gemini-2.5-flash', 'gemini-2.0-flash'}


def test_defaults_are_current_and_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv('GEMINI_MODEL', raising=False)
    monkeypatch.delenv('DEEPSEEK_MODEL', raising=False)
    assert config.chat_model() == 'gemini-3.5-flash-lite'
    assert config.deepseek_model() == 'deepseek-flash'
    assert not {config.chat_model(), config.deepseek_model()} & RETIRED
    monkeypatch.setenv('GEMINI_MODEL', 'gemini-x')
    monkeypatch.setenv('DEEPSEEK_MODEL', 'deepseek-x')
    assert (config.chat_model(), config.deepseek_model()) == ('gemini-x', 'deepseek-x')


def test_answers_from_deepseek_use_the_shared_model_without_thinking(monkeypatch: pytest.MonkeyPatch) -> None:
    from agents.LangGraphPipeline import get_llm
    from agents.models import open_client

    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-key')
    monkeypatch.delenv('DEEPSEEK_MODEL', raising=False)
    (choice,) = get_llm('deepseek').choices
    llm = open_client(choice)
    assert llm.model_name == 'deepseek-flash'
    assert llm.extra_body == {'thinking': {'type': 'disabled'}}


def test_graph_extraction_uses_the_shared_model_without_thinking(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from ingestion.extractor import GraphExtractor
    from llm_policy import graph_models

    monkeypatch.setenv('DEEPSEEK_API_KEY', 'test-key')
    monkeypatch.delenv('DEEPSEEK_MODEL', raising=False)
    seen: dict = {}

    def create(**kwargs):
        seen.update(kwargs)
        message = SimpleNamespace(content='{"entities": [], "relationships": []}')
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason='stop')])

    extractor = GraphExtractor(graph_models())
    extractor._client = lambda choice, more: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    extractor.extract('text')
    assert seen['model'] == 'deepseek-flash'
    assert seen['extra_body'] == {'thinking': {'type': 'disabled'}}
