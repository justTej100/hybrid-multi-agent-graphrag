"""Formulas in text: checked, never cut, and kept whole by the chunker."""

from __future__ import annotations

import pytest

from api.routers.graph import excerpt
from extraction.latex import doubt, problem, tidy, without_stop
from ingestion.chunking import MAX_CHUNK_TOKENS, chunk_pages
from ingestion.tokens import estimate_tokens
from maths import RULE, SPAN, mend, shorten, without_maths

INLINE = r'\(\frac{a}{b}\)'
DISPLAY = r'\[\sum_{i=1}^{n} x_{i}^{2} + \sqrt{y}\]'


def _chunks(text: str, **options) -> list[str]:
    return [chunk['content'] for chunk in chunk_pages([{'document_id': 'b', 'page_number': 7, 'text': text}], **options)]


@pytest.mark.parametrize('source', [r'\frac{a}{b}', r'\begin{aligned}a&=b\\c&=d\end{aligned}', r'\left(x\right)^{2}', r'\begin{align*}a&=b\end{align*}', r'\big(x\big)'])
def test_good_latex_passes(source) -> None:
    assert problem(tidy(source)) is None


@pytest.mark.parametrize('source', ['', r'\frac{a}{b', r'\left(x', r'\begin{aligned}a', r'\nosuchcommand{x}', 'price $5', r'\left\{x\right', r'P\bigm Q'])
def test_broken_latex_is_refused(source) -> None:
    assert problem(tidy(source))


def test_only_the_sentences_own_punctuation_is_taken_off() -> None:
    assert without_stop('x+y.,') == 'x+y'
    assert without_stop(r'\left\{x\right.') == r'\left\{x\right.'
    assert without_stop(r'\left\{x\right.;') == r'\left\{x\right.'


def test_an_equation_must_have_the_letters_that_are_printed() -> None:
    assert doubt(r'E = m c^{2}', 'E = mc2') is None
    assert doubt(r'F = q v B', 'E = mc2')
    assert doubt(r'E = M c^{2}', 'E = mc2')  # a capital is another symbol
    assert doubt(r'\Theta + \theta', 'Θ + θ') is None
    # One wrong letter in a long line with many right ones.
    assert doubt(r'\hat{j} = \mathrm{the~prediction~of~the~first~predictor}', 'ŷ = the prediction of the first predictor')
    assert doubt(r'E = m c^{2}', '')  # nothing to compare with


@pytest.mark.parametrize('position', range(0, 400, 23))
def test_chunks_never_cut_a_formula(position) -> None:
    words = 'leaf ' * 200
    text = words[:position] + DISPLAY + ' ' + words[position:] + INLINE + ' ' + words
    chunks = _chunks(text, chunk_size=300, chunk_overlap=60)
    for chunk in chunks:
        assert '\\' not in without_maths(chunk)
        assert len(chunk) <= 300 and estimate_tokens(chunk) <= MAX_CHUNK_TOKENS
    assert any(DISPLAY in chunk for chunk in chunks) and any(INLINE in chunk for chunk in chunks)


def test_a_formula_too_long_for_a_chunk_becomes_a_pointer_to_the_page() -> None:
    chunks = _chunks('Before. \\[' + 'x + ' * 900 + 'y\\] After.')
    assert ' '.join(chunks) == 'Before. [equation, see page 7] After.'


def test_a_long_table_repeats_its_header() -> None:
    header = '| Plant | Height |\n| --- | --- |'
    table = header + ''.join(f'\n| plant {n} | {n} cm |' for n in range(150))
    chunks = _chunks(f'Heights.\n{table}\nThe end.')
    with_rows = [chunk for chunk in chunks if '| plant' in chunk]
    assert len(with_rows) > 1 and all(header in chunk for chunk in with_rows)
    assert all(any(f'| plant {n} | {n} cm |' in chunk for chunk in chunks) for n in range(150))
    assert all(estimate_tokens(chunk) <= MAX_CHUNK_TOKENS for chunk in chunks)


def test_shortening_and_excerpts_stop_before_a_formula() -> None:
    text = f'The area is {INLINE} here.'
    assert shorten(text, 18) == 'The area is '
    assert shorten(text, 999) == text
    for limit in range(20, 300, 7):
        assert '\\' not in without_maths(excerpt(('word ' * 20 + DISPLAY + ' ') * 5, 'word', limit))


def test_backslashes_that_json_swallowed_come_back_only_in_formulas() -> None:
    assert mend('\\(\frac{1}{2} \times \nabla \rho\\)') == r'\(\frac{1}{2} \times \nabla \rho\)'
    assert mend('one\n\teq\n') == 'one\n\teq\n'
    assert SPAN.fullmatch(INLINE)


def test_every_writing_agent_has_the_rule() -> None:
    from agents import ResponseAgent, TutorAgent

    for prompt in (
        ResponseAgent.ANSWER_PROMPT, ResponseAgent.SUMMARY_PROMPT, ResponseAgent.QUIZ_PROMPT,
        ResponseAgent.FLASHCARD_PROMPT, TutorAgent.WRITE_PROMPT,
    ):  # fmt: skip
        assert any(RULE in message.prompt.template for message in prompt.messages)
    assert '{' not in RULE
