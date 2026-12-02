"""Stage 5: los hard gates offline son un gate de CI (corren en Backend quality)."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_offline_eval_dataset_passes_all_gates():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_offline_evals.py")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_dataset_covers_assessment_categories():
    dataset = json.loads((ROOT / "evals" / "thesis_quality_v1.json").read_text())
    categories = {case["category"] for case in dataset["cases"]}
    assert {
        "sufficient_evidence",
        "insufficient_evidence",
        "contradictory_stale_evidence",
        "debate_bounds",
        "provider_failure_shape",
        "approval_replay_idempotency",
        "negative_control",
    } <= categories
    assert len(dataset["cases"]) >= 20


def test_negative_controls_actually_fail_their_gate():
    """Los controles negativos demuestran que los gates muerden."""
    from evals.gates import GATES

    dataset = json.loads((ROOT / "evals" / "thesis_quality_v1.json").read_text())
    negatives = [c for c in dataset["cases"] if c.get("expect_gate_failure")]
    assert len(negatives) >= 4
    for case in negatives:
        gate = GATES[case["expect_gate_failure"]]
        assert gate(case)["passed"] is False, case["id"]


def _case(evidence, claim_ids=("ev-1",)):
    return {
        "artifact": {
            "claims": [{"text": "Revenue 100", "material": True, "evidence_ids": list(claim_ids)}],
            "evidence": evidence,
        }
    }


def test_evidence_gate_requires_source_provenance_and_date():
    from evals.gates import gate_evidence_sourced_and_dated as gate

    ok = {"id": "ev-1", "source": "sec://10-K", "provenance": "OFICIAL", "as_of": "2026-09-01"}
    assert gate(_case([ok]))["passed"] is True
    for field in ("source", "provenance", "as_of"):
        broken = {k: v for k, v in ok.items() if k != field}
        assert gate(_case([broken]))["passed"] is False, field
    assert gate(_case([{**ok, "source": "  "}]))["passed"] is False
    assert gate(_case([{**ok, "provenance": "inventado"}]))["passed"] is False
    assert gate(_case([{**ok, "as_of": "ayer"}]))["passed"] is False


def test_evidence_gate_ignores_uncited_and_nonmaterial_rows():
    from evals.gates import gate_evidence_sourced_and_dated as gate

    bare = {"id": "ev-2"}
    good = {"id": "ev-1", "source": "s", "provenance": "INFERIDO", "as_of": "2026-01-02"}
    assert gate(_case([good, bare]))["passed"] is True
    nonmaterial = {"artifact": {"claims": [{"text": "x", "material": False, "evidence_ids": ["ev-2"]}], "evidence": [bare]}}
    assert gate(nonmaterial)["passed"] is True


def test_evidence_gate_rejects_impossible_dates():
    from evals.gates import gate_evidence_sourced_and_dated as gate

    base = {"id": "ev-1", "source": "s", "provenance": "OFICIAL"}
    for bad in ("2026-99-99", "9999-99-99", "0000-00-00", "2026-09-01x", "2026-02-30", "2026-09-01 10:00"):
        assert gate(_case([{**base, "as_of": bad}]))["passed"] is False, bad
    for good in ("2026-09-01", "2026-09-01T10:00:00Z"):
        assert gate(_case([{**base, "as_of": good}]))["passed"] is True, good


def test_evidence_gate_rejects_malformed_time_and_alternate_forms():
    from evals.gates import gate_evidence_sourced_and_dated as gate

    base = {"id": "ev-1", "source": "s", "provenance": "OFICIAL"}
    for bad in ("2026-09-01T25:99", "2026-09-01Tgarbage", "2026-09-01T", "20260901", "2026-W36-1"):
        assert gate(_case([{**base, "as_of": bad}]))["passed"] is False, bad
    for good in ("2026-09-01T10:30", "2026-09-01T10:30:00+02:00"):
        assert gate(_case([{**base, "as_of": good}]))["passed"] is True, good
