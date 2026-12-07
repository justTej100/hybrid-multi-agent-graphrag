"""Questions the books do not answer: what the app says, and how the benchmark counts it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from agents import service
from agents.TutorAgent import WRITE_PROMPT
from citations import NOT_COVERED, says_not_covered
from evaluation.answers import ask_app, render, run_answers
from evaluation.dataset import DatasetError, load_questions, save_questions
from evaluation.report import render_markdown, score_run
from evaluation.runner import run_benchmark
from fakes import FakeChatModel, _blob

SAMPLE = Path(__file__).resolve().parents[2] / 'backend' / 'evaluation' / 'sample_questions.json'


class Honest(FakeChatModel):
    """Declines when the question is about something the demo books do not hold."""

    def _respond(self, value):
        text = _blob(value)
        if 'Student question:' in text and ('forest' in text or 'posterior' in text):
            return AIMessage(content=f'{NOT_COVERED} The excerpts are about regression.')
        return super()._respond(value)


def _question(tmp_path, **fields) -> list:
    raw = {'id': 'q', 'question': 'why?', 'type': 'single-fact', 'gold': [{'book': 'B', 'pages': [1]}], **fields}
    path = tmp_path / 'q.json'
    path.write_text(json.dumps({'questions': [raw]}), encoding='utf-8')
    return load_questions(path)


@pytest.mark.parametrize(
    ('text', 'declined'),
    [
        (NOT_COVERED, True),
        ('**Your books don’t cover this.** They are about plants.', True),
        ('Variance is spread. Your books don\'t cover this.', False),
        ('', False),
    ],
)
def test_it_counts_only_as_the_opening_of_an_answer(text, declined) -> None:
    assert says_not_covered(text) is declined


async def test_an_honest_no_is_accepted_without_a_retry_or_a_check(demo_library, monkeypatch) -> None:
    llm = Honest()
    monkeypatch.setattr(service, '_llm_override', llm)
    result = await service.run_study(query='how does a random forest split', history=None, scope=None, mode='chat')
    assert result.meta['not_covered'] is True and result.meta['retry_count'] == 0
    assert result.eval['passed'] and llm.grounding_calls == 0
    covered = await service.run_study(query='what is variance', history=None, scope=None, mode='chat')
    assert covered.meta['not_covered'] is False


def test_the_tutor_is_told_the_same_sentence() -> None:
    assert NOT_COVERED in WRITE_PROMPT.messages[0].prompt.template


def test_hops_follow_the_type_unless_given(tmp_path) -> None:
    assert _question(tmp_path)[0].hop_group == 'single-hop'
    assert _question(tmp_path, type='cross-chapter')[0].hops == 2
    assert _question(tmp_path, type='cross-chapter', hops=1)[0].hop_group == 'single-hop'
    assert _question(tmp_path, hops=3)[0].hop_group == 'multi-hop'
    save_questions(tmp_path / 'again.json', _question(tmp_path, hops=3))
    assert load_questions(tmp_path / 'again.json')[0].hops == 3
    for wrong in ({'hops': 'two'}, {'type': 'unanswerable'}, {'type': 'unanswerable', 'gold': [], 'hops': 2}):
        with pytest.raises(DatasetError):
            _question(tmp_path, **wrong)
    assert _question(tmp_path, type='unanswerable', gold=[])[0].answerable is False


async def test_search_results_are_split_by_hops(demo_library) -> None:
    questions = [question for question in load_questions(SAMPLE) if question.answerable]
    run = await run_benchmark(questions, ['vector', 'hybrid'], depth=5)
    rows = score_run(run, [1, 3])
    report = render_markdown(run, rows, [1, 3], 3, 'vector', 0, 'library')
    assert '## single-hop (n=5)' in report and '## multi-hop (n=4)' in report
    assert '| hybrid | multi-hop | 4 |' in report


async def test_the_app_is_scored_per_mode_on_both_kinds_of_question(demo_library, monkeypatch) -> None:
    monkeypatch.setattr(service, '_llm_override', Honest())
    answers = await run_answers(load_questions(SAMPLE), ['vector', 'hybrid'], ask_app)
    report = render(answers, ['vector', 'hybrid'])
    row = '| 2 of 2 (100%) | 0 of 9 (0%) | 0 of 5 (0%) | 0 of 4 (0%) | 0 |'
    assert f'| vector {row}' in report and f'| hybrid {row}' in report


async def test_wrong_answers_are_listed_and_errors_do_not_count() -> None:
    questions = load_questions(SAMPLE)

    async def ask(question, mode):
        if question.id == 'demo-02':
            raise RuntimeError('timeout')
        return question.id == 'demo-01'  # says no only where it should not

    report = render(await run_answers(questions, ['vector'], ask), ['vector'])
    assert '| vector | 0 of 2 (0%) | 1 of 8 (12%) |' in report and report.count('| 1 |') == 1
    assert '- demo-10 (vector)' in report and '- demo-01 (vector)' in report


async def test_it_gives_up_when_everything_fails() -> None:
    asked, said = [], []

    async def ask(question, mode):
        asked.append(question.id)
        raise RuntimeError('quota')

    await run_answers(load_questions(SAMPLE), ['vector'], ask, said.append)
    assert len(asked) == 3 and 'quota' in said[0]
    with pytest.raises(DatasetError, match='unanswerable'):
        await run_answers([q for q in load_questions(SAMPLE) if q.answerable], ['vector'], ask)
