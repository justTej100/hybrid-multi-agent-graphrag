from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from threading import Lock

from knowledge_graph.ranking import STOPWORDS, entity_key

CONCEPTS_PER_BOOK_PAGE = 3
MIN_CONCEPTS = 30
CONCEPTS_ON_A_PAGE = 12
LINKS_ON_A_PAGE = 15
MAX_IN_ONE_SENTENCE = 5
MAX_WORDS = 3
MAX_QUOTE = 240

_COMMON = STOPWORDS | frozenset(
    '''about above according across actual actually add additional after again against all allow allows almost along already also
    although always among amount another any appendix apply approach around author available away back bad based basic
    because become becomes been before begin being below best better big both bring build call called case cases certain
    change chapter clear close come comes common complete consider contain contains copy correct copyright could course create current
    day days decide depend depends describe described different difficult discuss done down due during each early easily
    easy effect either else end enough especially etc even ever every exactly example examples exercise exercises expect
    fact far fast few figure final finally find first five follow following follows form found four full further
    general generally get give given gives go goes going good got great had happen happens hard he help hence her here
    high his however idea immediately important include includes including instead into itself just keep kind know known
    large last later learn least left less let like likely little long look lot low made main make makes making many may
    maybe me might more moreover most much multiple must my name need needed needs never new next no non none normal not note nothing notice now
    number numbers obvious obviously occur often old once one ones only open option order original other others out over
    own page pages part particular people per perhaps place point points possible practice previous probably problem problems
    provide provides put question questions quite rather read real really reason refer regular result results right run
    said same say says second section see seem seems seen set several she should show shown shows similar simple simply since
    single small some someone something sometimes soon start state step steps still stop such suppose sure table take takes ten
    than thank them themselves therefore they thing things think third those though three through thus time times
    together too took top toward true try turn two type types typical typically under understand until up upon us useful
    user usual usually value values various very want wants was way ways well went were whether while whole whose
    within without word words work works would wrong year years yes yet'''.split()
)

_IDEA = re.compile(r'(?:tion|sion|ance|ence|ency|ancy|ity|ment|ism|ness|ysis|esis|osis|ics|logy|graphy|metry|ship)$')
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*")
_SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"(\[])')
_GAP = re.compile(r'\s+')
_DEFINED = re.compile(r"^\W*(?:an?\s+|the\s+)?(?P<name>[A-Za-z][\w\- ]{2,60}?)\s+(?:is|are)\s+(?:an?|the|any|called|defined)\b", re.IGNORECASE)
_NAMED = re.compile(r'\b(?:called|known as|referred to as|defined as)\s+(?:an?\s+|the\s+)?(?P<name>[A-Za-z][\w\-]+(?: [a-z][\w\-]+)?)')


@dataclass(frozen=True)
class Vocabulary:
    names: dict[str, str]
    pages: dict[str, int]
    definitions: dict[str, str]
    size: int


def _sentences(text: str) -> list[str]:
    text = re.sub(r'(?<=[a-z])(?:\u00ad|[-\u2010]\s*\n)\s*(?=[a-z])', '', text).replace('\u2010', '-')
    paragraphs = re.split(r'\n\s*\n', text)
    return [
        sentence for part in paragraphs for sentence in _SENTENCE_END.split(' '.join(part.split())) if sentence.strip()
    ]


def _phrases(sentence: str) -> list[tuple[str, str, bool]]:
    runs: list[list[re.Match]] = [[]]
    last = None
    for match in _WORD.finditer(sentence):
        if last is not None and not _GAP.fullmatch(sentence[last.end() : match.start()]):
            runs.append([])
        last = match
        word = match.group()
        if word.lower() in _COMMON or word.lower().endswith('ly') or (len(word) < 3 and not word.isupper()) or len(word) < 2:
            runs.append([])
        else:
            runs[-1].append(match)
    first = _WORD.search(sentence)
    found = []
    for run in runs:
        for size in range(1, MAX_WORDS + 1):
            for start in range(len(run) - size + 1):
                part = run[start : start + size]
                written = sentence[part[0].start() : part[-1].end()]
                capital = all(
                    any(letter.isupper() for letter in (word.group() if word is not first else word.group()[1:]))
                    for word in part
                )
                if part[0] is first and not any(letter.isupper() for letter in first.group()[1:]):
                    written = written[0].lower() + written[1:]
                found.append((entity_key(written), written, capital))
    return found


def _definitions(sentence: str) -> list[tuple[str, bool]]:
    found = [(match.group('name'), False) for match in _NAMED.finditer(sentence)]
    if match := _DEFINED.match(sentence):
        found.append((match.group('name'), True))
    return [(entity_key(name), whole) for name, whole in found]


@lru_cache(maxsize=3)
def _read_book(pages: tuple[str, ...]) -> Vocabulary:
    counts: Counter[str] = Counter()
    capitals: Counter[str] = Counter()
    on_pages: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    definitions: dict[str, str] = {}
    introduced: set[str] = set()
    for page in pages:
        here = set()
        for sentence in _sentences(page):
            for key, written, capital in _phrases(sentence):
                counts[key] += 1
                capitals[key] += capital
                spellings[key][written] += 1
                here.add(key)
            for key, whole in _definitions(sentence):
                introduced.add(key)
                if whole and len(sentence) <= MAX_QUOTE:
                    definitions.setdefault(key, sentence)
        on_pages.update(here)

    total = max(1, len(pages))
    enough = 3 if total >= 20 else min(2, total)
    scores: dict[str, float] = {}
    for key, count in counts.items():
        words = key.split()
        name = capitals[key] * 2 > count
        if on_pages[key] < enough or len(key) < 2 or (total >= 20 and on_pages[key] > total * 0.5):
            continue
        if len(words) == 1 and not (name or key in introduced or '-' in key or _IDEA.search(key)):
            continue
        rarity = math.log(1 + total / on_pages[key])
        scores[key] = (1 + math.log(count)) * rarity * (1 + 0.5 * (len(words) - 1)) * (2 if key in introduced else 1)

    for key in list(scores):
        words = key.split()
        for size in range(1, len(words)):
            for start in range(len(words) - size + 1):
                piece = entity_key(' '.join(words[start : start + size]))
                if piece in scores and counts[piece] <= counts[key] * 1.2:
                    del scores[piece]

    limit = max(MIN_CONCEPTS, CONCEPTS_PER_BOOK_PAGE * total)
    kept = sorted(scores, key=lambda key: (-scores[key], key))[:limit]
    return Vocabulary(
        names={key: min(spellings[key], key=lambda name: (-spellings[key][name], name)) for key in kept},
        pages={key: on_pages[key] for key in kept},
        definitions={key: definitions[key] for key in kept if key in definitions},
        size=total,
    )


class FreeExtractor:
    builder = 'free'

    def __init__(self) -> None:
        self._lock = Lock()

    def extract(self, text: str, title: str = '', pages: tuple[str, ...] = ()) -> dict:
        with self._lock:
            vocabulary = _read_book(pages or (text,))
        counts: Counter[str] = Counter()
        links: dict[tuple[str, str], list[str]] = defaultdict(list)
        for sentence in _sentences(text):
            here = {key for key, *_ in _phrases(sentence) if key in vocabulary.names}
            keys = sorted(key for key in here if not any(key != other and f' {key} ' in f' {other} ' for other in here))
            counts.update(keys)
            if 2 <= len(keys) <= MAX_IN_ONE_SENTENCE:
                for pair in combinations(keys, 2):
                    links[pair].append(sentence)

        def weight(key: str) -> float:
            return math.log(1 + vocabulary.size / vocabulary.pages[key])

        best = sorted(counts, key=lambda key: (-counts[key] * weight(key), key))[:CONCEPTS_ON_A_PAGE]
        pairs = [pair for pair in links if pair[0] in best and pair[1] in best]
        pairs.sort(key=lambda pair: (-len(links[pair]) * (weight(pair[0]) + weight(pair[1])), pair))
        return {
            'entities': [
                {
                    'name': vocabulary.names[key],
                    'type': 'concept',
                    'description': vocabulary.definitions.get(key, ''),
                }
                for key in best
            ],
            'relationships': [
                {
                    'source': vocabulary.names[source],
                    'target': vocabulary.names[target],
                    'type': 'RELATED_TO',
                    'evidence': min(links[source, target], key=len)[:MAX_QUOTE],
                }
                for source, target in pairs[:LINKS_ON_A_PAGE]
            ],
        }
