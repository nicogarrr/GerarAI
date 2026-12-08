"""Consenso fuera de rango y sin conciliar: aviso visible, nunca bloqueo."""
from __future__ import annotations

import pytest

from app.services import thesis_service as ts
from app.services.thesis_service import ThesisService
from tests.test_thesis_generate_branch_gaps import db  # noqa: F401

CHECK = {
    "status": "revisar", "outside_target_range": True, "residual_share": 1.0,
    "our_value": 238.55, "gap_pct": 4.7355, "target_low": 29.0, "target_high": 64.0,
    "consensus": {"mean": 41.59, "median": 40.5},
}


def run(check=None, valuation=None, **over):
    check = {**CHECK, **over} if check is None else check
    valuation = {"publishable": True} if valuation is None else valuation
    ts._apply_consensus_warning(valuation, check)
    return valuation, check


def test_warning_is_added_with_figures_and_does_not_block():
    val, chk = run()
    assert val["publication_warnings"] == [ts.CONSENSUS_WARNING_CODE]
    assert val["publishable"] is True and "publication_blockers" not in val
    w = chk["warning"]
    assert w["consensus"] == 41.59 and w["gap_pct"] == 4.7355 and w["our_value"] == 238.55
    assert (w["target_low"], w["target_high"]) == (29.0, 64.0)
    assert w["blocks_publication"] is False and w["residual_share"] == 1.0


def test_median_is_used_when_there_is_no_mean_and_warning_is_not_duplicated():
    val, chk = run(consensus={"mean": None, "median": 40.5}, valuation={"publication_warnings": [ts.CONSENSUS_WARNING_CODE]})
    assert chk["warning"]["consensus"] == 40.5
    assert val["publication_warnings"] == [ts.CONSENSUS_WARNING_CODE]


def test_existing_warnings_are_kept():
    val, _ = run(valuation={"publication_warnings": ["otro"]})
    assert val["publication_warnings"] == ["otro", ts.CONSENSUS_WARNING_CODE]


@pytest.mark.parametrize("over", [
    {"status": "explicado"}, {"status": "dentro"},
    {"outside_target_range": False}, {"outside_target_range": None},
    {"residual_share": 0.75}, {"residual_share": 0.5},
    {"residual_share": None}, {"residual_share": True}, {"residual_share": "1.0"},
])
def test_no_warning_outside_the_exact_condition(over):
    val, chk = run(**over)
    assert "warning" not in chk and "publication_warnings" not in val


def test_just_above_the_threshold_warns():
    _, chk = run(residual_share=0.7501)
    assert "warning" in chk


def test_markdown_shows_the_warning_prominently():
    _, chk = run()
    md = ThesisService()._consensus_markdown(chk)
    assert "Aviso (no bloquea la publicación)" in md
    assert "29" in md and "64" in md and "41,59" in md and "100 %" in md.replace("\xa0", " ")
    assert md.index("Aviso (no bloquea") < md.index("Umbral de revisión")


def test_markdown_with_missing_figures_uses_nd():
    chk = {**CHECK, "our_value": None, "gap_pct": None, "target_low": None, "target_high": None, "consensus": {}}
    ts._apply_consensus_warning({}, chk)
    assert chk["warning"]["consensus"] is None
    md = ThesisService()._consensus_markdown(chk)
    assert md.count("N/D") >= 4


def test_markdown_without_warning_has_no_aviso_prominent():
    md = ThesisService()._consensus_markdown({**CHECK, "residual_share": 0.1})
    assert "Aviso (no bloquea" not in md


def test_generation_flow_attaches_the_warning_without_blocking(db, monkeypatch):
    import app.services.thesis_consensus_service as consensus_mod
    import app.valuation.engines.base as engines_base
    from tests.test_thesis_generate_branch_gaps import VALUATION_OK, _company, _service

    _company(db)
    service = _service(monkeypatch, VALUATION_OK)
    monkeypatch.setattr(consensus_mod, "apply_consensus_control", lambda *a, **k: dict(CHECK))
    seen = {}
    monkeypatch.setattr(engines_base, "apply_publication_blockers", lambda v: seen.setdefault("v", v))
    service._generate_atomic(db, "POOL", force_new_version=True, stored_evidence_only=True)
    v = seen["v"]
    assert v["publication_warnings"] == [ts.CONSENSUS_WARNING_CODE]
    assert v["consensus_check"]["warning"]["consensus"] == 41.59
    assert not v.get("publication_blockers")


@pytest.mark.parametrize("unit,factor,raw,scaled", [("GBp", 0.01, 3750.0, 37.5), ("ZAc", 0.01, 2500.0, 25.0), ("ILa", 0.01, 900.0, 9.0)])
def test_minor_currency_consensus_is_reported_in_the_value_unit(unit, factor, raw, scaled):
    check = {**CHECK, "target_low": 20.0, "target_high": 28.0, "our_value": 30.0,
             "consensus": {"mean": raw, "median": raw, "currency": unit},
             "comparison": {"consensus_mean": scaled, "factor": factor}}
    ts._apply_consensus_warning({}, check)
    assert check["warning"]["consensus"] == scaled
    md = ThesisService()._consensus_markdown(check)
    assert ts.number_es(scaled) in md.split("Umbral de revisión")[0]
    assert ts.number_es(raw) not in md.split("Umbral de revisión")[0]


def test_unscaled_mean_is_not_used_when_the_factor_is_not_one_and_the_scaled_value_is_missing():
    check = {**CHECK, "comparison": {"consensus_mean": None, "factor": 0.01}}
    ts._apply_consensus_warning({}, check)
    assert check["warning"]["consensus"] is None


def test_factor_one_without_scaled_mean_falls_back_to_the_raw_mean():
    check = {**CHECK, "comparison": {"consensus_mean": None, "factor": 1.0}}
    ts._apply_consensus_warning({}, check)
    assert check["warning"]["consensus"] == 41.59
