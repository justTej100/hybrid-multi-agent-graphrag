from __future__ import annotations

"""Stand-ins for the LLM, embedder, graph extractor, and PDF bytes."""

import hashlib
import math
import re

import fitz
from langchain_core.messages import AIMessage
from langchain_core.runnables import Runnable

from agents.EvalAgent import EvalResult
from agents.ResponseAgent import Flashcard, FlashcardSet, QuizQuestion, QuizSet
from agents.TutorAgent import LeakCheck, TutorPlan

ANSWER = (
    'Variance measures how far a set of numbers is spread out from their average value. '
    'A small variance means the values cluster tightly around the mean, while a large variance means they are more dispersed. '
    'In a textbook this idea is used to compare consistency across samples and to build standard deviation. '
    'You can think of it as the average squared distance from the mean, which stays positive and emphasizes larger gaps.'
)


def _blob(value) -> str:
    if hasattr(value, 'to_messages'):
        parts = []
        for message in value.to_messages():
            content = message.content
            if isinstance(content, list):
                content = ' '.join(str(part) for part in content)
            parts.append(str(content))
        return '\n'.join(parts)
    if isinstance(value, list):
        return '\n'.join(str(getattr(message, 'content', message)) for message in value)
    return str(value)


def _first_tag(prompt) -> list[str]:
    """The tag of the first excerpt in the prompt, as an honest model would cite it."""
    return re.findall(r'\[(?:b\d+ )?p\d+\]', _blob(prompt))[:1]


class _Structured(Runnable):
    def __init__(self, parent: 'FakeChatModel', schema):
        self.parent = parent
        self.schema = schema

    def invoke(self, input, config=None, **kwargs):
        return self.parent.structured(self.schema, input)

    async def ainvoke(self, input, config=None, **kwargs):
        return self.parent.structured(self.schema, input)


class FakeChatModel(Runnable):
    """Scripted chat model that satisfies the pipeline's LCEL and tool calls."""

    def __init__(self, *, bad_answers: int = 0, fail_grounding: int = 0, leaky_tutor_replies: int = 0, tutor_move: str = 'ask', bad_quiz: int = 0):
        self.bad_answers = bad_answers
        self.fail_grounding = fail_grounding
        self.leaky_tutor_replies = leaky_tutor_replies
        self.tutor_move = tutor_move
        self.bad_quiz = bad_quiz
        self.tutor_says: str | None = None  # a fixed tutor reply
        self.answer_calls = 0
        self.grounding_calls = 0
        self.quiz_calls = 0
        self.tutor_writes = 0
        self.leak_checks = 0
        self.seen_prompts: list[str] = []

    def bind_tools(self, tools, **kwargs):
        return self

    def with_structured_output(self, schema, **kwargs):
        return _Structured(self, schema)

    def invoke(self, input, config=None, **kwargs):
        return self._respond(input)

    async def ainvoke(self, input, config=None, **kwargs):
        return self._respond(input)

    def structured(self, schema, value):
        name = getattr(schema, '__name__', '')
        if name == 'EvalResult':
            self.grounding_calls += 1
            passed = self.grounding_calls > self.fail_grounding
            explanation = 'Grounded in the excerpts.' if passed else 'Not grounded in the excerpts.'
            return EvalResult(
                passed=passed,
                score=1.0 if passed else 0.2,
                claims_checked=2,
                claims_grounded=2 if passed else 0,
                ungrounded_claims=[] if passed else ['unsupported claim'],
                explanation=explanation,
            )
        if name == 'TutorPlan':
            return TutorPlan(
                target_idea='Variance is the average squared distance from the mean.',
                student_state='new_topic',
                move=self.tutor_move,
                hint_level=0,
                fallback_question='What do you think it would mean for data to be spread out?',
                rationale='Start by drawing out what the student knows.',
            )
        if name == 'LeakCheck':
            self.leak_checks += 1
            leaked = self.tutor_writes <= self.leaky_tutor_replies
            return LeakCheck(reveals_target=leaked, explanation='Gave the answer away.' if leaked else 'Only asks.')
        if name == 'QuizSet':
            self.quiz_calls += 1
            if self.quiz_calls <= self.bad_quiz:
                return QuizSet(questions=[QuizQuestion(question='Bad?', choices=['a', 'b', 'c'], correct_choice='z')])
            return QuizSet(
                questions=[
                    QuizQuestion(
                        question=f'Question {index} about variance?',
                        choices=['spread', 'location', 'color'],
                        correct_choice='spread',
                        citations=_first_tag(value),
                    )
                    for index in range(1, 4)
                ]
            )
        if name == 'FlashcardSet':
            return FlashcardSet(
                items=[
                    Flashcard(
                        front='What is variance?',
                        back='A measure of spread.',
                        citations=_first_tag(value),
                    )
                ]
            )
        raise AssertionError(f'Unexpected structured schema {name}')

    def _respond(self, value):
        blob = _blob(value)
        lowered = blob.lower()
        self.seen_prompts.append(blob)
        if self.tutor_says is not None and 'socratic tutor' in lowered:
            self.tutor_writes += 1
            return AIMessage(content=self.tutor_says)
        if 'socratic tutor' in lowered:
            self.tutor_writes += 1
            if self.tutor_writes <= self.leaky_tutor_replies:
                return AIMessage(content='Variance is the average squared distance from the mean.')
            return AIMessage(content='What do you already know about how far values sit from their average?')
        if 'which tool' in lowered:
            query = blob.split('Query:', 1)[-1].strip()
            return AIMessage(
                content='',
                tool_calls=[
                    {'name': 'vector_search', 'args': {'query': query}, 'id': 'call-vector', 'type': 'tool_call'},
                    {'name': 'graph_search', 'args': {'query': query}, 'id': 'call-graph', 'type': 'tool_call'},
                ],
            )
        if 'rewrite the user' in lowered:
            return AIMessage(content='variance spread of data')

        self.answer_calls += 1
        if self.answer_calls <= self.bad_answers:
            return AIMessage(content='[p1]')
        pages = re.findall(r'\[p(\d+)\]', blob)
        if not pages:
            return AIMessage(content=ANSWER)
        return AIMessage(content=f'{ANSWER}\n\nReferences: [p{pages[0]}]')


class HashEmbedder:
    """Bag-of-tokens embedding so pgvector retrieval works without Cloudflare."""

    dim = 768
    model = 'hash-embedder'

    def neurons(self, texts: list[str]) -> float:
        return 0.0

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in re.findall(r'[a-z0-9]+', text.lower()):
            digest = hashlib.md5(token.encode()).hexdigest()
            vector[int(digest, 16) % self.dim] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def embed_documents(self, texts: list[str], title: str = '') -> list[list[float]]:
        return [self.embed_query(text) for text in texts]


class FakeGraphExtractor:
    """Returns a fixed statistics graph so ingestion can fill the graph without DeepSeek."""

    def extract(self, text: str, title: str = '') -> dict:
        return {
            'entities': [
                {'name': 'variance', 'type': 'concept', 'description': 'spread of data'},
                {'name': 'data', 'type': 'concept', 'description': 'observations'},
            ],
            'relationships': [
                {
                    'source': 'variance',
                    'target': 'data',
                    'type': 'ESTIMATES',
                    'evidence': (text or '')[:120],
                }
            ],
        }


def word(number: int) -> str:
    """A made-up word for each number. Sample pages that differ only by digits would look like page footers."""
    return ''.join('bdfgklmnpr'[int(digit)] + 'aeiou'[int(digit) % 5] for digit in str(number))


def make_pdf(*pages: str) -> bytes:
    """A PDF with one page per text."""
    document = fitz.open()
    for text in pages:
        document.new_page().insert_text((72, 72), text)
    payload = document.tobytes()
    document.close()
    return payload
