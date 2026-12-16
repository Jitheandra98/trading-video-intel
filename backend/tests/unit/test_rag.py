"""M1 knowledge layer: retrieval quality gate (silver eval set) and result shape. Skipped when the index is not built."""
import json

import pytest

from tvie.search import rag

pytestmark = pytest.mark.skipif(not (rag.OUT / "index.faiss").exists(), reason="RAG index not built")


def test_results_carry_source_time_and_type():
    res = rag.search("liquidity sweep of the Asia low then fair value gap", k=5)
    assert res and all({"source_id", "title", "type", "text"} <= set(r) for r in res)


def test_type_filter_returns_only_that_type():
    res = rag.search("order block", k=5, types={"transcript"})
    assert res and all(r["type"] == "transcript" for r in res)


def test_retrieval_quality_does_not_regress():
    """Floors are set from the first measured run; a drop means retrieval got worse."""
    floor = json.loads((rag.OUT / "eval_floor.json").read_text()) if (rag.OUT / "eval_floor.json").exists() else None
    if floor is None:
        pytest.skip("no eval floor recorded yet")
    r = rag.evaluate(rerank=True)
    assert r["recall_at_5"] >= floor["recall_at_5"] - 0.05
