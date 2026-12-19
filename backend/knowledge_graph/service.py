from __future__ import annotations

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
    if not choices:
        return None
    from ingestion.extractor import GraphExtractor

    return GraphExtractor(list(choices))


def set_kg_extractor(extractor) -> None:
    global _extractor
    _extractor = extractor


def set_kg_adapter(adapter) -> None:
    global _override
    _override = adapter
    graph.set_store(getattr(adapter, 'store', None))


def get_kg_adapter() -> KnowledgeGraphAdapter | None:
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
