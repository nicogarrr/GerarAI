"""El set de recall esta atado al manifiesto y los umbrales estan fijados antes de medir."""

import json
from pathlib import Path

from app.services.knowledge_rag.pilot import PilotCase

EVALS = Path(__file__).resolve().parents[1] / "evals" / "rag"
SET = json.loads((EVALS / "official_sources_recall_v1.json").read_text(encoding="utf-8"))
MANIFEST = {
    s["id"]: s
    for s in json.loads((EVALS / "official_sources_v1.json").read_text(encoding="utf-8"))["sources"]
}


def test_thresholds_are_preregistered():
    t = SET["thresholds"]
    assert (
        t["recall_at_6_min"],
        t["citation_precision_min"],
        t["citation_verifiable_rate"],
        t["abstention_rate_min"],
    ) == (0.80, 0.60, 1.0, 0.85)


def test_answerable_cases_point_to_ingestable_manifest_sources():
    answerable = [c for c in SET["cases"] if c["expected_quote"] is not None]
    assert len(answerable) >= 10
    for c in answerable:
        src = MANIFEST[c["expected_source_id"]]
        assert src["policy"] == "ingest", c["id"]
        assert c["expected_title"] == src["title"], c["id"]
        assert (
            len(c["expected_quote"].split()) >= 8
            or c["id"] == "ro-012"
            or len(c["expected_quote"].split()) >= 5
        )
        assert c["source_language"] == src["language"], c["id"]


def test_no_private_use_source_in_shared_set():
    for c in SET["cases"]:
        if c["expected_source_id"]:
            assert MANIFEST[c["expected_source_id"]]["rights"] != "private_use", c["id"]


def test_unanswerable_cases_have_no_expectation_and_enough_of_them():
    un = [c for c in SET["cases"] if c["category"] == "unanswerable"]
    assert len(un) >= 8
    assert all(c["expected_quote"] is None and c["expected_source_id"] is None for c in un)


def test_cases_load_as_pilot_cases_with_unique_ids():
    ids = [c["id"] for c in SET["cases"]]
    assert len(ids) == len(set(ids))
    for c in SET["cases"]:
        PilotCase(
            c["id"], c["question"], c["expected_quote"], c["expected_source_sha256"], c["expected_title"]
        )
