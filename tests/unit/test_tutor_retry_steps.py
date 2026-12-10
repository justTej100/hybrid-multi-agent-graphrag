"""A tutor retry keeps its plan, so the plan's step number must keep pointing at the same steps."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from agents.LangGraphPipeline import build_pipeline
from agents.TutorAgent import TutorPlan, later_steps
from fakes import FakeChatModel, _blob

FIRST = 'whole question\nSTEP 1: what is ridge regression\nSTEP 2: how is the penalty chosen'
AGAIN = 'whole question\nSTEP 1: something new\nSTEP 2: what is ridge regression\nSTEP 3: another thing'


class Resplitter(FakeChatModel):
    """Splits the question differently after a rejected reply."""

    refined = 0

    def _respond(self, value):
        if 'rewrite the user' in _blob(value).lower():
            self.refined += 1
            return AIMessage(content=FIRST if self.refined == 1 else AGAIN)
        return super()._respond(value)

    def structured(self, schema, value):
        answer = super().structured(schema, value)
        return answer.model_copy(update={'step': 1}) if isinstance(answer, TutorPlan) else answer


async def test_the_step_number_keeps_its_steps_on_a_retry(demo_library) -> None:
    llm = Resplitter(leaky_tutor_replies=1)
    state = {'user_input': 'q', 'mode': 'tutor', 'scope': {'type': 'library'}, 'retrieval_mode': 'vector', 'retry_count': 0}
    final = await build_pipeline(llm=llm).ainvoke(state)
    assert llm.refined == 2 and final['steps'][0] == 'something new'
    writes = [prompt for prompt in llm.seen_prompts if 'Socratic tutor talking' in prompt]
    assert len(writes) == 2
    for prompt in writes:
        assert 'these later questions: how is the penalty chosen\n' in prompt
    assert later_steps(final['steps'], final['tutor_plan']) == ['how is the penalty chosen']
