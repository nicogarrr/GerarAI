"""Los fixtures de evidencia deben describir lo que el caso dice que prueba."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _cases():
    data = json.loads((ROOT / "evals" / "thesis_quality_v1.json").read_text())
    return {c["id"]: c for c in data["cases"]}


EXPECTED = {
    "contradictory-001": [("OFICIAL", "2025-03-31"), ("OFICIAL", "2026-09-01")],
    "contradictory-002": [("INFERIDO", "2025-03-31")],
    "contradictory-003": [("OFICIAL", "2026-02-15"), ("OFICIAL", "2026-08-10")],
}


def test_contradictory_cases_have_their_expected_provenance_and_dates():
    for case_id, expected in EXPECTED.items():
        rows = _cases()[case_id]["artifact"]["evidence"]
        assert [(r["provenance"], r["as_of"]) for r in rows] == expected, case_id


def test_stale_cases_carry_an_old_as_of():
    for case_id in ("contradictory-001", "contradictory-002"):
        rows = _cases()[case_id]["artifact"]["evidence"]
        assert min(r["as_of"] for r in rows) < "2026-01-01", case_id


def test_provider_failure_evidence_is_sin_datos():
    for case_id in ("provider-failure-001", "provider-failure-002"):
        rows = _cases()[case_id]["artifact"]["evidence"]
        assert rows and all(r["provenance"] == "SIN_DATOS" for r in rows), case_id
