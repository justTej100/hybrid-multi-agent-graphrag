"""
ResponseAgent
-------------
Writes the student-facing draft from retrieved chunks.
- chat / summary: prose with [pN] page citations
- quiz / flashcards: structured output
"""

from typing import Callable, List

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field, field_validator


class QuizQuestion(BaseModel):
    question: str = Field(description='The quiz question text')
    choices: List[str] = Field(description='Multiple choice options, 3-5 items')
    correct_choice: int = Field(description='Zero-based index of the correct item in choices')

    @field_validator('correct_choice', mode='before')
    @classmethod
    def _choice_index(cls, value, info):
        if isinstance(value, bool):
            return 0
        if isinstance(value, int):
            return value
        text = str(value).strip()
        if text.isdigit():
            return int(text)
        choices = list((info.data or {}).get('choices') or [])
        if text in choices:
            return choices.index(text)
        return 0


class QuizSet(BaseModel):
    questions: List[QuizQuestion] = Field(description='3 quiz questions generated from the context')


class Flashcard(BaseModel):
    front: str = Field(description='The prompt shown on the front of the card')
    back: str = Field(description='The answer shown on the back of the card')
    citations: List[str] = Field(default_factory=list, description='Page tags such as [p3] that support the card')


class FlashcardSet(BaseModel):
    items: List[Flashcard] = Field(description='Flashcards generated from the context')


ANSWER_SYSTEM = (
    'You are a personal tutor. The student uploaded their textbooks. '
    'Always write a complete answer in your own words — paragraphs that explain and teach. '
    'Use the provided excerpts as your source material. '
    'Page references use [pN] where N is the page number from the source documents. '
    'Put 1-3 page refs at the end on a "References:" line — never make the whole reply '
    'just page tags. Never invent page numbers not shown in the excerpts.\n\n'
    'Context:\n{context}'
)

ANSWER_PROMPT = ChatPromptTemplate.from_messages(
    [
        ('system', ANSWER_SYSTEM),
        (
            'human',
            'Student question: {user_input}\n\n'
            'Write a helpful tutor answer in markdown.\n'
            '- Minimum 4 sentences of explanation in your own words.\n'
            '- Summarize topics clearly (bullet points if helpful).\n'
            '- End with "References:" and 1-3 page tags like [p1].\n'
            '- NEVER reply with only [pN] tags.',
        ),
    ]
)

SUMMARY_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Write a clear study summary of the material in the context. '
            'Explain the ideas in your own words. Cite pages with [pN] and end with a References line. '
            'Never invent page numbers that are not in the excerpts.\n\n'
            'Context:\n{context}',
        ),
        ('human', 'Summarize this topic: {user_input}'),
    ]
)

QUIZ_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Using ONLY the context below, write 3 multiple-choice quiz questions '
            'about the student topic. correct_choice is the index of the right option, starting at 0.\n\n'
            'Context:\n{context}',
        ),
        ('human', 'Topic: {user_input}\n\nGenerate the quiz.'),
    ]
)

FLASHCARD_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            'system',
            'Using ONLY the context below, write 4 flashcards about the student topic. '
            'Each card needs a front question, a back answer, and citations like [pN] taken from the context.\n\n'
            'Context:\n{context}',
        ),
        ('human', 'Topic: {user_input}\n\nCreate the flashcards.'),
    ]
)


def _format_context(chunks: list[dict] | None, graph_facts: list[str] | None) -> str:
    lines = []
    for chunk in chunks or []:
        text = chunk.get('text') or chunk.get('content') or ''
        lines.append(f"[p{chunk['page_number']}] {text}")
    lines.extend(graph_facts or [])
    return '\n\n'.join(lines)


def _normalize_quiz(structured: dict) -> dict:
    """Store the correct answer as an index even if the model echoed the choice text."""
    questions = []
    for item in structured.get('questions') or []:
        choices = list(item.get('choices') or [])
        correct = item.get('correct_choice')
        if isinstance(correct, str):
            try:
                correct = choices.index(correct)
            except ValueError:
                correct = 0
        elif not isinstance(correct, int):
            correct = 0
        if choices:
            correct = max(0, min(correct, len(choices) - 1))
        questions.append({**item, 'choices': choices, 'correct_choice': correct})
    return {'questions': questions}


def make_response_node(llm) -> Callable[[dict], dict]:
    """Return an async LangGraph node bound to the given LLM client."""
    answer_chain = ANSWER_PROMPT | llm | StrOutputParser()
    summary_chain = SUMMARY_PROMPT | llm | StrOutputParser()
    quiz_chain = QUIZ_PROMPT | llm.with_structured_output(QuizSet)
    flash_chain = FLASHCARD_PROMPT | llm.with_structured_output(FlashcardSet)

    async def response_agent(state: dict) -> dict:
        context = _format_context(state.get('retrieved_chunks'), state.get('retrieved_graph_facts'))
        mode = state.get('mode') or 'chat'
        payload = {'context': context, 'user_input': state['user_input']}

        structured = None
        if mode == 'quiz':
            quiz_set: QuizSet = await quiz_chain.ainvoke(payload)
            draft = quiz_set.model_dump_json(indent=2)
            structured = _normalize_quiz(quiz_set.model_dump())
        elif mode == 'flashcards':
            deck: FlashcardSet = await flash_chain.ainvoke(payload)
            draft = deck.model_dump_json(indent=2)
            structured = deck.model_dump()
        elif mode == 'summary':
            draft = await summary_chain.ainvoke(payload)
        else:
            draft = await answer_chain.ainvoke(payload)

        return {**state, 'draft_response': draft, 'structured': structured}

    return response_agent
