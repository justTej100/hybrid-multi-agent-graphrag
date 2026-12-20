from __future__ import annotations

import asyncio
from typing import Callable
from weakref import WeakKeyDictionary

from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from pydantic import ValidationError

import config
from llm_fallback import HURRY_SECONDS, Attempts, ModelError, NoStructuredAnswer, explain
from llm_providers import GEMINI, Choice, providers


def open_client(choice: Choice, hurry: bool = False):
    if choice.provider.name == GEMINI:
        from langchain_google_genai import ChatGoogleGenerativeAI

        limits = {'timeout': HURRY_SECONDS, 'max_retries': 1} if hurry else {}
        return ChatGoogleGenerativeAI(model=choice.model, google_api_key=choice.key.value, temperature=0, **limits)

    from langchain_openai import ChatOpenAI

    options: dict = {'timeout': HURRY_SECONDS, 'max_retries': 0} if hurry else {}
    if choice.provider.thinking_off:
        options['extra_body'] = config.DEEPSEEK_EXTRA_BODY
    return ChatOpenAI(
        model=choice.model, temperature=0, api_key=choice.key.value, base_url=choice.provider.base_url, **options
    )


_open: WeakKeyDictionary[asyncio.AbstractEventLoop, dict] = WeakKeyDictionary()


def _shared_client(choice: Choice, hurry: bool):
    clients = _open.setdefault(asyncio.get_running_loop(), {})
    key = (open_client, choice, hurry)
    if key not in clients:
        clients[key] = open_client(choice, hurry=hurry)
    return clients[key]


def load_libraries() -> None:
    names = {name for name, provider in providers().items() if provider.keys}
    if GEMINI in names:
        import langchain_google_genai
    if names - {GEMINI}:
        import langchain_openai


class AgentModel(Runnable):
    def __init__(self, role: str, choices: list[Choice], used: dict[str, list[str]] | None = None, prepare=None, structured=False):
        self.role = role
        self.choices = choices
        self.used = {} if used is None else used
        self._prepare: Callable = prepare or (lambda client, choice: client)
        self._structured = structured
        if not choices:
            raise ModelError(
                'No answer model is set up for your account.', 503, f'No usable model for the {role} agent. Check the keys.'
            )

    def bind_tools(self, tools, **kwargs) -> AgentModel:
        return AgentModel(
            self.role, self.choices, self.used, lambda client, choice: client.bind_tools(tools, **kwargs)
        )

    def with_structured_output(self, schema, **kwargs) -> AgentModel:
        def prepare(client, choice: Choice):
            method = 'function_calling' if choice.provider.structured == 'tools' else 'json_schema'
            return client.with_structured_output(schema, method=method, **kwargs)

        return AgentModel(self.role, self.choices, self.used, prepare, structured=True)

    def _accept(self, choice: Choice, answer):
        if self._structured and answer is None:
            raise NoStructuredAnswer
        used = self.used.setdefault(self.role, [])
        if choice.label not in used:
            used.append(choice.label)
        return answer

    def _stop_unless_next(self, attempts: Attempts, choice: Choice, exc: Exception) -> None:
        if isinstance(exc, (OutputParserException, ValidationError)):
            exc = NoStructuredAnswer()
        if not attempts.failed(choice, exc):
            raise explain(self.role, choice, exc) from None

    def invoke(self, input, config=None, **kwargs):
        attempts = Attempts(self.role, self.choices)
        for choice, more in attempts:
            client = self._prepare(open_client(choice, hurry=more), choice)
            try:
                return self._accept(choice, client.invoke(input, config, **kwargs))
            except Exception as exc:
                self._stop_unless_next(attempts, choice, exc)

    async def ainvoke(self, input, config=None, **kwargs):
        attempts = Attempts(self.role, self.choices)
        for choice, more in attempts:
            client = self._prepare(_shared_client(choice, more), choice)
            try:
                return self._accept(choice, await client.ainvoke(input, config, **kwargs))
            except Exception as exc:
                self._stop_unless_next(attempts, choice, exc)
