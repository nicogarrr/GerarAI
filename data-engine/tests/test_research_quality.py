"""Calidad de investigación B: comparables, expectativas, directivos,
cambios documentales y cobertura internacional honesta."""

from decimal import Decimal

from app.services.filing_changes import compare_sections, sections
from app.services.international_coverage import (
    INTERNATIONAL_COVERAGE,
    coverage_for_suffix,
    coverage_summary,
)
from app.services.research_quality import (
    document_change_signals,
    implied_expectations_assessment,
    management_track_record,
    peer_benchmark_quality,
)
from app.valuation.implied_growth_note import implied_growth_vs_history


def _chunks(text):
    return [{"id": 1, "chunk_index": 0, "text": text}]


# --------------------------------------------------------------- comparables


def test_peer_quality_quartiles_percentile_and_period_warning():
    quality = peer_benchmark_quality(
        [Decimal("0.10"), Decimal("0.20"), Decimal("0.30"), Decimal("0.40")],
        Decimal("0.35"),
        peer_periods=["2023-12-31:FY", "2025-12-31:FY", "2025-12-31:FY", "2025-12-31:FY"],
        target_period="2025-12-31:FY",
    )
    assert Decimal(quality["peer_q1"]) == Decimal("0.175")
    assert Decimal(quality["peer_q3"]) == Decimal("0.325")
    assert quality["target_percentile"] == 75.0
    assert quality["period_spread_years"] == 2
    assert any("mezclan ejercicios" in w for w in quality["quality_warnings"])


def test_peer_quality_insufficient_sample_publishes_no_dispersion():
    quality = peer_benchmark_quality([Decimal("0.2"), Decimal("0.3")], Decimal("0.25"))
    assert quality["peer_iqr"] is None
    assert quality["target_percentile"] is None


def test_peer_quality_high_dispersion_warns():
    quality = peer_benchmark_quality(
        [Decimal("0.01"), Decimal("0.02"), Decimal("0.50"), Decimal("0.90")],
        Decimal("0.02"),
    )
    assert quality["dispersion"] == "alta"
    assert quality["quality_warnings"]


# ------------------------------------------------------ expectativas implícitas


def test_implied_assessment_bands_and_multiple_guard():
    far = implied_expectations_assessment(0.30, 0.05)
    assert far["band"] == "far_above_history"
    assert far["implied_vs_historical_multiple"] == 6.0
    assert implied_expectations_assessment(0.04, 0.05)["band"] == "in_line"
    assert implied_expectations_assessment(-0.02, 0.10)["band"] == "below_history"
    # Histórico ~0: el múltiplo no significa nada y se omite.
    assert implied_expectations_assessment(0.20, 0.001)["implied_vs_historical_multiple"] is None
    assert implied_expectations_assessment(float("inf"), 0.05) is None


def test_implied_note_rejects_non_finite_and_carries_assessment():
    base = {
        "trace": {
            "engine": "standard_dcf",
            "growth_semantics": {
                "historical_revenue_cagr": {"value": 0.05, "from_year": 2023, "to_year": 2025}
            },
        },
        "reverse_dcf": {"required_revenue_growth": float("nan")},
    }
    assert implied_growth_vs_history(base) is None
    base["reverse_dcf"]["required_revenue_growth"] = 0.25
    note = implied_growth_vs_history(base)
    assert note["expectations_assessment"]["band"] == "far_above_history"


# ----------------------------------------------------------------- directivos


def test_track_record_compounds_only_consecutive_years():
    years = [
        {"year": 2023, "shares_change_pct": {"value": 10.0}, "sbc_revenue_pct": {"value": 4.0}},
        {"year": 2024, "shares_change_pct": {"value": 10.0}, "sbc_revenue_pct": {"value": 6.0}},
        {"year": 2026, "shares_change_pct": {"value": -50.0}, "sbc_revenue_pct": {"value": None}},
    ]
    record = management_track_record(
        years, [{"months": 12, "net_value": 100.0, "status": "ok"}]
    )
    # La cadena termina en 2026 sin 2025: no se compone a través del hueco.
    assert record["compounded_share_change_pct"] is None
    assert record["sbc_revenue_median_pct"] == 5.0
    assert record["evidence_completeness"] == "3/4"


def test_track_record_compounded_dilution():
    years = [
        {"year": 2024, "shares_change_pct": {"value": 10.0}, "sbc_revenue_pct": {"value": None}},
        {"year": 2025, "shares_change_pct": {"value": 10.0}, "sbc_revenue_pct": {"value": None}},
    ]
    record = management_track_record(years, [])
    assert record["compounded_share_change_pct"] == 21.0
    assert record["compounded_years"] == [2024, 2025]


# -------------------------------------------------------- cambios documentales


def test_document_signals_triage():
    wording = document_change_signals(
        ["Our supplier concentration may delay production."],
        ["Our single supplier dependence may delay production."],
    )
    assert wording["priority"] == "baja"
    figures = document_change_signals(
        ["Revenue guidance is $4.87 billion for fiscal 2026."],
        ["Revenue guidance is $5.12 billion for fiscal 2026."],
    )
    assert figures["priority"] == "media"
    assert figures["figures_changed"] is True
    negation = document_change_signals(
        ["We expect to comply with the debt covenants this year."],
        ["We do not expect to comply with the debt covenants this year."],
    )
    assert negation["priority"] == "alta"
    assert negation["negation_flip"] is True


def test_new_filing_sections_are_detected():
    text = (
        "Liquidity and Capital Resources\n"
        "Cash and equivalents were sufficient to fund operations for twelve months.\n"
        "Item 3. Legal Proceedings\n"
        "The company is party to ordinary litigation arising in the normal course.\n"
        "Controles internos\n"
        "La dirección evaluó la eficacia del control interno sobre la información financiera.\n"
    )
    found = sections(_chunks(text))
    assert found["liquidity_debt"]
    assert found["legal_proceedings"]
    assert found["internal_controls"]


def test_compare_sections_carries_reading_priority():
    old = "Outlook\nRevenue guidance is $4.87 billion for fiscal 2026."
    new = "Outlook\nRevenue guidance is $5.12 billion for fiscal 2026."
    result = compare_sections(_chunks(new), _chunks(old))
    guidance = next(s for s in result["sections"] if s["section"] == "guidance")
    assert guidance["reading_priority"] == "media"
    assert guidance["changes"][0]["signals"]["figures_changed"] is True


# ----------------------------------------------------- cobertura internacional


def test_international_coverage_never_fakes_integration():
    for row in INTERNATIONAL_COVERAGE:
        assert row["status"] in {"integrated", "partial", "not_integrated"}
        assert row["redistribution"] in {"verify_terms", "licensed_only"}
        if row["status"] == "not_integrated":
            assert row["covers"] == "—"
    # Canadá/Japón: fuente oficial conocida, cobertura no integrada.
    assert coverage_for_suffix("TO")[0]["status"] == "not_integrated"
    assert coverage_for_suffix("T")[0]["access"] == "official_registration"
    assert coverage_for_suffix("MC")[0]["status"] == "integrated"
    assert coverage_for_suffix("ZZ") == []
    summary = coverage_summary()
    assert summary["by_status"]["not_integrated"] >= 5
