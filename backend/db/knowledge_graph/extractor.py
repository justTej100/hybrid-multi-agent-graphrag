# backend/db/knowledge_graph/extractor.py

from __future__ import annotations

import json
import re

from openai import OpenAI

from config import DEEPSEEK_BASE_URL, DEEPSEEK_EXTRA_BODY, deepseek_model


SYSTEM_PROMPT = """
You are extracting a knowledge graph from a statistics textbook.

Identify important statistical concepts and relationships.

Return ONLY valid JSON in this format:

{
    "entities": [
        {
            "name": "...",
            "type": "...",
            "description": "..."
        }
    ],
    "relationships": [
        {
            "source": "...",
            "target": "...",
            "type": "...",
            "evidence": "..."
        }
    ]
}

Focus on meaningful statistical relationships.

Examples of relationship types:

- IS_A
- USED_FOR
- EXTENDS
- REQUIRES
- RELATED_TO
- ESTIMATES
- ASSUMES
- COMPARED_WITH
- APPLIED_TO

Use full concept names (for example "ridge regression", not "it" or "R").
Do not create relationships that are not supported by the text.
"""

_FENCE = re.compile(r'^```(?:json)?\s*|\s*```$', re.IGNORECASE)


def parse_graph_json(content: str | None) -> dict:
    """Parse model output into {'entities': [...], 'relationships': [...]}.

    Tolerates code fences and surrounding prose. Returns an empty graph when
    nothing usable is found, so one bad page never aborts an upload.
    """
    empty = {'entities': [], 'relationships': []}
    text = _FENCE.sub('', (content or '').strip()).strip()
    if not text:
        return empty
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find('{'), text.rfind('}')
        if start == -1 or end <= start:
            return empty
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return empty
    if not isinstance(data, dict):
        return empty
    entities = data.get('entities')
    relationships = data.get('relationships')
    return {
        'entities': entities if isinstance(entities, list) else [],
        'relationships': relationships if isinstance(relationships, list) else [],
    }


class GraphExtractor:
    def __init__(self, api_key: str, model: str | None = None):
        self.client = OpenAI(api_key=api_key, base_url=DEEPSEEK_BASE_URL)
        self.model = model or deepseek_model()

    def extract(self, text: str) -> dict:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {'role': 'system', 'content': SYSTEM_PROMPT},
                {'role': 'user', 'content': text},
            ],
            temperature=0,
            response_format={'type': 'json_object'},
            extra_body=DEEPSEEK_EXTRA_BODY,
        )
        return parse_graph_json(response.choices[0].message.content)
