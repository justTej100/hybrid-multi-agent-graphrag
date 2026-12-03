from __future__ import annotations

import json
from pathlib import Path

import pytest

from agents.LangGraphPipeline import PipelineState  # noqa: F401  (import check)
from evaluation.__main__ import main
from evaluation.dataset import Question, GoldRef, load_questions
from evaluation.generate import generate_questions, review_questions
from evaluation.report import compare, render_markdown, score_run, summarize, write_outputs
from evaluation.runner import run_benchmark
from retrieval import GraphUnavailable

SAMPLE = Path(__file__).resolve().parents[2] / 'backend' / 'evaluation' / 'sample_questions.json'


async def test_benchmark_scores_every_question_in_every_mode(demo_library) -> None:
    questions = load_questions(SAMPLE)
    run = await run_benchmark(questions, ['vector', 'graph', 'hybrid'], depth=5)
    assert len(run.results) == len(questions) * 3
    assert not [r for r in run.results if r.error]
    rows = score_run(run, [1, 3, 5])
    assert {row['mode'] for row in rows} == {'vector', 'graph', 'hybrid'}
    # Hybrid never does worse than having no graph signal at all on this toy library.
    summary = summarize(rows, run.modes, ['hit@3'])
    assert summary['all']['hybrid']['hit@3'] >= summary['all']['vector']['hit@3'] - 1e-9


async def test_graph_modes_refuse_to_run_without_a_graph() -> None:
    from data.memory import reset as reset_memory

    reset_memory()
    question = Question('q', 'Why?', 'single-fact', [GoldRef('x', [1])], reviewed=True)
    with pytest.raises(GraphUnavailable):
        await run_benchmark([question], ['hybrid'])


async def test_unknown_book_in_gold_stops_the_run_before_any_retrieval(demo_library) -> None:
    question = Question('q', 'Why?', 'single-fact', [GoldRef('Not A Book', [1])], reviewed=True)
    with pytest.raises(Exception, match='not in the library'):
        await run_benchmark([question], ['vector'])


async def test_document_scope_limits_search_to_the_gold_book(demo_library) -> None:
    questions = [q for q in load_questions(SAMPLE) if q.type == 'single-fact']
    run = await run_benchmark(questions, ['vector'], depth=5, scope='document')
    by_id = {q.id: q for q in questions}
    for result in run.results:
        wanted_title = by_id[result.question_id].gold[0].book
        assert {run.titles[doc] for doc, _ in result.ranked} == {wanted_title}


async def test_report_and_files_are_written(demo_library, tmp_path) -> None:
    questions = load_questions(SAMPLE)
    run = await run_benchmark(questions, ['vector', 'hybrid'], depth=5)
    rows = score_run(run, [1, 3, 5])
    markdown = render_markdown(run, rows, [1, 3, 5], 3, 'vector', 0, 'library')
    assert '# Retrieval benchmark' in markdown
    assert 'cross-book' in markdown and 'Against the vector baseline' in markdown
    paths = write_outputs(tmp_path / 'res', run, rows, markdown, {'modes': run.modes})
    assert {p.name for p in paths} == {'report.md', 'per_question.csv', 'results.json'}
    raw = json.loads((tmp_path / 'res' / 'results.json').read_text())
    assert raw['results'][0]['ranked'] and raw['results'][0]['gold']


async def test_compare_counts_wins_losses_and_ties(demo_library) -> None:
    rows = [
        {'id': 'a', 'type': 't', 'mode': 'vector', 'hit@3': 0.0},
        {'id': 'a', 'type': 't', 'mode': 'graph', 'hit@3': 1.0},
        {'id': 'b', 'type': 't', 'mode': 'vector', 'hit@3': 1.0},
        {'id': 'b', 'type': 't', 'mode': 'graph', 'hit@3': 0.0},
        {'id': 'c', 'type': 't', 'mode': 'vector', 'hit@3': 1.0},
        {'id': 'c', 'type': 't', 'mode': 'graph', 'hit@3': 1.0},
    ]
    result = compare(rows, 'vector', 'graph', 'hit@3')
    assert (result['wins'], result['losses'], result['ties'], result['n']) == (1, 1, 1, 3)


def test_demo_command_runs_offline(capsys, monkeypatch) -> None:
    monkeypatch.setenv('DATABASE_URL', '')
    assert main(['demo']) == 0
    out = capsys.readouterr().out
    assert 'DEMO' in out and '| hybrid |' in out


def test_run_command_reports_a_clean_error_for_a_missing_file(capsys) -> None:
    assert main(['run', 'definitely-missing.json']) == 2
    assert 'No question file' in capsys.readouterr().err


class _ScriptedLLM:
    """Answers each drafting prompt with a fixed question."""

    def __init__(self) -> None:
        self.calls = 0

    async def ainvoke(self, messages):
        from langchain_core.messages import AIMessage

        self.calls += 1
        prompt = messages[0].content
        if 'Passage B' in prompt:
            return AIMessage(content=f'```json\n{{"question": "paired question {self.calls}?", "needs_both": true}}\n```')
        return AIMessage(content=f'{{"question": "single question {self.calls}?"}}')


async def test_generated_drafts_know_their_gold_pages_and_start_unreviewed(demo_library) -> None:
    drafts = await generate_questions(
        _ScriptedLLM(),
        per_type={'single-fact': 3, 'cross-chapter': 1, 'cross-book': 1},
        existing=[],
        seed=1,
        min_chars=60,
        min_page_gap=2,
    )
    kinds = [d.type for d in drafts]
    assert kinds.count('single-fact') == 3
    assert 'cross-book' in kinds and 'cross-chapter' in kinds
    assert all(not d.reviewed for d in drafts)
    cross_book = next(d for d in drafts if d.type == 'cross-book')
    assert len({ref.book for ref in cross_book.gold}) == 2
    cross_chapter = next(d for d in drafts if d.type == 'cross-chapter')
    assert len(cross_chapter.gold) == 1 and len(cross_chapter.gold[0].pages) == 2
    assert len({d.id for d in drafts}) == len(drafts)


async def test_drafts_are_not_scored_until_reviewed(demo_library, tmp_path, capsys) -> None:
    drafts = await generate_questions(_ScriptedLLM(), per_type={'single-fact': 2}, existing=[], min_chars=60)
    path = tmp_path / 'q.json'
    from evaluation.dataset import save_questions

    save_questions(path, drafts)
    assert main(['run', str(path), '--modes', 'vector', '--out', str(tmp_path / 'out')]) == 1
    assert 'No questions to run' in capsys.readouterr().out


def test_review_keeps_edits_deletes_and_skips() -> None:
    def make(qid: str) -> Question:
        return Question(qid, f'text {qid}', 'single-fact', [GoldRef('b', [1])], reviewed=False, source={'passages': ['p']})

    questions = [make('a'), make('b'), make('c'), make('d')]
    answers = iter(['k', 'e', 'better wording', 'd', 's'])
    kept, approved = review_questions(questions, ask=lambda _prompt: next(answers), show=lambda _m: None)
    assert [q.id for q in kept] == ['a', 'b', 'd']
    assert approved == 2
    assert kept[1].question == 'better wording' and kept[1].reviewed
    assert kept[2].reviewed is False
