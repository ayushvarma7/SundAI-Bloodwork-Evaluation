"""Phase 0: document how the installed Graphiti behaves on FalkorDB. These tests record facts, not business rules.

Observations are written to var/spike/observations.json and summarised in docs/adr/001-graphiti-behaviour.md.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import time
import uuid
from datetime import datetime, timezone

import pytest

from accum import config
from accum.llm_cache import has_credentials

pytestmark = pytest.mark.spike

OBS = config.resolve_path("var/spike/observations.json")


def record(key: str, value) -> None:
    OBS.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(OBS.read_text()) if OBS.exists() else {}
    data[key] = value
    OBS.write_text(json.dumps(data, indent=2, default=str))


def _driver(database: str):
    from graphiti_core.driver.falkordb_driver import FalkorDriver

    return FalkorDriver(host=config.get("falkordb.host"), port=int(config.get("falkordb.port")), database=database)


def _graphiti(llm=None):
    from graphiti_core import Graphiti

    from accum.embeddings import GraphitiEmbedder, NoRerank, get_embedder

    return Graphiti(
        graph_driver=_driver("spike_default"),
        llm_client=llm or _Tripwire(),
        embedder=GraphitiEmbedder(get_embedder()),
        cross_encoder=NoRerank(),
    )


class _TripwireError(RuntimeError):
    pass


def _Tripwire():
    """An LLM client that fails loudly if Graphiti tries to call it."""
    from graphiti_core.llm_client.client import LLMClient
    from graphiti_core.llm_client.config import LLMConfig

    class Tripwire(LLMClient):
        def __init__(self):
            super().__init__(LLMConfig(api_key="none", model="none"), cache=False)

        async def _generate_response(self, *a, **k):
            raise _TripwireError("Graphiti attempted an LLM call")

    return Tripwire()


def _anthropic_llm():
    from graphiti_core.llm_client.anthropic_client import AnthropicClient
    from graphiti_core.llm_client.config import LLMConfig

    return AnthropicClient(LLMConfig(model=config.get("llm.model")))


async def _drop(*groups):
    from falkordb.asyncio import FalkorDB

    db = FalkorDB(host=config.get("falkordb.host"), port=int(config.get("falkordb.port")))
    for g in groups:
        try:
            await db.select_graph(g).delete()
        except Exception:
            pass


async def _all_edges(group: str):
    d = _driver(group)
    rows, _, _ = await d.execute_query(
        "MATCH (a)-[e:RELATES_TO]->(b) RETURN e.uuid AS uuid, e.fact AS fact, e.valid_at AS valid_at, "
        "e.invalid_at AS invalid_at, e.created_at AS created_at, e.expired_at AS expired_at, e.name AS name"
    )
    return rows


def _need_llm():
    if not has_credentials():
        pytest.skip("S1/S2/S5 need ANTHROPIC_API_KEY (Graphiti add_episode is LLM-driven)")


@pytest.mark.llm
def test_s1_episode_invalidation(falkor):
    _need_llm()
    from graphiti_core.nodes import EpisodeType

    async def run():
        g = _graphiti(_anthropic_llm())
        await _drop("spike-1")
        await g.add_episode(
            name="n1", episode_body="Started metformin 500 mg daily.", source=EpisodeType.text,
            source_description="note", reference_time=datetime(2024, 3, 1, tzinfo=timezone.utc), group_id="spike-1",
        )
        await g.add_episode(
            name="n2", episode_body="Metformin increased to 1000 mg daily.", source=EpisodeType.text,
            source_description="note", reference_time=datetime(2025, 6, 10, tzinfo=timezone.utc), group_id="spike-1",
        )
        return await _all_edges("spike-1")

    edges = asyncio.run(run())
    record("S1_edges", edges)
    assert edges, "add_episode produced no edges"


@pytest.mark.llm
def test_s2_custom_entity_type(falkor):
    _need_llm()
    from graphiti_core.nodes import EpisodeType
    from pydantic import BaseModel, Field

    class LabResult(BaseModel):
        value: float | None = Field(None, description="numeric result")
        unit: str | None = Field(None, description="unit of measure")

    async def run():
        g = _graphiti(_anthropic_llm())
        await _drop("spike-2")
        await g.add_episode(
            name="lab", episode_body="LDL 162 mg/dL drawn 2023-08-14", source=EpisodeType.text,
            source_description="lab", reference_time=datetime(2023, 8, 14, tzinfo=timezone.utc), group_id="spike-2",
            entity_types={"LabResult": LabResult},
        )
        d = _driver("spike-2")
        rows, _, _ = await d.execute_query("MATCH (n:LabResult) RETURN n.name AS name, n.value AS value, n.unit AS unit")
        return rows

    rows = asyncio.run(run())
    record("S2_labresult_nodes", rows)
    assert rows and rows[0]["value"] is not None


def test_s3_direct_triple_preserves_valid_at(falkor):
    """Write an edge directly (EntityEdge.save, no LLM) and through add_triplet (tripwire LLM)."""
    from graphiti_core.edges import EntityEdge
    from graphiti_core.nodes import EntityNode

    from accum.embeddings import get_embedder

    async def run():
        group = "spike-3"
        await _drop(group)
        d = _driver(group)
        await d.build_indices_and_constraints()
        emb = get_embedder()
        a = EntityNode(name="SYN-001", group_id=group, labels=["Patient"], summary="")
        b = EntityNode(name="c.tick_exposure", group_id=group, labels=["Concept"], summary="")
        for n in (a, b):
            n.name_embedding = emb.embed([n.name])[0]
            await n.save(d)
        valid_at = datetime(2024, 6, 2, tzinfo=timezone.utc)
        e = EntityEdge(
            source_node_uuid=a.uuid, target_node_uuid=b.uuid, name="c.tick_exposure",
            fact="Tick removed from leg after hike", group_id=group, created_at=datetime.now(timezone.utc),
            valid_at=valid_at,
            attributes={"fact_id": "f_x", "kind": "event", "nested_json": json.dumps({"a": [1, 2]}), "a_list": ["x", "y"]},
        )
        e.fact_embedding = emb.embed([e.fact])[0]
        await e.save(d)
        rows, _, _ = await d.execute_query(
            "MATCH ()-[e:RELATES_TO {uuid: $u}]->() RETURN e.valid_at AS valid_at, e.created_at AS created_at, "
            "e.fact_id AS fact_id, e.kind AS kind, e.nested_json AS nested_json, e.a_list AS a_list", u=e.uuid
        )
        direct = rows[0]

        # Nested dict attribute: does FalkorDB accept it?
        e2 = EntityEdge(
            source_node_uuid=a.uuid, target_node_uuid=b.uuid, name="probe", fact="probe", group_id=group,
            created_at=datetime.now(timezone.utc), attributes={"nested": {"a": 1}},
        )
        e2.fact_embedding = emb.embed(["probe"])[0]
        try:
            await e2.save(d)
            nested_ok = True
        except Exception as ex:  # noqa: BLE001
            nested_ok = f"error: {type(ex).__name__}: {str(ex)[:120]}"

        # add_triplet: does it need the LLM?
        g = _graphiti()
        e3 = EntityEdge(
            source_node_uuid=a.uuid, target_node_uuid=b.uuid, name="c.tick_exposure", fact="Second tick bite",
            group_id=group, created_at=datetime.now(timezone.utc), valid_at=valid_at,
        )
        try:
            await g.add_triplet(a, e3, b)
            triplet = "ok without LLM"
        except _TripwireError:
            triplet = "add_triplet called the LLM (edge dedupe/invalidation is LLM-driven)"
        except Exception as ex:  # noqa: BLE001
            triplet = f"error: {type(ex).__name__}: {str(ex)[:160]}"
        return direct, nested_ok, triplet

    direct, nested_ok, triplet = asyncio.run(run())
    record("S3_direct_edge", direct)
    record("S3_nested_dict_attribute", nested_ok)
    record("S3_add_triplet", triplet)
    assert str(direct["valid_at"]).startswith("2024-06-02")
    created = datetime.fromisoformat(str(direct["created_at"]))
    assert abs((datetime.now(timezone.utc) - created).total_seconds()) < 120
    assert direct["fact_id"] == "f_x" and json.loads(direct["nested_json"]) == {"a": [1, 2]}


def test_s4_group_isolation(falkor):
    from graphiti_core.edges import EntityEdge
    from graphiti_core.nodes import EntityNode

    from accum.embeddings import get_embedder

    async def run():
        emb = get_embedder()
        for group, fact in (("spike-a", "Patient takes metformin"), ("spike-b", "Patient takes metformin daily")):
            await _drop(group)
            d = _driver(group)
            await d.build_indices_and_constraints()
            a = EntityNode(name="P", group_id=group, labels=["Patient"], summary="")
            b = EntityNode(name="metformin", group_id=group, labels=["Concept"], summary="")
            for n in (a, b):
                n.name_embedding = emb.embed([n.name])[0]
                await n.save(d)
            e = EntityEdge(source_node_uuid=a.uuid, target_node_uuid=b.uuid, name="takes", fact=fact,
                           group_id=group, created_at=datetime.now(timezone.utc))
            e.fact_embedding = emb.embed([fact])[0]
            await e.save(d)
        g = _graphiti()
        res = await g.search("metformin", group_ids=["spike-a"])
        return [(r.group_id, r.fact) for r in res]

    results = asyncio.run(run())
    record("S4_search_spike_a", results)
    assert results, "search returned nothing"
    assert all(gid == "spike-a" for gid, _ in results)


@pytest.mark.llm
def test_s5_reingest_duplicates(falkor):
    _need_llm()
    from graphiti_core.nodes import EpisodeType

    async def run():
        g = _graphiti(_anthropic_llm())
        before = len(await _all_edges("spike-1"))
        for name, body, ts in (("n1", "Started metformin 500 mg daily.", datetime(2024, 3, 1, tzinfo=timezone.utc)),
                               ("n2", "Metformin increased to 1000 mg daily.", datetime(2025, 6, 10, tzinfo=timezone.utc))):
            await g.add_episode(name=name, episode_body=body, source=EpisodeType.text, source_description="note",
                                reference_time=ts, group_id="spike-1")
        return before, len(await _all_edges("spike-1"))

    before, after = asyncio.run(run())
    record("S5_edges_before_after_reingest", [before, after])


def test_s6_restart_persistence(falkor):
    """Write a marker, restart the container, read it back."""
    from falkordb import FalkorDB

    db = FalkorDB(host=config.get("falkordb.host"), port=int(config.get("falkordb.port")))
    marker = uuid.uuid4().hex
    db.select_graph("spike-6").query("CREATE (:Marker {v: $v})", {"v": marker})
    db.connection.save() if hasattr(db.connection, "save") else None
    out = subprocess.run(["docker", "restart", "blood2action-falkordb"], capture_output=True, text=True)
    if out.returncode != 0:
        pytest.skip(f"cannot restart container: {out.stderr[:200]}")
    for _ in range(60):
        try:
            db = FalkorDB(host=config.get("falkordb.host"), port=int(config.get("falkordb.port")))
            res = db.select_graph("spike-6").query("MATCH (m:Marker {v: $v}) RETURN count(m)", {"v": marker})
            found = res.result_set[0][0]
            break
        except Exception:
            time.sleep(0.5)
    else:
        pytest.fail("FalkorDB did not come back after restart")
    record("S6_marker_survived_restart", bool(found))
    assert found == 1
