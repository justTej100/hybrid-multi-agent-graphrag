"""
ResponseAgent
-------------
Writes the student-facing draft from retrieved chunks.
- chat / summary: prose with [pN] page citations
- tutor: a Socratic reply (see TutorAgent)
- quiz / flashcards: structured output, with page tags on every item. No items means
  the books do not cover the topic
"""

import json
from typing import Callable, List

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from agents.safety import RULE as SAFETY_RULE
from agents.safety import material
from agents.TutorAgent import feedback_block, make_tutor_writer
from citations import NOT_COVERED, assign_book_labels, citation_tag, extract_citation_refs
from maths import RULE as MATHS_RULE
from maths import mend


class QuizQuestion(BaseModel):
    question: str = Field(description='The quiz question text')
    choices: List[str] = Field(description='Multiple choice options, 3-5 items')
    correct_choice: str = Field(description='The correct choice, must match one item in choices')
    citations: List[str] = Field(default_factory=list, description='Page tags of the excerpts that hold the answer')


class QuizSet(BaseModel):
    questions: List[QuizQuestion] = Field(description='Up to 3 quiz questions. Empty when the context does not cover the topic')


class Flashcard(BaseModel):
    front: str = Field(description='The prompt shown on the front of the card')
    back: str = Field(description='The answer shown on the back of the card')
    citations: List[str] = Field(default_factory=list, description='Page tags of the excerpts that support the card')


class FlashcardSet(BaseModel):
    items: List[Flashcard] = Field(description='Up to 4 flashcards. Empty when the context does not cover the topic')


NOT_COVERED_RULE = (
    'If the excerpts do not contain the answer, do not answer from your own knowledge. Reply with exactly '
    f'"{NOT_COVERED}" and one sentence on what the excerpts are about, without page tags. If they answer only '
    'part of the question, answer that part and say what is missing.'
)

ITEMS_RULE = (
    'Stay on the topic the student gives, and use nothing the context does not say. If it covers only part of the '
    'topic, write fewer {items} instead of inventing any. If it does not cover the topic at all, return an empty list. '
    'In citations, copy the tag printed at the start of each excerpt the {item} comes from, such as [pN] or [bK pN] '
    '(bK names the book when there is more than one). Never leave citations empty and never invent a tag.'
)

ANSWER_SYSTEM = (
    'You are a personal tutor. The student uploaded their textbooks. '
    'Always write a complete answer in your own words — paragraphs that explain and teach. '
    'Use the provided excerpts as your source material. '
    'Cite with the exact tag printed at the start of each excerpt, such as [pN] or [bK pN] '
    '(bK names the book when excerpts come from more than one). '
    'Put 1-3 page refs at the end on a "References:" line — never make the whole reply '
    'just page tags. Never invent page numbers not shown in the excerpts. '
    + NOT_COVERED_RULE + ' ' + MATHS_RULE + ' ' + SAFETY_RULE + '\n\n'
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
            + NOT_COVERED_RULE + ' ' + MATHS_RULE + ' ' + SAFETY_RULE + '\n\n'
            'Context:\n{context}',
        ),
        ('human', '{feedback}Summarize this topic: {user_input}'),
    ]
)

QUIZ_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Using ONLY the context below, write up to 3 multiple-choice quiz questions '
            'testing understanding of the material. '
            + ITEMS_RULE.format(items='questions', item='question') + ' ' + MATHS_RULE + ' ' + SAFETY_RULE + '\n\nContext:\n{context}',
        ),
        ('human', '{feedback}Write the quiz on this topic: {user_input}'),
    ]
)

FLASHCARD_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Using ONLY the context below, write up to 4 flashcards. Each card needs a front question, '
            'a back answer, and citations. '
            + ITEMS_RULE.format(items='cards', item='card') + ' ' + MATHS_RULE + ' ' + SAFETY_RULE + '\n\nContext:\n{context}',
        ),
        ('human', '{feedback}Write the flashcards on this topic: {user_input}'),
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
    return material('\n\n'.join(lines))


def _mended(value):
    """Structured answers with the backslashes of their formulas put back."""
    if isinstance(value, str):
        return mend(value)
    if isinstance(value, list):
        return [_mended(item) for item in value]
    return {key: _mended(item) for key, item in value.items()} if isinstance(value, dict) else value


def _tags(citations: list[str]) -> list[str]:
    """The page tags among these, each in the usual form. Models also write p3 without brackets."""
    refs = [ref for text in citations for ref in extract_citation_refs(text if '[' in text else f'[{text.strip()}]')]
    return [citation_tag(label, page) for label, page in dict.fromkeys(refs)]


def _items(key: str, answer: BaseModel | None) -> dict:
    """The questions or cards the model wrote, ready to check."""
    items = _mended(answer.model_dump())[key] if answer else []
    return {key: [{**item, 'citations': _tags(item['citations'])} for item in items]}


def make_response_node(llm, tutor_llm=None) -> Callable[[dict], dict]:
    """Return an async LangGraph node bound to the given LLM client. Tutor replies can have their own."""
    answer_chain = ANSWER_PROMPT | llm | StrOutputParser()
    summary_chain = SUMMARY_PROMPT | llm | StrOutputParser()
    quiz_chain = QUIZ_PROMPT | llm.with_structured_output(QuizSet)
    flash_chain = FLASHCARD_PROMPT | llm.with_structured_output(FlashcardSet)
    tutor_writer = make_tutor_writer(tutor_llm or llm)

    async def response_agent(state: dict) -> dict:
        chunks = state.get('retrieved_chunks')
        context = _format_context(chunks, state.get('retrieved_graph_facts'))
        mode = state.get('mode') or 'chat'
        feedback = feedback_block(state.get('eval_feedback'))
        payload = {'context': context, 'user_input': state['user_input'], 'feedback': feedback}

        structured = None
        if mode == 'quiz':
            # Without excerpts there is no page to cite, so there is nothing to ask.
            structured = _items('questions', await quiz_chain.ainvoke(payload) if chunks else None)
            draft = json.dumps(structured, indent=2, ensure_ascii=False) if structured['questions'] else NOT_COVERED
        elif mode == 'flashcards':
            structured = _items('items', await flash_chain.ainvoke(payload) if chunks else None)
            draft = json.dumps(structured, indent=2, ensure_ascii=False) if structured['items'] else NOT_COVERED
        elif mode == 'summary':
            draft = await summary_chain.ainvoke(payload)
        elif mode == 'tutor':
            draft, plan = await tutor_writer(state, context)
            return {**state, 'draft_response': draft, 'structured': None, 'tutor_plan': plan}
        else:
            draft = await answer_chain.ainvoke(payload)

        return {**state, 'draft_response': draft, 'structured': structured}

    return response_agent
