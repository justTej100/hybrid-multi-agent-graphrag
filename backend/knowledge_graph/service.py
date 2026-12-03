from __future__ import annotations

"""The one knowledge-graph adapter the app uses, and the hooks tests use to replace it."""

from functools import lru_cache

from config import deepseek_api_key
from data import graph
from knowledge_graph.adapter import KnowledgeGraphAdapter

_override: KnowledgeGraphAdapter | None = None
_extractor = None


@lru_cache(maxsize=1)
def _deepseek_extractor(api_key: str):
    """One DeepSeek client per key, or None without a key."""
    if not api_key:
        return None
    from ingestion.extractor import GraphExtractor

    return GraphExtractor(api_key=api_key)


def set_kg_extractor(extractor) -> None:
    """Use this extractor instead of DeepSeek (tests). None restores the default."""
    global _extractor
    _extractor = extractor


def set_kg_adapter(adapter) -> None:
    """Install a ready-made graph adapter (tests and the offline demo). None restores the default."""
    global _override
    _override = adapter
    graph.set_store(getattr(adapter, 'store', None))


def get_kg_adapter() -> KnowledgeGraphAdapter | None:
    """The knowledge graph, stored in Postgres next to the documents. None without a database.

    Reading the graph needs only DATABASE_URL. Building it during ingestion also
    needs DEEPSEEK_API_KEY (see KnowledgeGraphAdapter.can_extract).
    """
    if _override is not None:
        return _override
    store = graph.get_store()
    if store is None:
        return None
    return KnowledgeGraphAdapter(store, extractor=_extractor or _deepseek_extractor(deepseek_api_key()))
