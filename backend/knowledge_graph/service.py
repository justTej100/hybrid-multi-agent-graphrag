from __future__ import annotations

"""The one knowledge-graph adapter the app uses, and the hooks tests use to replace it."""

from functools import lru_cache

from config import graph_builder
from data import graph
from knowledge_graph.adapter import KnowledgeGraphAdapter
from llm_policy import graph_models

_override: KnowledgeGraphAdapter | None = None
_extractor = None


@lru_cache(maxsize=1)
def _free_extractor():
    from ingestion.free_extractor import FreeExtractor

    return FreeExtractor()


@lru_cache(maxsize=1)
def _model_extractor(choices: tuple):
    """One extractor per set of models, or None without any."""
    if not choices:
        return None
    from ingestion.extractor import GraphExtractor

    return GraphExtractor(list(choices))


def set_kg_extractor(extractor) -> None:
    """Use this extractor instead of a real model (tests). None restores the default."""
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
    needs a model, DEEPSEEK_API_KEY or GRAPH_LLM, unless GRAPH_BUILDER is free
    (see KnowledgeGraphAdapter.can_extract).
    """
    if _override is not None:
        return _override
    store = graph.get_store()
    if store is None:
        return None
    if _extractor is not None:
        return KnowledgeGraphAdapter(store, extractor=_extractor)
    if graph_builder() == 'free':
        return KnowledgeGraphAdapter(store, extractor=_free_extractor())
    return KnowledgeGraphAdapter(store, extractor=_model_extractor(tuple(graph_models())))
