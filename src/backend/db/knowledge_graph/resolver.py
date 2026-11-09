# src/backend/db/knowledge_graph/resolver.py

from __future__ import annotations

import re

from .retrieval import entity_key


class EntityResolver:
    @staticmethod
    def normalize(name: str) -> str:
        return re.sub(r'\s+', ' ', (name or '').lower().strip())

    @staticmethod
    def key(name: str) -> str:
        """Graph key: lowercase, punctuation-free, last word singularised."""
        return entity_key(name)

    def resolve_entities(self, entities: list[dict]) -> list[dict]:
        """Drop duplicates and malformed entities, filling in missing fields."""
        unique: dict[str, dict] = {}
        for entity in entities or []:
            if not isinstance(entity, dict):
                continue
            name = str(entity.get('name') or '').strip()
            key = self.key(name)
            if len(key) < 2 or key in unique:
                continue
            unique[key] = {
                'name': name,
                'type': str(entity.get('type') or 'concept').strip() or 'concept',
                'description': str(entity.get('description') or '').strip(),
                'key': key,
            }
        return list(unique.values())
