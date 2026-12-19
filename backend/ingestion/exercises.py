from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from statistics import median_low

from ingestion.furniture import LAST_LINES, strip_page_furniture

STUDY, SOLUTIONS, SKIP = 'study', 'solutions', 'skip'

_WORDS = (
    'one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen '
    'eighteen nineteen twenty'
).split()
_NUMBER = r'(\d{1,3}|[ivxl]{1,7}|' + '|'.join(sorted(_WORDS, key=len, reverse=True)) + ')'
CHAPTER_OPENING = re.compile(rf'^chapter\s+{_NUMBER}$', re.I)
CHAPTER_HEADING = re.compile(rf'^chapter\s+{_NUMBER}\s*([:.\u2013\u2014-])\s*\S', re.I)
EXERCISES_HEADING = re.compile(r'^(?:(\d{1,3})(?:\.\d{1,3})+\.?\s+)?(?:review\s+)?(?:exercises|problems|questions)$', re.I)
SOLUTIONS_HEADING = re.compile(
    r'^(?:(?P<chapter>\d{1,3})(?:\.\d{1,3})+\.?\s+|appendix\s+\w+[:.]?\s*)?'
    r'(?:(?:exercise|problem)\s+(?:solutions|answers)|answer\s+key|(?:hints\s+and\s+|selected\s+)?(?:solutions|answers)'
    r'(?:\s+(?:to|for)\s+.{0,40}(?:exercises|problems|questions))?)$',
    re.I,
)
BACK_MATTER = re.compile(r'^(?:appendix\s+\w+|index|glossary|bibliography|references)$', re.I)
PLAIN_ITEM = re.compile(r'^(\d{1,3})[.)]\s+(\S.*)$')
DOTTED_ITEM = re.compile(r'^(\d{1,3})\.(\d{1,3})[.)]?\s+(\S.*)$')
LABELLED_ITEM = re.compile(
    r'^(?:exercise|problem|question|solution|answer|q|a)\.?\s?(?:(\d{1,3})\.)?(\d{1,3})(?:[.:)]\s*(\S.*)?)?$', re.I
)
CLOSING_NOTE = re.compile(r'^(?:for\s+(?:the\s+)?)?solutions?\s+(?:to|for)\s+(?:the\s+|these\s+)?exercises?\b', re.I)
FOOTNOTE = re.compile(r'^(\d{1,2})\s+["\u201c\u2018]?([^\W\d_])')
SENTENCE_END = re.compile(r'[.!?:][)\]"\u201d\u2019]*$')
POINTER = re.compile(r'^(?:please\s+)?(?:see|refer\s+to|available\s+(?:at|in|online))\b', re.I)
WORD = re.compile(r'[a-z]{4,}')
POINTER_CHARS = 200
MAX_FOOTNOTE_LINES = 6
NEAR_HEADING = 3
OWN_QUESTION_SHARE = 0.6
ENOUGH_TO_JUDGE = 10


@dataclass
class Page:
    number: int
    text: str
    role: str = STUDY


@dataclass
class Item:
    chapter: int
    number: int
    page: int
    last_page: int
    text: str
    role: str = STUDY


@dataclass
class Solution:
    document: str
    page: int
    last_page: int
    text: str
    pointer: bool


@dataclass
class Exercise:
    chapter: int
    number: int
    page: int
    last_page: int
    question: str
    solution: Solution | None = None
    held: bool = False


@dataclass
class Result:
    exercises: list[Exercise]
    report: dict = field(default_factory=dict)


def _clean(line: str) -> str:
    return re.sub(r'\s+', ' ', line.replace('\xa0', ' ')).strip()


def _number(text: str) -> int | None:
    text = text.lower()
    if text.isdigit():
        return int(text)
    if text in _WORDS:
        return _WORDS.index(text) + 1
    value, rest = 0, text
    for sign, worth in (('xl', 40), ('l', 50), ('x', 10), ('ix', 9), ('v', 5), ('iv', 4), ('i', 1)):
        while rest.startswith(sign):
            value, rest = value + worth, rest[len(sign) :]
    return value if value and not rest and _roman(value) == text else None


def _roman(value: int) -> str:
    out = ''
    for worth, sign in ((50, 'l'), (40, 'xl'), (10, 'x'), (9, 'ix'), (5, 'v'), (4, 'iv'), (1, 'i')):
        while value >= worth:
            out, value = out + sign, value - worth
    return out


def _spare(lines: list[str], index: int, at_top: bool) -> bool:
    line = _clean(lines[index])
    if PLAIN_ITEM.match(line) or DOTTED_ITEM.match(line) or LABELLED_ITEM.match(line):
        return True
    headings = (CHAPTER_OPENING, CHAPTER_HEADING, EXERCISES_HEADING, SOLUTIONS_HEADING, BACK_MATTER)
    if not at_top or not any(pattern.match(line) for pattern in headings):
        return False
    following = [text for text in map(_clean, lines[index + 1 :]) if text]
    return line not in following[:-LAST_LINES]


def make_pages(raw: list[dict], roles: dict[int, str], default: str = STUDY) -> list[Page]:
    clean = strip_page_furniture(raw, _spare)
    return [Page(page['page_number'], page['text'], roles.get(page['page_number'], default)) for page in clean]


def _drop_footnotes(lines: list[str]) -> list[str]:
    def end_of_note(start: int) -> int | None:
        match = FOOTNOTE.match(lines[start]) if start < len(lines) else None
        if not match:
            return None
        after = '*' if match.group(2).isupper() else '+'
        marker = re.compile(rf'[^\W\d_][.,;:)\]"\u201d\u2019]{after}{match.group(1)}(?!\w)')
        for i in range(start, min(start + MAX_FOOTNOTE_LINES, len(lines))):
            if SENTENCE_END.search(lines[i]):
                rest = lines[:start] + lines[i + 1 :]
                return i + 1 if any(marker.search(line) for line in rest) else None
        return None

    first = 0
    while (end := end_of_note(first)) is not None:
        first = end
    for start in range(max(first, len(lines) - 3 * MAX_FOOTNOTE_LINES), len(lines)):
        end = start
        while (following := end_of_note(end)) is not None:
            end = following
        if end == len(lines):
            return lines[first:start]
    return lines[first:]


class _List:
    def __init__(self, chapter: int, strict: bool, last: int = 0):
        self.chapter = chapter
        self.items: list[Item] = []
        self.style: str | None = None
        self.doubtful: set[int] = set()
        self.jumped: list[int] = []
        self._strict = strict
        self._last = last
        self._inner = 0
        self._unsure: list[int] = []

    def _doubt(self) -> None:
        if self._unsure:
            self.doubtful |= {self._unsure[0] - 1, *self._unsure}
            self._unsure = []

    def takes(self, number: int, style: str) -> bool:
        if self.style not in (None, style):
            return False
        if number in self._unsure:
            self._doubt()
            return False
        if number == 1 and self._last:
            self._inner = 1
            return False
        inner = bool(self._inner) and number == self._inner + 1
        if number <= self._last:
            self._inner = number if inner else 0
            return False
        if self._strict and self._last and number != self._last + 1:
            self.jumped.append(number)
            return False
        if self._strict and not self._last and number != 1:
            self.jumped.append(number)
            return False
        if number != self._last + 1:
            self._doubt()
        if inner:
            self._unsure.append(number)
            self._inner = number
        else:
            self._unsure, self._inner = [], 0
        self.style, self._last = style, number
        return True

    def close(self, complete: bool) -> None:
        if not complete or (self._unsure and self._unsure[0] == 2):
            self._doubt()


@dataclass
class _Found:
    exercises: list[_List] = field(default_factory=list)
    solutions: list[_List] = field(default_factory=list)
    on_study_pages: int = 0


class _Reader:
    def __init__(self, manual: bool):
        self.found = _Found()
        self.manual = manual
        self.where = 'solutions' if manual else 'body'
        self.chapter: int | None = None
        self.list: _List | None = None
        self.current: Item | None = None
        self.back_label: str | None = None
        self.previous = ''
        self.role = STUDY
        self.marked = manual
        self.since_heading = NEAR_HEADING
        self.after_chapter: int | None = None
        self.loose: _List | None = None
        self.confirmed = 0

    def _enter(self, where: str, chapter: int | None) -> None:
        self.where, self.chapter, self.current, self.list = where, chapter, None, None

    def _enter_solutions(self, chapter: int | None = None) -> None:
        here = self.chapter
        self._settle_loose(None)
        self._enter('solutions', chapter)
        has_exercises = any(run.chapter == here for run in self.found.exercises)
        self.after_chapter = here if chapter is None and has_exercises else None

    def _settle_loose(self, next_chapter: int | None, end: bool = False) -> None:
        loose, self.loose = self.loose, None
        if loose is None:
            return
        if next_chapter == loose.chapter + 1 or (end and self.confirmed):
            self.found.solutions.append(loose)
            self.confirmed += 1

    def _open_chapter(self, number: int) -> None:
        self._settle_loose(number)
        leaving = self.where == 'solutions' and self.role == STUDY and number == (self.after_chapter or -1) + 1
        self.after_chapter = None
        self._enter('solutions' if self.where == 'solutions' and not leaving else 'body', number)

    def _chapter_line(self, line: str, near_top: bool, crowded: bool) -> bool:
        opening = CHAPTER_OPENING.match(line)
        heading = None if opening else CHAPTER_HEADING.match(line)
        match = opening or heading
        number = _number(match.group(1)) if match else None
        if number is None:
            return False
        if number == self.chapter:
            return bool(opening) or self.where != 'body'
        if heading and self.where == 'solutions':
            wrapped = heading.group(2) == '.' and self.current and not SENTENCE_END.search(self.previous)
            if wrapped and number != (self.chapter or 0) + 1:
                return False
        elif heading:
            expected = number == (self.chapter or 0) + 1 or (number == 1 and not self.found.exercises)
            if crowded or not near_top or not expected:
                return False
            if heading.group(2) == '.' and self.previous and not SENTENCE_END.search(self.previous):
                return False
        self._open_chapter(number)
        return True

    def _item(self, line: str) -> tuple[int, int, str, str] | None:
        chapter = self.chapter
        if chapter is None and self.where == 'solutions':
            chapter = self.after_chapter
        if match := DOTTED_ITEM.match(line):
            named = int(match.group(1))
            if self.chapter in (None, named):
                return named, int(match.group(2)), match.group(3), 'dotted'
        if (match := PLAIN_ITEM.match(line)) and chapter is not None:
            return chapter, int(match.group(1)), match.group(2), 'plain'
        if match := LABELLED_ITEM.match(line):
            named = int(match.group(1)) if match.group(1) else chapter
            starts = self.current is None or SENTENCE_END.search(self.previous)
            if named is not None and self.chapter in (None, named) and starts:
                return named, int(match.group(2)), match.group(3) or '', 'labelled'
        return None

    def _run(self, chapter: int, style: str) -> _List:
        if self.list is not None and self.list.chapter == chapter:
            return self.list
        if self.where == 'exercises':
            return _List(chapter, strict=True)
        return _List(chapter, strict=False)

    def _add(self, page: int, chapter: int, number: int, text: str, style: str) -> bool:
        run = self._run(chapter, style)
        if self.where == 'exercises' and not run.items:
            before = [item.number for other in self.found.exercises if other.chapter == chapter for item in other.items]
            if before and number == max(before) + 1:
                run = _List(chapter, strict=True, last=max(before))
        if not run.takes(number, style):
            return False
        if self.where == 'solutions' and self.role == STUDY and not self.manual:
            self.found.on_study_pages += 1
        if not run.items:
            if self.where == 'exercises':
                self.found.exercises.append(run)
            elif style != 'plain' and self.chapter is None:
                self.found.solutions.append(run)
            elif self.chapter is None:
                self.loose = run
            else:
                self.found.solutions.append(run)
        self.list = run
        self.current = Item(chapter, number, page, page, text, self.role)
        run.items.append(self.current)
        return True

    def _start_page(self, role: str, lines: list[str]) -> None:
        if role == SOLUTIONS and self.where != 'solutions' and not any(SOLUTIONS_HEADING.match(line) for line in lines):
            self._enter_solutions()
        if role == STUDY and self.role == SOLUTIONS and self.marked and self.where == 'solutions':
            after = self.after_chapter or self.chapter
            self._enter('body', after)
        self.marked = self.manual or role == SOLUTIONS
        self.role = role

    def read(self, page: Page) -> None:
        lines = [line for line in map(_clean, page.text.split('\n')) if line]
        lines = _drop_footnotes(lines)
        self._start_page(page.role, lines)
        named = {match.group(1).lower() for line in lines if (match := CHAPTER_HEADING.match(line))}
        for index, line in enumerate(lines):
            self._line(page, line, index < 3, len(named) > 1)
            self.previous = line

    def _line(self, page: Page, line: str, near_top: bool, crowded: bool) -> None:
        self.since_heading += 1
        if self._chapter_line(line, near_top, crowded):
            return
        if match := SOLUTIONS_HEADING.match(line):
            named = int(match.group('chapter')) if match.group('chapter') else None
            if self.where != 'solutions':
                self._enter_solutions(named)
            elif named is not None and named != self.chapter:
                self._enter('solutions', named)
            return
        if BACK_MATTER.match(line):
            if line.lower() != self.back_label:
                self._settle_loose(None, end=True)
                self._enter('body', None)
                self.back_label = line.lower()
            return
        if self.where != 'solutions' and (match := EXERCISES_HEADING.match(line)):
            named = int(match.group(1)) if match.group(1) else self.chapter
            if self.where != 'exercises' or named != self.chapter:
                self._enter('exercises', named)
            else:
                self.since_heading = 0
            return
        if page.role == SKIP or self.where == 'body':
            return
        if CLOSING_NOTE.match(line):
            self.current = None
            return
        found = self._item(line)
        if found:
            chapter, number, text, style = found
            if self.where == 'exercises' and number == 1 and self.list and self.since_heading <= NEAR_HEADING:
                self.list = None
            if self._add(page.number, chapter, number, text, style):
                return
        if self.current is not None:
            self.current.text = f'{self.current.text}\n{line}'.strip()
            self.current.last_page = page.number

    def finish(self) -> _Found:
        self._settle_loose(None, end=True)
        return self.found


def _read(pages: Iterable[Page], manual: bool = False) -> _Found:
    reader = _Reader(manual)
    for page in pages:
        reader.read(page)
    return reader.finish()


def _one_each(lists: list[_List], highest: dict[int, int] | None) -> tuple[dict[tuple[int, int], Item], set[tuple[int, int]]]:
    found: dict[tuple[int, int], Item] = {}
    unclear: set[tuple[int, int]] = set()
    for run in lists:
        last = run.items[-1].number if run.items else 0
        run.close(complete=highest is None or last == highest.get(run.chapter))
        unclear |= {(run.chapter, number) for number in run.doubtful}
        for item in run.items:
            key = (item.chapter, item.number)
            if key in found and found[key].text != item.text:
                unclear.add(key)
            found.setdefault(key, item)
    return found, unclear & set(found)


def _is_pointer(text: str) -> bool:
    return len(text) < POINTER_CHARS and bool(POINTER.match(text))


def _own_question_share(questions: dict[tuple[int, int], Item], solutions: dict[tuple[int, int], Item]) -> float | None:
    solved = [key for key, item in solutions.items() if key in questions and not _is_pointer(item.text)]
    words = {key: set(WORD.findall(questions[key].text.lower())) for key in solved}
    common = Counter(word for found in words.values() for word in found)
    wins = compared = 0
    for key in solved:
        said = set(WORD.findall(solutions[key].text.lower()))
        score = {
            other: sum(1 / common[word] for word in said & words[other]) for other in solved if other[0] == key[0]
        }
        own = score.pop(key)
        if score and (own or any(score.values())):
            compared += 1
            wins += own > max(score.values())
    return wins / compared if compared >= ENOUGH_TO_JUDGE else None


def _limit(texts: list[str]) -> float:
    return max(1500, 6 * median_low(map(len, texts))) if texts else 0


def match(
    book_id: str, pages: list[Page], manuals: list[tuple[str, str, list[Page]]] = (), trusted: bool = False
) -> Result:
    book = _read(pages)
    questions, unclear = _one_each(book.exercises, None)
    lists = Counter(run.chapter for run in book.exercises if run.items[0].number == 1)
    repeated = sorted(chapter for chapter, count in lists.items() if count > 1)
    unclear |= {key for key in questions if key[0] in repeated}
    highest: dict[int, int] = {}
    for chapter, number in questions:
        highest[chapter] = max(number, highest.get(chapter, 0))

    warnings: list[str] = []
    solutions: dict[tuple[int, int], Solution] = {}
    orphans: set[tuple[int, int]] = set()
    sources = [(book_id, '', book.solutions)]
    sources += [(manual_id, title, _read(manual, manual=True).solutions) for manual_id, title, manual in manuals]
    for document, title, found in sources:
        items, twice = _one_each(found, highest)
        if document == book_id:
            items = {key: item for key, item in items.items() if item.role == SOLUTIONS}
        unclear |= twice & set(questions)
        share = _own_question_share(questions, items)
        if share is not None and share < OWN_QUESTION_SHARE:
            if document != book_id and not trusted:
                warnings.append(f'"{title}" was not used: its solutions do not fit the questions. Is it for another edition?')
                continue
            warnings.append('Many solutions share few words with their question. Check some pairs.')
        if document != book_id and not items:
            warnings.append(f'No solutions were found in "{title}".')
        orphans |= {key for key in items if key not in questions}
        for key, item in items.items():
            if key in questions and key not in twice and (key not in solutions or solutions[key].pointer):
                solutions[key] = Solution(document, item.page, item.last_page, item.text, _is_pointer(item.text))

    exercises = [
        Exercise(item.chapter, item.number, item.page, item.last_page, item.text)
        for _, item in sorted(questions.items())
    ]
    for exercise in exercises:
        key = (exercise.chapter, exercise.number)
        if key not in unclear and exercise.question and solutions.get(key) and solutions[key].text:
            exercise.solution = solutions[key]
    longest_question = _limit([exercise.question for exercise in exercises])
    longest_solution = _limit([exercise.solution.text for exercise in exercises if exercise.solution])
    for exercise in exercises:
        exercise.held = len(exercise.question) > longest_question or bool(
            exercise.solution and len(exercise.solution.text) > longest_solution
        )

    if not exercises:
        warnings.append('No exercises were found.')
    if book.on_study_pages:
        warnings.append(
            f'{book.on_study_pages} solutions are on pages you study from, so the tutor could quote them. '
            'Mark those pages as Solutions to use them here.'
        )
    if repeated:
        names = ', '.join(map(str, repeated))
        warnings.append(f'Exercise numbers start again inside chapter {names}, so those are left unmatched.')
    if len(orphans) > 0.05 * (len(solutions) + len(orphans)):
        warnings.append('Many solutions have no exercise. Exercises may have been missed, or the edition differs.')
    gaps = sorted((run.chapter, number) for run in book.exercises for number in run.jumped if (run.chapter, number) not in questions)
    return Result(
        exercises,
        {
            'duplicates': [list(key) for key in sorted(unclear)],
            'orphans': [list(key) for key in sorted(orphans)],
            'gaps': [list(key) for key in gaps],
            'warnings': warnings,
        },
    )
