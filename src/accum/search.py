"""Semantic retrieval over a patient's facts with Graphiti's hybrid edge search (the one place Graphiti's
search is used; views stay deterministic Cypher). Text-derived facts carry fact embeddings; structured facts
are found through the BM25 part of the hybrid search."""
from __future__ import annotations

import asyncio

from accum import config
from accum.models import Fact


async def _search(group_id: str, query: str, limit: int):
    from graphiti_core import Graphiti
    from graphiti_core.driver.falkordb_driver import FalkorDriver

    from accum.embeddings import GraphitiEmbedder, NoRerank, get_embedder

    driver = FalkorDriver(host=config.get("falkordb.host"), port=int(config.get("falkordb.port")), database=group_id)
    g = Graphiti(graph_driver=driver, llm_client=_tripwire(), embedder=GraphitiEmbedder(get_embedder()),
                 cross_encoder=NoRerank())
    return await g.search(query, group_ids=[group_id], num_results=limit)


def _tripwire():
    from graphiti_core.llm_client.client import LLMClient
    from graphiti_core.llm_client.config import LLMConfig

    class Tripwire(LLMClient):
        def __init__(self):
            super().__init__(LLMConfig(api_key="none", model="none"), cache=False)

        async def _generate_response(self, *a, **k):
            raise RuntimeError("semantic search must not call an LLM")

    return Tripwire()


def semantic_search(ctx, patient_id: str, query: str, limit: int = 10) -> list[Fact]:
    """Facts most related to a free-text query, newest belief per fact, never inferred kinds."""
    if not hasattr(ctx.factstore, "group_id"):
        return []
    edges = asyncio.run(_search(ctx.factstore.group_id(patient_id), query, limit))
    ids = [e.attributes.get("fact_id") for e in edges if e.attributes.get("fact_id")]
    latest = {}
    for f in ctx.factstore.versions(patient_id):
        if f.fact_id in ids and (f.fact_id not in latest or f.version > latest[f.fact_id].version):
            latest[f.fact_id] = f
    return [latest[i] for i in dict.fromkeys(ids)
            if i in latest and not latest[i].is_inferred and latest[i].superseded_at is None]
