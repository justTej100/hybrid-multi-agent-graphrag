from __future__ import annotations

"""Is this LaTeX safe to show as what the book says?

A model reads each formula from a picture, and can misread one while still writing
valid LaTeX. Two checks, both without a model:

- is it well formed, with nothing but commands KaTeX knows (latex_commands.txt);
- does it hold the same letters and digits as the PDF's own text at that place.
  The PDF's order is scrambled, but its characters are right.

The second cannot see everything: a wrong sign, or a letter moved from a subscript to a superscript
passes. What fails is shown as a picture of the page instead.
"""

import re
import unicodedata
from collections import Counter
from pathlib import Path

KNOWN = frozenset((Path(__file__).parent / 'latex_commands.txt').read_text(encoding='utf-8').split())
ENVIRONMENTS = frozenset(
    'matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix smallmatrix array aligned alignedat gathered cases rcases split'.split()
)
MOST_CHARACTERS = 1500
# What may follow \left, \right and \middle.
_DELIMITERS = frozenset(
    r'( ) [ ] | / . < > \{ \} \| \langle \rangle \lvert \rvert \lVert \rVert \vert \Vert \lfloor \rfloor \lceil \rceil '
    r'\lbrace \rbrace \lbrack \rbrack \backslash \uparrow \downarrow'.split()
)

_BIG = re.compile(r'\\(?:big|Big|bigg|Bigg)[lrm]?')
_TOKEN = re.compile(r'\\[a-zA-Z]+\*?|\\.|\s+|[^\\\s]', re.DOTALL)
_TEXT_COMMAND = re.compile(r'\\(?:text|textrm|textbf|textit|textsf|texttt|mbox)\s*\{[^{}]*\}')
_GREEK = {
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε', 'varepsilon': 'ε', 'zeta': 'ζ', 'eta': 'η',
    'theta': 'θ', 'vartheta': 'θ', 'iota': 'ι', 'kappa': 'κ', 'lambda': 'λ', 'mu': 'μ', 'nu': 'ν', 'xi': 'ξ', 'pi': 'π',
    'varpi': 'π', 'rho': 'ρ', 'varrho': 'ρ', 'sigma': 'σ', 'varsigma': 'σ', 'tau': 'τ', 'upsilon': 'υ', 'phi': 'φ',
    'varphi': 'φ', 'chi': 'χ', 'psi': 'ψ', 'omega': 'ω',
}  # fmt: skip
_FUNCTIONS = frozenset(
    'log ln exp sin cos tan sec csc cot sinh cosh tanh coth arcsin arccos arctan min max sup inf lim det dim ker arg argmin '
    'argmax gcd Pr deg hom'.split()
)
_OPENING, _CLOSING = '([', ')]'


def tidy(source: str) -> str:
    r"""The same formula without the spaces and empty groups the reader leaves: `x _ { k } ^ { }` becomes `x_{k}`."""
    kept: list[str] = []

    def keep(match: re.Match[str]) -> str:
        kept.append(re.sub(r'\s*\{', '{', match.group(), count=1))
        return f'\x00{len(kept) - 1}\x00'

    # align and align* stand alone, and KaTeX takes them only there. aligned looks the same and fits everywhere.
    source = re.sub(r'\\(begin|end)\s*\{align\*?\}', r'\\\1{aligned}', source)
    source = _TEXT_COMMAND.sub(keep, source)
    out: list[str] = []
    for token in _TOKEN.findall(source):
        if token.isspace():
            continue
        if out and re.fullmatch(r'\\[a-zA-Z]+', out[-1]) and token[0].isalpha():
            out.append(' ')
        out.append(token)
    text = ''.join(out)
    text = re.sub(r'\\[hv]?phantom\{[^{}]*\}', '', text)
    for _ in range(3):
        text = re.sub(r'[_^]\{(?:\{\})*\}', '', text)
    text = re.sub(r'(?<![_^a-zA-Z}\]])\{\}', '', text)
    return re.sub('\x00(\\d+)\x00', lambda match: kept[int(match.group(1))], text).strip()


def without_stop(source: str) -> str:
    r"""The formula without the sentence's own punctuation at its end. The full stop of `\right.` is not that."""
    while source and source[-1] in '.,;: ' and not source.endswith(('\\right.', '\\,', '\\;', '\\:', '\\ ')):
        source = source[:-1]
    return source


def problem(source: str) -> str | None:
    """Why KaTeX would refuse this, or None. Stricter than KaTeX, never looser."""
    if not source.strip():
        return 'empty'
    if len(source) > MOST_CHARACTERS:
        return 'too long'
    if '$' in source or re.search(r'(?<!\\)(?:\\\\)*\\[()\[\]]', source) or re.search(r'(?<!\\)[#%]', source):
        return 'a delimiter inside'
    depth = 0
    tokens = [token for token in _TOKEN.findall(_TEXT_COMMAND.sub('x', source)) if not token.isspace()]
    for token in tokens:
        depth += (token == '{') - (token == '}')
        if depth < 0:
            return 'braces do not match'
        if token.startswith('\\') and token[1].isalpha():
            name = token[1:].rstrip('*')
            if name not in KNOWN and name not in {'begin', 'end', 'left', 'right', 'middle'}:
                return 'an unknown command'
    if depth:
        return 'braces do not match'
    if tokens[-1] in ('_', '^', '\\'):
        return 'unfinished'
    level = 0
    for token, after in zip(tokens, [*tokens[1:], '']):
        if (token in ('\\left', '\\right', '\\middle') or _BIG.fullmatch(token)) and after not in _DELIMITERS:
            return 'a missing delimiter'
        level += (token == '\\left') - (token == '\\right')
        if level < 0:
            return 'left and right do not match'
    if level:
        return 'left and right do not match'
    open_environments: list[str] = []
    for kind, name in re.findall(r'\\(begin|end)\s*\{([a-zA-Z*]*)\}', source):
        if name not in ENVIRONMENTS:
            return 'an unknown environment'
        if kind == 'begin':
            open_environments.append(name)
        elif not open_environments or open_environments.pop() != name:
            return 'environments do not match'
    if open_environments or source.count('\\begin') != len(re.findall(r'\\begin\s*\{', source)):
        return 'environments do not match'
    if '&' in tokens and '\\begin' not in tokens:
        return 'a column mark outside a table'
    # A reader that lost its way repeats itself.
    if re.search(r'(.{4,40}?)\1{7,}', re.sub(r'\s', '', source)):
        return 'it repeats itself'
    return None


def _brackets(source: str) -> tuple[int, int]:
    plain = re.sub(r'\\(?:begin|end)\s*\{[a-zA-Z*]*\}', '', source)
    return sum(plain.count(char) for char in _OPENING), sum(plain.count(char) for char in _CLOSING)


def _letters(text: str) -> Counter[str]:
    found: Counter[str] = Counter()
    for char in unicodedata.normalize('NFKC', text):
        char = unicodedata.normalize('NFKC', {'ϵ': 'ε', 'ϕ': 'φ', 'ϑ': 'θ', 'µ': 'μ', 'ς': 'σ'}.get(char, char))
        # Large operators have letters of their own in some fonts and none in others, so they do not count.
        if (char.isalnum() or char == '∞') and char not in '∑∏':
            found[char.replace('ς', 'σ')] += 1
    return found


def letters_in(source: str) -> Counter[str]:
    """The letters and digits a reader would see in this formula."""
    source = re.sub(r'\\(?:begin|end)\s*\{[a-zA-Z*]*\}(?:\s*\{[clr|\s]*\})?', ' ', source)

    def spell(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in _FUNCTIONS:
            return f' {name} '
        if name == 'infty':
            return ' ∞ '
        greek = _GREEK.get(name)
        if greek is None and (small := _GREEK.get(name.removeprefix('var').lower())):
            greek = small.upper()
        return f' {greek} ' if greek else ' '

    return _letters(re.sub(r'\\([a-zA-Z]+)', spell, source))


def agreement(source: str, page_text: str) -> float | None:
    """How much the letters agree with the PDF's own text there, 0 to 1. None when the PDF has no text there.

    A PDF often has characters it cannot name (U+FFFD, or a font's private ones). Each may be any one letter.
    """
    read, printed = letters_in(source), _letters(page_text)
    unnamed = sum(char == '\ufffd' or '\ue000' <= char <= '\uf8ff' for char in page_text)
    if not printed:
        return None
    same = sum((read & printed).values())
    lost = sum((printed - read).values())
    added = max(0, sum((read - printed).values()) - unnamed)
    return same / (same + lost + added)


def doubt(source: str, page_text: str, *, own_line: bool = True) -> str | None:
    """Why this formula must not be shown as certain, or None when it passed every check."""
    if reason := problem(source):
        return reason
    opened, closed = _brackets(source)
    if own_line and opened != closed:
        return 'brackets do not match'
    share = agreement(source, page_text)
    if share is None:
        return 'nothing to compare it with'
    # In the equations checked by eye, every right one agreed completely.
    return None if share == 1 else 'its letters differ from the page'
