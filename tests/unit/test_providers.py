"""Several providers, a model per agent, and what happens when one fails.

A small web server on this machine plays the providers, so the real client
libraries run and the requests they send can be checked.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import BaseModel

import llm_fallback
import llm_providers
from agents import models as agent_models
from agents.models import AgentModel
from agents.QueryAgent import TOOLS
from ingestion.errors import ServiceBlocked
from llm_fallback import ModelError
from llm_policy import allowed_providers, choose_provider, default_provider, graph_models, models_for, overview
from llm_providers import ConfigError, check

SECRET = 'sk-very-secret'


class Verdict(BaseModel):
    ok: bool


class _Services:
    """What each made-up provider answers: a status, or 'text', 'tool'."""

    def __init__(self):
        self.answers: dict[str, object] = {}
        self.requests: list[tuple[str, str, dict]] = []  # provider, key, body

    def reply(self, provider: str, body: dict) -> tuple[int, dict]:
        answer = self.answers.get(provider, 'text')
        if isinstance(answer, int):
            return answer, {'error': {'message': f'Bad thing with {SECRET}', 'code': 'x'}}
        message: dict = {'role': 'assistant', 'content': f'hello from {provider}'}
        if answer == 'graph':
            message['content'] = '{"entities": [{"name": "leaf"}], "relationships": []}'
        if answer == 'tool' and body.get('tools'):
            function = {'name': body['tools'][0]['function']['name'], 'arguments': '{"ok": true}'}
            message = {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'a', 'type': 'function', 'function': function}]}
        choice = {'index': 0, 'message': message, 'finish_reason': 'stop'}
        usage = {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2}
        return 200, {'id': '1', 'object': 'chat.completion', 'created': 1, 'model': 'm', 'choices': [choice], 'usage': usage}

    def asked(self) -> list[str]:
        return [provider for provider, _, _ in self.requests]


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch):
    """Two added providers: "spare" is free, "gold" is paid."""
    state = _Services()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            provider = self.path.split('/')[1]
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state.requests.append((provider, self.headers['Authorization'].removeprefix('Bearer '), body))
            status, data = state.reply(provider, body)
            raw = json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setenv('LLM_PROVIDERS', 'spare, gold')
    for name in ('spare', 'gold'):
        monkeypatch.setenv(f'LLM_{name.upper()}_BASE_URL', f'http://127.0.0.1:{server.server_port}/{name}')
        monkeypatch.setenv(f'LLM_{name.upper()}_API_KEY', f'{SECRET}-{name}')
        monkeypatch.setenv(f'LLM_{name.upper()}_MODEL', f'{name}-model')
    monkeypatch.setenv('LLM_SPARE_API_KEY_FREE', 'yes')
    llm_fallback.forget_failures()
    yield state
    server.shutdown()
    server.server_close()
    llm_fallback.forget_failures()


def _names(choices) -> list[str]:
    return [choice.label for choice in choices]


# ------------------------------------------------------------------ settings


def test_without_settings_every_agent_uses_what_it_did_before(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    for role in llm_providers.AGENTS:
        assert _names(models_for(role, is_admin=False)) == ['gemini: gemini-3.5-flash-lite']
        assert _names(models_for(role, is_admin=True)) == ['deepseek: deepseek-flash']
        assert _names(models_for(role, is_admin=True, picked='gemini')) == ['gemini: gemini-3.5-flash-lite']
    assert _names(graph_models()) == ['deepseek: deepseek-flash']


def test_an_agent_can_have_its_own_models_in_order(services, monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('EVAL_LLM', 'gold, spare:maker/other:free')
    assert _names(models_for('eval', is_admin=True)) == ['gold: gold-model', 'spare: maker/other:free']
    assert _names(models_for('tutor', is_admin=False)) == ['gemini: gemini-3.5-flash-lite']
    # What the admin picks goes first. The list stands behind it.
    assert _names(models_for('eval', is_admin=True, picked='gemini'))[0].startswith('gemini')
    monkeypatch.setenv('GRAPH_LLM', 'spare')
    assert _names(graph_models()) == ['spare: spare-model']


def test_a_backup_key_follows_the_main_one(monkeypatch) -> None:
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'one')
    monkeypatch.setenv('DEEPSEEK_API_KEY_2', 'two')
    assert _names(models_for('eval', is_admin=True)) == ['deepseek: deepseek-flash', 'deepseek: deepseek-flash (key 2)']


@pytest.mark.parametrize(
    ('settings', 'message'),
    [
        ({'EVAL_LLM': 'nobody'}, "EVAL_LLM names 'nobody'"),
        ({'EVAL_LLM': 'gemini'}, 'EVAL_LLM names gemini, but its key is not set'),
        ({'QUERY_LLM': 'gold', 'LLM_GOLD_TOOLS': 'no'}, 'cannot call tools'),
        ({'TUTOR_LLM': 'gold', 'LLM_GOLD_STRUCTURED': 'no'}, 'cannot return structured data'),
        ({'GRAPH_LLM': 'gold', 'LLM_GOLD_STRUCTURED': 'no'}, 'cannot return structured data'),
        ({'LLM_GOLD_STRUCTURED': 'maybe'}, 'LLM_GOLD_STRUCTURED must be'),
        ({'LLM_GOLD_MODEL': ''}, 'LLM_GOLD_MODEL is not set'),
        ({'LLM_GOLD_BASE_URL': 'http://example.com'}, 'LLM_GOLD_BASE_URL must'),
        ({'LLM_GOLD_BASE_URL': 'http://localhost.example.com'}, 'LLM_GOLD_BASE_URL must'),
        ({'LLM_GOLD_API_KEY_FREE': 'perhaps'}, 'LLM_GOLD_API_KEY_FREE must be yes or no'),
        ({'LLM_PROVIDERS': 'spare,gemini'}, 'cannot be used as a name'),
        ({'GUESTS_MAY_USE_PAID_MODELS': 'x'}, 'GUESTS_MAY_USE_PAID_MODELS must be'),
    ],
)
def test_a_wrong_setting_is_named_at_startup(services, monkeypatch, settings, message) -> None:
    check()
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=message) as caught:
        check()
    assert SECRET not in str(caught.value)


def test_the_server_does_not_start_with_a_wrong_setting(services, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from api.main import app

    monkeypatch.setenv('QUERY_LLM', 'nobody')
    with pytest.raises(ConfigError, match='QUERY_LLM'), TestClient(app):
        pass


def test_a_picked_model_is_skipped_for_the_agent_it_cannot_serve(services, monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('LLM_GOLD_TOOLS', 'no')
    monkeypatch.setenv('LLM_GOLD_STRUCTURED', 'schema')
    assert _names(models_for('query', is_admin=True, picked='gold')) == ['gemini: gemini-3.5-flash-lite']
    assert _names(models_for('eval', is_admin=True, picked='gold')) == ['gold: gold-model']


# --------------------------------------------------------------- the cost guard


def test_guests_never_get_a_paid_model_even_as_a_backup(services, monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('GEMINI_API_KEY_2', 'a paid project')
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    monkeypatch.setenv('EVAL_LLM', 'gold,gemini,spare')
    monkeypatch.setenv('TUTOR_LLM', 'gold,deepseek')
    for role in llm_providers.AGENTS:
        assert all(choice.key.free for choice in models_for(role, is_admin=False))
    assert _names(models_for('eval', is_admin=False)) == ['gemini: gemini-3.5-flash-lite', 'spare: spare-model']
    assert _names(models_for('tutor', is_admin=False)) == ['gemini: gemini-3.5-flash-lite']
    assert allowed_providers(is_admin=False) == ['gemini', 'spare']
    assert choose_provider(False, 'spare') == 'spare'


def test_a_guest_gets_an_error_and_not_a_paid_answer(services, monkeypatch) -> None:
    monkeypatch.setenv('EVAL_LLM', 'spare,gold')
    services.answers = {'spare': 429}
    with pytest.raises(ModelError) as caught:
        AgentModel('eval', models_for('eval', is_admin=False)).invoke('hi')
    assert caught.value.status_code == 429
    assert set(services.asked()) == {'spare'}
    assert AgentModel('eval', models_for('eval', is_admin=True)).invoke('hi').content == 'hello from gold'


def test_the_owner_can_allow_paid_models_for_guests(services, monkeypatch) -> None:
    monkeypatch.setenv('EVAL_LLM', 'spare,gold')
    monkeypatch.setenv('GUESTS_MAY_USE_PAID_MODELS', 'yes')
    assert _names(models_for('eval', is_admin=False)) == ['spare: spare-model', 'gold: gold-model']


def test_a_gemini_key_with_billing_can_be_marked_as_paid(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    monkeypatch.setenv('GEMINI_API_KEY_FREE', 'no')
    assert allowed_providers(is_admin=False) == []
    assert models_for('eval', is_admin=False) == []
    with pytest.raises(ModelError, match='No answer model'):
        AgentModel('eval', [])
    assert default_provider(True) == 'gemini'


# ------------------------------------------------------------------- fallback


@pytest.mark.parametrize('status', [402, 429, 500, 503])
async def test_the_next_model_answers_when_one_is_busy_or_down(services, monkeypatch, status) -> None:
    monkeypatch.setenv('EVAL_LLM', 'gold,spare')
    services.answers = {'gold': status}
    used: dict = {}
    model = AgentModel('eval', models_for('eval', is_admin=True), used)
    assert (await model.ainvoke('hi')).content == 'hello from spare'
    assert used == {'eval': ['spare: spare-model']}
    # The one that failed rests for a moment, and is not lost.
    assert model.invoke('hi').content == 'hello from spare'
    assert services.asked() == ['gold', 'spare', 'spare']
    services.answers = {}
    monkeypatch.setattr(llm_fallback, '_resting', dict.fromkeys(llm_fallback._resting, 0.0))
    assert model.invoke('hi').content == 'hello from gold'


def _used_keys(services) -> list[str]:
    return [key.removeprefix(f'{SECRET}-') for _, key, _ in services.requests]


def _spare_keys(monkeypatch, count: int) -> list[str]:
    """Give "spare" this many free keys in one setting, and use it for the eval agent."""
    names = [str(number) for number in range(1, count + 1)]
    monkeypatch.setenv('LLM_SPARE_API_KEY', ', '.join(f'{SECRET}-{name}' for name in names))
    monkeypatch.setenv('EVAL_LLM', 'spare')
    return names


def test_any_number_of_free_keys_take_turns_and_one_out_of_quota_is_passed_over(services, monkeypatch) -> None:
    names = _spare_keys(monkeypatch, 25)
    choices = models_for('eval', is_admin=False)
    # A new AgentModel for every question, as in the app: the turns go on.
    for _ in range(50):
        AgentModel('eval', choices).invoke('hi')
    used = _used_keys(services)
    assert sorted(used[:25], key=int) == names and used[25:] == used[:25]

    services.requests.clear()
    monkeypatch.setitem(llm_fallback._resting, llm_fallback._id(choices[1]), float('inf'))
    for _ in range(24):
        AgentModel('eval', choices).invoke('hi')
    assert sorted(_used_keys(services), key=int) == [name for name in names if name != '2']


def test_a_restart_does_not_always_begin_with_the_first_key(services, monkeypatch) -> None:
    _spare_keys(monkeypatch, 5)
    for _ in range(40):
        llm_fallback.forget_failures()
        AgentModel('eval', models_for('eval', is_admin=False)).invoke('hi')
    assert len(set(_used_keys(services))) > 1


def test_every_key_is_tried_for_a_quota_but_only_two_when_the_service_is_down(services, monkeypatch) -> None:
    names = _spare_keys(monkeypatch, 6)
    for status, tried, code in ((429, 6, 429), (503, 2, 503)):
        llm_fallback.forget_failures()
        services.requests.clear()
        services.answers = {'spare': status}
        # Without the client's own retries, which only the last key gets.
        monkeypatch.setattr('agents.models.open_client', _without_retries)
        with pytest.raises(ModelError) as caught:
            AgentModel('eval', models_for('eval', is_admin=False)).invoke('hi')
        assert caught.value.status_code == code
        assert len(services.requests) == tried and set(_used_keys(services)) <= set(names)
    # Another provider still gets its chance after two.
    llm_fallback.forget_failures()
    services.requests.clear()
    monkeypatch.setenv('EVAL_LLM', 'spare,gold')
    AgentModel('eval', models_for('eval', is_admin=True)).invoke('hi')
    assert services.asked() == ['spare', 'spare', 'gold']


def _without_retries(choice, hurry=False, real=agent_models.open_client):
    return real(choice, hurry=True)


@pytest.mark.parametrize('status', [401, 403])
def test_a_refused_free_key_is_replaced_by_another_and_then_left_alone(services, monkeypatch, caplog, status) -> None:
    names = _spare_keys(monkeypatch, 4)
    monkeypatch.setattr(
        services, 'reply', lambda provider, body, real=services.reply: (status, {'error': {'message': f'no {SECRET}'}})
        if services.requests[-1][1].endswith('-2') else real(provider, body)
    )
    for _ in range(8):
        assert AgentModel('eval', models_for('eval', is_admin=False)).invoke('hi').content == 'hello from spare'
    used = _used_keys(services)
    assert used.count('2') == 1 and set(used) == set(names)
    assert 'key 2) refused its key' in caplog.text and SECRET not in caplog.text


def test_when_every_free_key_is_refused_no_paid_model_steps_in(services, monkeypatch) -> None:
    _spare_keys(monkeypatch, 3)
    monkeypatch.setenv('LLM_SPARE_API_KEY_2', f'{SECRET}-paid')
    monkeypatch.setenv('EVAL_LLM', 'spare,gold')
    services.answers = {'spare': 401}
    with pytest.raises(ModelError) as caught:
        AgentModel('eval', models_for('eval', is_admin=True)).invoke('hi')
    assert sorted(_used_keys(services)) == ['1', '2', '3']
    assert 'refused its key' in caught.value.detail


def test_gemini_says_400_for_a_bad_key() -> None:
    wrapped = RuntimeError('Error calling model')
    wrapped.__cause__ = ValueError('400 INVALID_ARGUMENT: API key not valid. Please pass a valid API key.')
    assert llm_fallback._key_refused(wrapped)
    assert not llm_fallback._key_refused(ValueError('400 INVALID_ARGUMENT: the request is too long'))


def test_keys_in_one_setting_share_its_mark_and_numbered_settings_have_no_limit(monkeypatch) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', ' a,b\n c, ,a')
    monkeypatch.setenv('GEMINI_API_KEY_2', 'paid')
    monkeypatch.setenv('GEMINI_API_KEY_12', 'd')
    monkeypatch.setenv('GEMINI_API_KEY_12_FREE', 'yes')
    keys = llm_providers.providers()['gemini'].keys
    assert [(key.number, key.value, key.free) for key in keys] == [
        (1, 'a', True), (2, 'b', True), (3, 'c', True), (4, 'paid', False), (5, 'd', True)
    ]
    # One key marked both ways is treated as paid.
    monkeypatch.setenv('GEMINI_API_KEY_2', 'b')
    assert [key.free for key in llm_providers.providers()['gemini'].keys] == [True, False, True, True]
    import config

    assert config.gemini_api_key() == 'a'


def test_a_paid_backup_key_never_takes_a_turn(services, monkeypatch) -> None:
    monkeypatch.setenv('LLM_GOLD_API_KEY_2', f'{SECRET}-2')
    monkeypatch.setenv('LLM_SPARE_API_KEY_2', f'{SECRET}-paid')
    for name, first in (('gold', 'gold'), ('spare', 'spare')):
        services.requests.clear()
        monkeypatch.setenv('EVAL_LLM', name)
        for _ in range(3):
            AgentModel('eval', models_for('eval', is_admin=True)).invoke('hi')
        assert _used_keys(services) == [first] * 3


def test_the_next_model_answers_when_one_cannot_be_reached(services, monkeypatch) -> None:
    monkeypatch.setenv('LLM_GOLD_BASE_URL', 'http://127.0.0.1:1/v1')
    monkeypatch.setenv('EVAL_LLM', 'gold,spare')
    assert AgentModel('eval', models_for('eval', is_admin=True)).invoke('hi').content == 'hello from spare'


@pytest.mark.parametrize('status', [400, 401, 403, 404, 422])
def test_a_mistake_stops_and_is_logged_without_the_key(services, monkeypatch, caplog, status) -> None:
    monkeypatch.setenv('QUERY_LLM', 'gold,spare')
    services.answers = {'gold': status}
    with caplog.at_level(logging.INFO), pytest.raises(ModelError) as caught:
        AgentModel('query', models_for('query', is_admin=True)).bind_tools(TOOLS).invoke('hi')
    assert services.asked() == ['gold']
    assert 'gold: gold-model refused or misread the request, no other model tried' in caplog.text and str(status) in caplog.text
    assert 'gold' in caught.value.detail and 'gold' not in str(caught.value)
    if status not in (401, 403):
        assert 'needs a model that supports tool calls' in caught.value.detail
    assert SECRET not in caplog.text + str(caught.value) + caught.value.detail


def test_a_model_that_cannot_do_structured_output_is_named(services, monkeypatch) -> None:
    monkeypatch.setenv('EVAL_LLM', 'spare')
    model = AgentModel('eval', models_for('eval', is_admin=True)).with_structured_output(Verdict)
    with pytest.raises(ModelError) as caught:  # it answers with plain text
        model.invoke('hi')
    assert 'spare: spare-model' in caught.value.detail and 'structured output' in caught.value.detail


def test_deepseek_is_asked_for_structured_data_the_way_it_supports(services, monkeypatch) -> None:
    """It refuses json_schema, which LangChain sends unless told otherwise."""
    import config

    monkeypatch.setenv('DEEPSEEK_API_KEY', 'd')
    monkeypatch.setattr(config, 'DEEPSEEK_BASE_URL', llm_providers.providers()['gold'].base_url)
    services.answers = {'gold': 'tool'}
    model = AgentModel('eval', models_for('eval', is_admin=True)).with_structured_output(Verdict)
    assert model.invoke('hi') == Verdict(ok=True)
    ((_, key, body),) = services.requests
    assert key == 'd' and 'response_format' not in body
    assert body['tool_choice'] == {'type': 'function', 'function': {'name': 'Verdict'}}
    assert body['thinking'] == {'type': 'disabled'}


def test_a_library_error_that_wraps_the_status_still_counts() -> None:
    from langchain_google_genai.chat_models import GoogleRateLimitError

    class Quota(Exception):
        code = 429

    error = GoogleRateLimitError('quota')
    error.__cause__ = Quota()
    assert llm_fallback._temporary(error)


# ------------------------------------------------------------- the concept graph


def test_pages_are_read_by_the_next_model_when_one_is_out_of_quota(services, monkeypatch) -> None:
    from ingestion.extractor import GraphExtractor

    monkeypatch.setenv('GRAPH_LLM', 'gold,spare')
    services.answers = {'gold': 429, 'spare': 'graph'}
    extractor = GraphExtractor(graph_models())
    assert extractor.extract('text')['entities'] == [{'name': 'leaf'}]
    assert services.asked() == ['gold', 'spare']
    assert services.requests[-1][2]['response_format'] == {'type': 'json_object'}
    services.answers = {'spare': 401}
    with pytest.raises(ServiceBlocked, match='spare: the API key was refused'):
        extractor.extract('text')


# ---------------------------------------------------------------- what is shown


def test_the_admin_sees_models_and_never_keys(services, monkeypatch, admin_and_guest) -> None:
    monkeypatch.setenv('GEMINI_API_KEY', SECRET)
    monkeypatch.setenv('EVAL_LLM', 'gold,spare')
    admin, guest = admin_and_guest
    assert guest.get('/admin/models').status_code == 403
    response = admin.get('/admin/models')
    assert response.json() == overview() and SECRET not in response.text
    providers = {provider['name']: provider for provider in response.json()['providers']}
    assert (providers['gemini']['key_set'], providers['deepseek']['key_set']) == (True, False)
    agents = {agent['agent']: agent for agent in response.json()['agents']}
    assert agents['eval']['admin'] == ['gold: gold-model', 'spare: spare-model']
    assert agents['eval']['guests'] == ['spare: spare-model']


def test_only_the_admin_is_told_which_models_answered(services, monkeypatch, admin_and_guest, demo_library) -> None:
    """The whole pipeline, with a model per agent and no stand-in for the chat model."""
    from agents.service import set_llm

    set_llm(None)
    for role in llm_providers.AGENTS:
        monkeypatch.setenv(f'{role.upper()}_LLM', 'spare')
    body = {'messages': [{'role': 'user', 'content': 'what is variance'}], 'retrieval_mode': 'vector', 'mode': 'quiz'}
    # "spare" answers with plain text, which is not a quiz.
    admin, guest = admin_and_guest
    told, not_told = admin.post('/chat', json=body), guest.post('/chat', json=body)
    assert told.status_code == not_told.status_code == 502
    assert 'spare: spare-model (used by the response agent)' in told.json()['detail']
    assert 'spare' not in not_told.text and SECRET not in told.text + not_told.text


def test_the_reply_names_the_models_for_the_admin_only(monkeypatch, admin_and_guest) -> None:
    from api.routers import chat
    from agents.service import StudyResult

    async def answer(**_):
        verdict = {'passed': True, 'score': 1, 'claims_checked': 0, 'claims_grounded': 0}
        verdict |= {'ungrounded_claims': [], 'explanation': '', 'citation_errors': []}
        return StudyResult('q', 'chat', 'a', verdict, [], {'mode': 'chat'}, {'eval': ['gold: gold-model']}, None)

    monkeypatch.setattr(chat, 'run_study', answer)
    body = {'messages': [{'role': 'user', 'content': 'hi'}]}
    admin, guest = admin_and_guest
    assert admin.post('/chat', json=body).json()['meta']['models'] == {'eval': ['gold: gold-model']}
    assert 'gold' not in guest.post('/chat', json=body).text


async def test_an_unexpected_error_does_not_reach_the_reader(monkeypatch, caplog) -> None:
    from agents import service

    def broken(**_):
        raise RuntimeError(f'postgres://user:{SECRET}@host')

    monkeypatch.setattr(service, 'build_pipeline', broken)
    with pytest.raises(service.LLMError) as caught:
        await service.run_study(query='why?', history=None, scope=None, mode='chat')
    assert SECRET not in str(caught.value) + caught.value.detail + caplog.text
    assert 'RuntimeError' in caplog.text
