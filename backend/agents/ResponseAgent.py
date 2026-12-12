"""
ResponseAgent
-------------
Writes the student-facing draft from retrieved chunks.
- chat / summary: prose with [pN] page citations
- tutor: a Socratic reply (see TutorAgent)
- quiz / flashcards: structured output
"""

from typing import Callable, List

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from agents.TutorAgent import feedback_block, make_tutor_writer
from citations import NOT_COVERED, assign_book_labels, citation_tag
from maths import RULE as MATHS_RULE
from maths import mend


class QuizQuestion(BaseModel):
    question: str = Field(description='The quiz question text')
    choices: List[str] = Field(description='Multiple choice options, 3-5 items')
    correct_choice: str = Field(description='The correct choice, must match one item in choices')


class QuizSet(BaseModel):
    questions: List[QuizQuestion] = Field(description='3 quiz questions generated from the context')


class Flashcard(BaseModel):
    front: str = Field(description='The prompt shown on the front of the card')
    back: str = Field(description='The answer shown on the back of the card')
    citations: List[str] = Field(default_factory=list, description='Page tags such as [p3] that support the card')


class FlashcardSet(BaseModel):
    items: List[Flashcard] = Field(description='Flashcards generated from the context')


NOT_COVERED_RULE = (
    'If the excerpts do not contain the answer, do not answer from your own knowledge. Reply with exactly '
    f'"{NOT_COVERED}" and one sentence on what the excerpts are about, without page tags. If they answer only '
    'part of the question, answer that part and say what is missing.'
)

ANSWER_SYSTEM = (
    'You are a personal tutor. The student uploaded their textbooks. '
    'Always write a complete answer in your own words — paragraphs that explain and teach. '
    'Use the provided excerpts as your source material. '
    'Cite with the exact tag printed at the start of each excerpt, such as [pN] or [bK pN] '
    '(bK names the book when excerpts come from more than one). '
    'Put 1-3 page refs at the end on a "References:" line — never make the whole reply '
    'just page tags. Never invent page numbers not shown in the excerpts. '
    + NOT_COVERED_RULE + ' ' + MATHS_RULE + '\n\n'
    'Context:\n{context}'
)

ANSWER_PROMPT = ChatPromptTemplate.from_messages(
    [
        ('system', ANSWER_SYSTEM),
        (
            'human',
            '{feedback}'
            'Student question: {user_input}\n\n'
            'Write a helpful tutor answer in markdown.\n'
            '- Minimum 4 sentences of explanation in your own words.\n'
            '- Summarize topics clearly (bullet points if helpful).\n'
            '- End with "References:" and 1-3 tags copied exactly from the excerpts, like [p1] or [b2 p1].\n'
            '- NEVER reply with only [pN] tags.\n'
            f'- The only exception: "{NOT_COVERED}" when the excerpts do not hold the answer.',
        ),
    ]
)

SUMMARY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Write a clear study summary of the material in the context. '
            'Explain the ideas in your own words. Cite pages with [pN] and end with a References line. '
            'Never invent page numbers that are not in the excerpts. '
            + NOT_COVERED_RULE + ' ' + MATHS_RULE + '\n\n'
            'Context:\n{context}',
        ),
        ('human', '{feedback}Summarize this topic: {user_input}'),
    ]
)

QUIZ_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Using ONLY the context below, write 3 multiple-choice quiz questions '
            'testing understanding of the material. ' + MATHS_RULE + '\n\nContext:\n{context}',
        ),
        ('human', '{feedback}Generate the quiz.'),
    ]
)

FLASHCARD_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Using ONLY the context below, write 4 flashcards. Each card needs a front question, '
            'a back answer, and citations like [pN] taken from the context. ' + MATHS_RULE + '\n\nContext:\n{context}',
        ),
        ('human', '{feedback}Create the flashcards.'),
    ]
)


def _format_context(chunks: list[dict] | None, graph_facts: list[str] | None) -> str:
    """Excerpts tagged for citation. Tags carry a book label only when several books appear."""
    labels = assign_book_labels(chunks or [])
    label_of = {document_id: label for label, document_id in labels.items()}
    multiple = len(labels) > 1
    lines = []
    for chunk in chunks or []:
        text = chunk.get('text') or chunk.get('content') or ''
        label = label_of.get(str(chunk.get('document_id') or '')) if multiple else None
        lines.append(f"{citation_tag(label, chunk['page_number'])} {text}")
    lines.extend(graph_facts or [])
    return '\n\n'.join(lines)


def _mended(value):
    """Structured answers with the backslashes of their formulas put back."""
    if isinstance(value, str):
        return mend(value)
    if isinstance(value, list):
        return [_mended(item) for item in value]
    return {key: _mended(item) for key, item in value.items()} if isinstance(value, dict) else value


def make_response_node(llm, tutor_llm=None) -> Callable[[dict], dict]:
    """Return an async LangGraph node bound to the given LLM client. Tutor replies can have their own."""
    answer_chain = ANSWER_PROMPT | llm | StrOutputParser()
    summary_chain = SUMMARY_PROMPT | llm | StrOutputParser()
    quiz_chain = QUIZ_PROMPT | llm.with_structured_output(QuizSet)
    flash_chain = FLASHCARD_PROMPT | llm.with_structured_output(FlashcardSet)
    tutor_writer = make_tutor_writer(tutor_llm or llm)

    async def response_agent(state: dict) -> dict:
        context = _format_context(state.get('retrieved_chunks'), state.get('retrieved_graph_facts'))
        mode = state.get('mode') or 'chat'
        feedback = feedback_block(state.get('eval_feedback'))
        payload = {'context': context, 'user_input': state['user_input'], 'feedback': feedback}

        structured = None
        if mode == 'quiz':
            quiz_set: QuizSet = await quiz_chain.ainvoke({'context': context, 'feedback': feedback})
            quiz_set = QuizSet(**_mended(quiz_set.model_dump()))
            draft = quiz_set.model_dump_json(indent=2)
            structured = quiz_set.model_dump()
        elif mode == 'flashcards':
            deck: FlashcardSet = await flash_chain.ainvoke({'context': context, 'feedback': feedback})
            deck = FlashcardSet(**_mended(deck.model_dump()))
            draft = deck.model_dump_json(indent=2)
            structured = deck.model_dump()
        elif mode == 'summary':
            draft = await summary_chain.ainvoke(payload)
        elif mode == 'tutor':
            draft, plan = await tutor_writer(state, context)
            return {**state, 'draft_response': draft, 'structured': None, 'tutor_plan': plan}
        else:
            draft = await answer_chain.ainvoke(payload)

        return {**state, 'draft_response': draft, 'structured': structured}

    return response_agent
