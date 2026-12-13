"""Does the app say so when the books do not cover a question?

This asks the whole app, not only the search, because "I don't know" is
something the answer says. Every question goes through every retrieval mode.
Unanswerable questions should be turned down, and answerable ones should not:
an app that always says no would score perfectly on the first alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable

from evaluation.dataset import DatasetError, Question

# Failures in a row after which the rest would only fail too: a spent quota, a wrong key.
GIVE_UP = 3


@dataclass
class Answer:
    question: Question
    mode: str
    declined: bool = False
    error: str | None = None


Ask = Callable[[Question, str], Awaitable[bool]]


async def ask_app(question: Question, mode: str, provider: str | None = None, study: str = 'chat') -> bool:
    """Ask as the admin would, with the models set up for the admin. True when the app says it is not covered."""
    from agents.service import run_study

    result = await run_study(
        query=question.question,
        history=None,
        scope={'type': 'library'},
        mode=study,
        retrieval_mode=mode,
        provider=provider,
        is_admin=True,
    )
    return bool(result.meta['not_covered'])


async def run_answers(questions: list[Question], modes: list[str], ask: Ask, progress=print) -> list[Answer]:
    if not any(not question.answerable for question in questions):
        raise DatasetError('No question of type "unanswerable" in this file, so there is nothing to measure.')
    answers: list[Answer] = []
    failed = 0
    for question in questions:
        for mode in modes:
            try:
                answers.append(Answer(question, mode, declined=await ask(question, mode)))
                failed = 0
            except Exception as exc:
                answers.append(Answer(question, mode, error=str(exc)[:200]))
                failed += 1
                if failed >= GIVE_UP:
                    progress(f'Stopped after {GIVE_UP} failures in a row: {str(exc)[:200]}')
                    return answers
    return answers


def _share(answers: list[Answer]) -> str:
    if not answers:
        return 'n/a'
    declined = sum(answer.declined for answer in answers)
    return f'{declined} of {len(answers)} ({declined / len(answers):.0%})'


def render(answers: list[Answer], modes: list[str]) -> str:
    out = [
        '# Does the app say when the books do not cover something?',
        '',
        '| mode | unanswerable, correctly declined | answerable, wrongly declined | of those, single-hop | multi-hop | errors |',
        '|---|---|---|---|---|---|',
    ]
    for mode in modes:
        mine = [answer for answer in answers if answer.mode == mode]
        good = [answer for answer in mine if not answer.error]
        answerable = [answer for answer in good if answer.question.answerable]
        out.append(
            f'| {mode} | {_share([answer for answer in good if not answer.question.answerable])} | {_share(answerable)} | '
            + ' | '.join(
                _share([answer for answer in answerable if answer.question.hop_group == group])
                for group in ('single-hop', 'multi-hop')
            )
            + f' | {len(mine) - len(good)} |'
        )
    out += [
        '',
        'The first column should be high and the second low. Errors count in neither. '
        'This shows whether the app declines, not whether the other answers are right.',
        '',
    ]
    for title, wrong in (
        ('Answered although the books do not cover it', [a for a in answers if not a.error and not a.question.answerable and not a.declined]),
        ('Declined although the books cover it', [a for a in answers if not a.error and a.question.answerable and a.declined]),
    ):
        if wrong:
            out += [f'## {title}', '', *(f'- {answer.question.id} ({answer.mode})' for answer in wrong), '']
    return '\n'.join(out)
