from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

import config

AGENTS = ('refiner', 'query', 'response', 'eval', 'tutor')
GRAPH = 'graph'
FIGURE = 'figure'
ROLES = (*AGENTS, GRAPH, FIGURE)
NEEDS_TOOLS = {'query'}
NEEDS_STRUCTURED = {'response', 'eval', 'tutor', GRAPH}

GEMINI, DEEPSEEK = 'gemini', 'deepseek'
GEMINI_OPENAI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai/'

_NAME = re.compile(r'[a-z][a-z0-9_]*')
_YES, _NO = {'yes', 'true', '1', 'on'}, {'no', 'false', '0', 'off'}


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Key:
    number: int
    value: str = field(repr=False)
    free: bool


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    model: str
    keys: tuple[Key, ...]
    tools: bool = True
    structured: str = 'tools'
    json_mode: bool = True
    thinking_off: bool = False


@dataclass(frozen=True)
class Choice:
    provider: Provider
    model: str
    key: Key

    @property
    def label(self) -> str:
        backup = f' (key {self.key.number})' if self.key.number > 1 else ''
        return f'{self.provider.name}: {self.model}{backup}'


def _env(name: str) -> str:
    return os.environ.get(name, '').strip()


def _yes(name: str, default: bool) -> bool:
    value = _env(name).lower()
    if not value:
        return default
    if value not in _YES | _NO:
        raise ConfigError(f'{name} must be yes or no.')
    return value in _YES


def _keys(name: str, first: list[str] | None = None, first_is_free: bool = False) -> tuple[Key, ...]:
    numbered = [match for match in (re.fullmatch(rf'{name}_(\d+)', setting) for setting in os.environ) if match]
    settings = [(name, config.split_keys(_env(name)) if first is None else first, first_is_free)]
    settings += [
        (match[0], config.split_keys(_env(match[0])), False) for match in sorted(numbered, key=lambda match: int(match[1]))
    ]
    free: dict[str, bool] = {}
    for setting, values, by_default in settings:
        if values:
            mark = _yes(f'{setting}_FREE', by_default)
            for value in values:
                free[value] = free.get(value, True) and mark
    return tuple(Key(number, value, mark) for number, (value, mark) in enumerate(free.items(), start=1))


def _added(name: str) -> Provider:
    if not _NAME.fullmatch(name) or name in (GEMINI, DEEPSEEK, 'default'):
        raise ConfigError(f'LLM_PROVIDERS: {name!r} cannot be used as a name. Use small letters, digits and _.')
    prefix = f'LLM_{name.upper()}_'
    base_url, model = _env(prefix + 'BASE_URL'), _env(prefix + 'MODEL')
    if not re.match(r'https://|http://(localhost|127\.0\.0\.1)([:/]|$)', base_url):
        raise ConfigError(f'{prefix}BASE_URL must be set and start with https://.')
    if not model:
        raise ConfigError(f'{prefix}MODEL is not set.')
    structured = _env(prefix + 'STRUCTURED').lower() or 'tools'
    if structured not in ('tools', 'schema', 'no'):
        raise ConfigError(f'{prefix}STRUCTURED must be tools, schema or no.')
    tools = _yes(prefix + 'TOOLS', True)
    if structured == 'tools' and not tools:
        structured = 'no'
    keys = _keys(prefix + 'API_KEY')
    return Provider(name, base_url, model, keys, tools, structured)


def providers() -> dict[str, Provider]:
    found = {
        GEMINI: Provider(
            GEMINI,
            GEMINI_OPENAI_URL,
            config.chat_model(),
            _keys('GEMINI_API_KEY', config.gemini_api_keys(), first_is_free=True),
            structured='schema',
            json_mode=False,
        ),
        DEEPSEEK: Provider(
            DEEPSEEK,
            config.DEEPSEEK_BASE_URL,
            config.deepseek_model(),
            _keys('DEEPSEEK_API_KEY'),
            thinking_off=True,
        ),
    }
    for name in filter(None, (part.strip().lower() for part in _env('LLM_PROVIDERS').split(','))):
        found[name] = _added(name)
    return found


def why_not(provider: Provider, role: str) -> str | None:
    if role in NEEDS_TOOLS and not provider.tools:
        return 'it cannot call tools'
    if role in NEEDS_STRUCTURED and provider.structured == 'no':
        return 'it cannot return structured data'
    return None


def with_keys(provider: Provider, model: str | None = None) -> list[Choice]:
    return [Choice(provider, model or provider.model, key) for key in provider.keys]


def listed(role: str) -> list[Choice]:
    name = f'{role.upper()}_LLM'
    known, choices = providers(), []
    for entry in filter(None, (part.strip() for part in _env(name).split(','))):
        wanted, _, model = entry.partition(':')
        provider = known.get(wanted.strip().lower())
        if provider is None:
            raise ConfigError(f'{name} names {wanted!r}, which is not a provider. Known: {", ".join(known)}.')
        if not provider.keys:
            raise ConfigError(f'{name} names {provider.name}, but its key is not set.')
        if reason := why_not(provider, role):
            raise ConfigError(f'{name} names {provider.name}, but {reason}, which this agent needs.')
        choices += with_keys(provider, model.strip())
    return choices


def guests_may_use_paid() -> bool:
    return _yes('GUESTS_MAY_USE_PAID_MODELS', False)


def check() -> None:
    guests_may_use_paid()
    for role in ROLES:
        listed(role)
