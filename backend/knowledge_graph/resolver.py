from __future__ import annotations

import re

from .ranking import entity_key


class EntityResolver:
    @staticmethod
    def normalize(name: str) -> str:
        return re.sub(r'\s+', ' ', (name or '').lower().strip())

    @staticmethod
    def key(name: str) -> str:
        return entity_key(name)

    def resolve_entities(self, entities: list[dict]) -> list[dict]:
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
