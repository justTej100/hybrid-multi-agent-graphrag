"""Turn LaTeX into readable plain text, because mail clients cannot run KaTeX.

Maths is ``\\( ... \\)`` or ``\\[ ... \\]``; a dollar sign is ordinary text and code is
left alone, as on the website (frontend/src/rich/splitMath.ts). The result is
plain text: callers escape it before putting it in HTML.
"""

from __future__ import annotations

import re
import unicodedata

_MATHS = re.compile(
    r'```.*?(?:```|\Z)'  # fenced code
    r'|(?<!`)(?P<ticks>`+)(?!`)(?:(?!\n[ \t]*\n).)*?(?<!`)(?P=ticks)(?!`)'  # code span
    r'|\\\((?P<inline>(?:(?!\n[ \t]*\n)(?:\\[^)]|[^\\]))+)\\\)'
    r'|\\\[(?P<display>(?:\\[^\]]|[^\\])+)\\\]'
    r'|\\.',
    re.DOTALL,
)
_TOKEN = re.compile(r'\\[A-Za-z]+\*?|\\.|\s+|.', re.DOTALL)
_MAX_LENGTH = 4000
_MAX_DEPTH = 40
_MAX_FORMULAS = 100

_SYMBOLS = {
    'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ', 'epsilon': 'ε', 'varepsilon': 'ε', 'zeta': 'ζ',
    'eta': 'η', 'theta': 'θ', 'vartheta': 'ϑ', 'iota': 'ι', 'kappa': 'κ', 'lambda': 'λ', 'mu': 'μ', 'nu': 'ν',
    'xi': 'ξ', 'pi': 'π', 'rho': 'ρ', 'sigma': 'σ', 'tau': 'τ', 'upsilon': 'υ', 'phi': 'φ', 'varphi': 'φ',
    'chi': 'χ', 'psi': 'ψ', 'omega': 'ω', 'Gamma': 'Γ', 'Delta': 'Δ', 'Theta': 'Θ', 'Lambda': 'Λ', 'Xi': 'Ξ',
    'Pi': 'Π', 'Sigma': 'Σ', 'Phi': 'Φ', 'Psi': 'Ψ', 'Omega': 'Ω',
    'sum': '∑', 'prod': '∏', 'int': '∫', 'iint': '∬', 'oint': '∮', 'partial': '∂', 'nabla': '∇', 'infty': '∞',
    'cdot': '·', 'bullet': '•', 'circ': '∘', 'prime': '′', 'dagger': '†', 'ell': 'ℓ', 'hbar': 'ℏ', 'emptyset': '∅',
    'forall': '∀', 'exists': '∃', 'neg': '¬', 'angle': '∠', 'degree': '°', 'top': '⊤', 'bot': '⊥',
    'dots': '…', 'ldots': '…', 'cdots': '⋯', 'vdots': '⋮', 'ddots': '⋱', 'colon': ':',
    'langle': '⟨', 'rangle': '⟩', 'lfloor': '⌊', 'rfloor': '⌋', 'lceil': '⌈', 'rceil': '⌉',
    'vert': '|', 'mid': ' | ', 'Vert': '‖', 'lvert': '|', 'rvert': '|', 'lVert': '‖', 'rVert': '‖',
    'lbrace': '{', 'rbrace': '}', 'backslash': '\\',
}  # fmt: skip
_OPERATORS = {
    'times': '×', 'div': '÷', 'pm': '±', 'mp': '∓', 'ast': '∗', 'star': '⋆', 'oplus': '⊕', 'otimes': '⊗',
    'le': '≤', 'leq': '≤', 'ge': '≥', 'geq': '≥', 'ne': '≠', 'neq': '≠', 'll': '≪', 'gg': '≫', 'approx': '≈',
    'equiv': '≡', 'sim': '∼', 'simeq': '≃', 'cong': '≅', 'propto': '∝', 'perp': '⊥', 'parallel': '∥',
    'in': '∈', 'notin': '∉', 'ni': '∋', 'subset': '⊂', 'subseteq': '⊆', 'supset': '⊃', 'supseteq': '⊇',
    'cup': '∪', 'cap': '∩', 'setminus': '∖', 'land': '∧', 'wedge': '∧', 'lor': '∨', 'vee': '∨',
    'to': '→', 'rightarrow': '→', 'leftarrow': '←', 'leftrightarrow': '↔', 'mapsto': '↦', 'longrightarrow': '⟶',
    'Rightarrow': '⇒', 'implies': '⇒', 'Leftarrow': '⇐', 'Leftrightarrow': '⇔', 'iff': '⇔',
}  # fmt: skip
_SPACES = {'quad', 'qquad', ',', ';', ':', ' ', '>', 'enspace', 'thinspace', '\n'}
_IGNORED = {
    'left', 'right', 'middle', 'big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr',
    'displaystyle', 'textstyle', 'scriptstyle', 'limits', 'nolimits', 'nonumber', 'hline', '!',
}  # fmt: skip
_WRAPPERS = {
    'mathrm', 'mathbf', 'mathit', 'mathsf', 'mathtt', 'mathcal', 'mathbb', 'mathfrak', 'mathscr', 'boldsymbol',
    'bm', 'operatorname', 'operatorname*', 'boxed', 'underline', 'underbrace', 'overbrace',
}  # fmt: skip
_TEXT = {'text', 'textbf', 'textit', 'textrm', 'textsf', 'texttt', 'mbox'}
_ACCENTS = {
    'bar': '\u0304', 'overline': '\u0304', 'hat': '\u0302', 'widehat': '\u0302', 'tilde': '\u0303',
    'widetilde': '\u0303', 'vec': '\u20d7', 'dot': '\u0307', 'ddot': '\u0308',
}  # fmt: skip
_SUPER = dict(zip('0123456789+-−=()abcdefghijklmnoprstuvwxyzTβγδθ′', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵀᵝᵞᵟᶿ′'))
_SUB = dict(zip('0123456789+-−=()aehijklmnoprstuvxβγρφχ', '₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓᵦᵧᵨᵩᵪ'))


class _Unreadable(ValueError):
    """The LaTeX is broken, so the source is shown instead."""


class _Reader:
    def __init__(self, tex: str) -> None:
        self.tokens = _TOKEN.findall(tex)
        self.at = 0
        self.depth = 0

    def peek(self) -> str | None:
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def skip_space(self) -> None:
        while (token := self.peek()) is not None and token.isspace():
            self.at += 1

    def sequence(self, end: str | None = None) -> str:
        """Everything up to `end`, or to the end of the formula."""
        self.depth += 1
        if self.depth > _MAX_DEPTH:
            raise _Unreadable
        out: list[str] = []
        while (token := self.peek()) != end:
            if token is None or token == '}':
                raise _Unreadable
            out.append(self.item())
        if end is not None:
            self.at += 1
        self.depth -= 1
        return ''.join(out)

    def argument(self) -> str:
        self.skip_space()
        token = self.peek()
        if token is None or token in '}^_&':
            raise _Unreadable
        return self.item().strip()

    def raw_argument(self) -> str:
        """The words inside \\text{...} or \\begin{...}, spaces kept."""
        self.skip_space()
        if self.peek() != '{':
            raise _Unreadable
        depth, start = 0, self.at + 1
        while (token := self.peek()) is not None:
            self.at += 1
            depth += {'{': 1, '}': -1}.get(token, 0)
            if depth == 0:
                words = ''.join(self.tokens[start : self.at - 1])
                return re.sub(r'\\([^A-Za-z])', r'\1', words)
        raise _Unreadable

    def option(self) -> str | None:
        self.skip_space()
        if self.peek() != '[':
            return None
        self.at += 1
        return self.sequence(']').strip()

    def item(self) -> str:
        token = self.tokens[self.at]
        self.at += 1
        if token == '{':
            return self.sequence('}')
        if token in ('^', '_'):
            return _script(self.argument(), token)
        if token.isspace() or token in ('~', '&'):
            return ' '
        if token == "'":
            return '′'
        if not token.startswith('\\'):
            return token
        return self.command(token[1:])

    def command(self, name: str) -> str:
        if name in _SYMBOLS:
            return _SYMBOLS[name]
        if name in _OPERATORS:
            return f' {_OPERATORS[name]} '
        if name in _SPACES:
            return ' '
        if name in _IGNORED:
            if name in ('left', 'right') and self.peek() == '.':
                self.at += 1  # \left. is an invisible bracket
            return ''
        if name in ('frac', 'dfrac', 'tfrac', 'cfrac'):
            top, bottom = self.argument(), self.argument()
            return f'{_group(top)}/{_group(bottom)}'
        if name in ('binom', 'dbinom', 'tbinom'):
            return f'C({self.argument()}, {self.argument()})'
        if name == 'sqrt':
            root = self.option()
            body = self.argument()
            mark = {None: '√', '2': '√', '3': '∛', '4': '∜'}.get(root)
            if mark is None:
                return f'{_group(body)}^(1/{root})'
            return f'{mark}{body}' if len(body) == 1 else f'{mark}({body})'
        if name in _TEXT:
            return self.raw_argument()
        if name in _WRAPPERS:
            return self.argument()
        if name in _ACCENTS:
            body = self.argument()
            return body + _ACCENTS[name] if len(body) == 1 else f'{name}({body})'
        if name == 'begin':
            kind = self.raw_argument()
            if kind == 'array':
                self.raw_argument()  # column layout
            return ''
        if name == 'end':
            self.raw_argument()
            return ''
        if name == '\\':
            self.option()  # row spacing
            return '; '
        # \{ and \% are the character; \sin and anything unknown keep their name.
        return f' {name.rstrip("*")} ' if name[0].isalpha() else name


def _group(text: str) -> str:
    """Brackets around anything that would read wrongly beside a slash."""
    return text if re.fullmatch(r'[\w.′\u0300-\u036f\u20d7⁰¹²³⁴-ⁿ₀-ₜ]+', text) else f'({text})'


def _script(text: str, mark: str) -> str:
    table = _SUPER if mark == '^' else _SUB
    if text in ('∘', '°') and mark == '^':
        return '°'
    if text and all(char in table for char in text):
        return ''.join(table[char] for char in text)
    return f'{mark}{text}' if len(text) == 1 else f'{mark}({text})'


def _read(tex: str) -> str:
    text = _Reader(tex).sequence()
    text = re.sub(r'\s+', ' ', text)
    text = re.sub(r'(?<=[(\[{]) | (?=[)\]},;])', '', text)
    return unicodedata.normalize('NFC', text).strip(' ;')


def plain_math(text: str) -> str:
    """Replace each formula in `text`. One that cannot be read stays as it was written."""
    # Each bracket that never closes is searched for to the end of the text. Hundreds of them only occur in an attack.
    if max(text.count('\\('), text.count('\\[')) > _MAX_FORMULAS:
        return text

    def swap(match: re.Match[str]) -> str:
        tex = match['inline'] or match['display']
        if not tex or not tex.strip() or len(tex) > _MAX_LENGTH:
            return match[0]
        if match['display'] and re.fullmatch(r'\s*(?:b\d+\s+)?p\d+\s*', tex):
            return match[0]  # a page citation with escaped brackets
        try:
            return _read(tex) or match[0]
        except _Unreadable:
            return match[0]

    return _MATHS.sub(swap, text)
