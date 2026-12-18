"""Maths in flashcard emails. Every card here is made up."""

from __future__ import annotations

import pytest

from mail.gmail import build_flashcards_html, build_flashcards_plain
from mail.plain_math import plain_math


@pytest.mark.parametrize(
    ('tex', 'expected'),
    [
        (r'x^2 + y_{12}', 'x² + y₁₂'),
        (r'\frac{a+b}{2}', '(a+b)/2'),
        (r'\frac{1}{x_1}', '1/x₁'),
        (r'\frac12', '1/2'),
        (r'\sqrt{x}', '√x'),
        (r'\sqrt[3]{a+b}', '∛(a+b)'),
        (r'\sqrt[n]{a}', 'a^(1/n)'),
        (r'e^{i\pi} \neq 0', 'e^(iπ) ≠ 0'),
        (r'\alpha\leq\beta', 'α ≤ β'),
        (r'\sum_{i=1}^{n} x_i', '∑ᵢ₌₁ⁿ xᵢ'),
        (r'\left( \frac{a}{b} \right)', '(a/b)'),
        (r'P(\text{rain \& wind})', 'P(rain & wind)'),
        (r'\bar{x}', 'x̄'),
        (r'90^\circ', '90°'),
        (r'\sin x', 'sin x'),
        (r'\{a, b\}', '{a, b}'),
        (r'\begin{aligned} a &= 1 \\[2pt] b &= 2 \end{aligned}', 'a = 1; b = 2'),
        (r'\begin{array}{cc} 1 & 2 \end{array}', '1 2'),
        (r'\unknown{x}', 'unknown x'),
    ],
)
def test_formulas_read_as_text(tex, expected):
    assert plain_math(rf'\({tex}\)') == expected
    assert plain_math(rf'so \[ {tex} \] holds') == f'so {expected} holds'


@pytest.mark.parametrize(
    'text',
    [
        'Seeds cost $5 and pots $12, or $x^2$ in all.',
        r'`\(x^2\)` is code',
        '```\n\\(x^2\\)\n```',
        r'broken \(\frac{1\) here',
        r'broken \(x}\) here',
        r'broken \(x^\) here',
        r'open \(x^2',
        r'empty \( \)',
        r'see \[p12\] and \[b1 p12\]',
        '[equation, see page 4] [p4]',
        '\\(' + '{' * 500 + '}' * 500 + '\\)',
    ],
)
def test_everything_else_is_untouched(text):
    assert plain_math(text) == text


def test_citations_next_to_maths_stay():
    assert plain_math(r'\(x^2\)[p12] and [b1 p12]\(y\)') == 'x²[p12] and [b1 p12]y'


def test_emails_show_readable_maths_and_stay_escaped():
    items = [{'front': r'What is \(\frac{a}{b}\) when \(a < b\)?', 'back': r'<b>Small</b>, \(\text{<img src=x>}\)'}]
    plain = build_flashcards_plain(topic='Ratios', items=items)
    assert 'Q: What is a/b when a < b?' in plain
    page = build_flashcards_html(topic='Ratios', items=items, sources=[])
    assert 'What is a/b when a &lt; b?' in page
    assert '&lt;b&gt;Small&lt;/b&gt;, &lt;img src=x&gt;' in page
    assert '<img' not in page


@pytest.mark.parametrize('bracket', ['\\(', '\\['])
def test_hundreds_of_open_brackets_do_not_keep_the_server_busy(bracket):
    from time import process_time

    hostile = f'{bracket}a' * 1600
    start = process_time()
    for _ in range(50):
        assert plain_math(hostile) == hostile
    assert process_time() - start < 2  # it was 25 seconds
