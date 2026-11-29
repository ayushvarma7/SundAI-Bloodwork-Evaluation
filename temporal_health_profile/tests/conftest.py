from __future__ import annotations

import socket
import uuid
from pathlib import Path

import pytest

from accum import config

FIXTURES = Path(__file__).parent / "fixtures"


def falkor_reachable() -> bool:
    host, port = config.get("falkordb.host"), int(config.get("falkordb.port"))
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


@pytest.fixture(scope="session")
def falkor():
    if not falkor_reachable():
        pytest.skip("FalkorDB not reachable; run `docker compose up -d`")
    return True


@pytest.fixture()
def ctx(tmp_path, falkor):
    """A fresh workspace (SQLite stores in tmp) plus a unique FalkorDB namespace; dropped afterwards."""
    from accum.context import Context

    c = Context.create(workspace=tmp_path / "ws", namespace=f"t{uuid.uuid4().hex[:8]}")
    yield c
    c.factstore.drop_namespace()
    c.close()


@pytest.fixture()
def mem_ctx(tmp_path):
    """Workspace with the in-memory fact store (for unit tests that need no graph)."""
    from accum.context import Context

    c = Context.create(workspace=tmp_path / "ws", namespace="mem", factstore="memory")
    yield c
    c.close()


def skip_if_no_llm(exc: Exception):
    from accum.llm_cache import CacheMiss, LLMUnavailable

    if isinstance(exc, (CacheMiss, LLMUnavailable)):
        pytest.skip(f"LLM not available and response not cached: {exc}")
    raise exc
