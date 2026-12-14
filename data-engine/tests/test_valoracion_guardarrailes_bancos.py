"""Guardarraíles de valoración y modelo bancario (auditoría 2026-12-14).

Casos reales: NVDA valor justo 366 $ vs 125 $ (+193 %), bajista +32 %,
probabilidades 13+64+24=101; SAN juzgado con margen bruto/OCF, sin
CET1 y comparables vacíos; moat/TAM no evaluable en megacap.
"""

from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, FinancialFact, Tenant
from app.services.moat_inferred_context import moat_inferred_context
from app.services.peer_comparison_service import PeerComparisonService
from app.services.red_flags_service import compute_red_flags
from app.services.thesis_completeness import _bank_sector_block
from app.valuation.engines.base import apply_publication_blockers
from app.valuation.guardrails import (
    display_probabilities_percent,
    normalize_probabilities,
)
from app.valuation.scenario_model import build_reconciliation


def _nvda_result(**trace_overrides):
    trace = {
        "comparable_price": 125.0,
        "evidence_confidence": 0.4,
        "wacc_source": "tag_default",
        "scenarios": {
            "bear": {"definition": {"probability": 0.125}},
            "base": {"definition": {"probability": 0.635}},
            "bull": {"definition": {"probability": 0.24}},
        },
    }
    trace.update(trace_overrides)
    return {
        "status": "ok",
        "publishable": True,
        "current_price": 125.0,
        "bear_value": 165.0,  # +32 %: el «bajista» no cae
        "base_value": 332.0,
        "bull_value": 470.0,
        "expected_value": 366.0,  # +193 %
        "margin_of_safety": (366.0 - 125.0) / 366.0,
        "publication_blockers": [],
        "trace": trace,
    }


def test_probabilidades_mostradas_suman_100_exacto():
    shown = display_probabilities_percent({"bear": 0.125, "base": 0.635, "bull": 0.24})
    assert shown == {"bear": 12, "base": 64, "bull": 24}
    assert sum(shown.values()) == 100
    normalized = normalize_probabilities({"bear": 13, "base": 64, "bull": 24})
    assert normalized is not None and sum(normalized.values()) == 1.0
    assert display_probabilities_percent({"bear": 0.5, "base": None, "bull": 0.5}) is None


def test_reconciliacion_probabilidades_suman_100():
    rec = build_reconciliation(
        engine="standard_dcf",
        official_key="expected_value",
        values={"bear": 165.0, "base": 332.0, "bull": 470.0},
        probabilities={"bear": 0.125, "base": 0.635, "bull": 0.24},
        expected=366.0,
    )
    assert sum(rec["scenario_probabilities"].values()) == 1.0
    assert sum(rec["scenario_probabilities_display_percent"].values()) == 100
    assert "101" not in rec["why_base_differs"]


def test_upside_extremo_sin_evidencia_fuerte_bloquea_y_bajista_declarado():
    result = apply_publication_blockers(_nvda_result())
    assert result["publishable"] is False
    assert "extreme_upside_without_strong_evidence" in result["publication_blockers"]
    codes = [w["code"] for w in result["warnings"]]
    assert "bear_scenario_above_price" in codes
    assert "extreme_upside_without_strong_evidence" in codes
    assert result["guardrails"]["upside"] > 1.9
    assert result["scenario_probabilities_display_percent"] == {
        "bear": 12,
        "base": 64,
        "bull": 24,
    }
    # Idempotente: segunda pasada no duplica avisos ni bloqueos.
    again = apply_publication_blockers(result)
    assert [w["code"] for w in again["warnings"]] == codes
    assert again["publication_blockers"].count(
        "extreme_upside_without_strong_evidence"
    ) == 1


def test_upside_extremo_con_evidencia_fuerte_solo_avisa():
    result = apply_publication_blockers(
        _nvda_result(evidence_confidence=0.9, wacc_source="calculated_metric")
    )
    assert result["publishable"] is True
    assert "extreme_upside_review" in [w["code"] for w in result["warnings"]]


def test_valoracion_normal_sin_guardarrailes_disparados():
    result = _nvda_result(evidence_confidence=0.9, wacc_source="calculated_metric")
    result.update(
        bear_value=90.0, base_value=140.0, bull_value=180.0, expected_value=140.0
    )
    out = apply_publication_blockers(result)
    assert out["publishable"] is True
    assert out["guardrails"]["bear_above_price"] is False
    assert out["guardrails"]["extreme_upside"] is False


def _make_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.commit()
    db.info["tenant_id"] = 1
    return db


def _company(db, ticker="SAN", **overrides):
    fields = {
        "ticker": ticker,
        "name": ticker,
        "exchange": "BME",
        "currency": "EUR",
        "sector": "Financial Services",
        "industry": "Banks - Diversified",
        "company_type": "bank",
        "valuation_model": "bank",
        "factor_tags": [],
        "special_risks": [],
    }
    fields.update(overrides)
    company = Company(**fields)
    db.add(company)
    db.flush()
    return company


def _fact(db, company, metric, year, value):
    db.add(
        FinancialFact(
            tenant_id=1,
            company_id=company.id,
            metric=metric,
            value=Decimal(str(value)),
            unit="EUR",
            period=f"FY{year}",
            fiscal_year=year,
            source_type="ESEF",
            is_reported=True,
        )
    )


def test_banco_red_flags_sectoriales_y_no_completo_sin_cet1():
    db = _make_db()
    san = _company(db)
    # OCF negativo y «margen bruto» deteriorado: en un banco no son flags.
    for year, ni, ocf in ((2025, 100, -500), (2024, 90, -400)):
        _fact(db, san, "net_income", year, ni)
        _fact(db, san, "operating_cash_flow", year, ocf)
        _fact(db, san, "total_assets", year, 10000)
        _fact(db, san, "revenue", year, 1000)
        _fact(db, san, "gross_profit", year, 200 if year == 2025 else 400)
        _fact(db, san, "total_equity", year, 800)
    db.commit()

    out = compute_red_flags(db, san)
    by_key = {flag["key"]: flag for flag in out["flags"]}
    assert by_key["cash_backing"]["status"] == "no_aplica"
    assert by_key["gross_margin_index"]["status"] == "no_aplica"
    assert by_key["tata_accruals"]["status"] == "no_aplica"
    assert by_key["cet1_ratio"]["status"] == "sin_datos"
    assert by_key["cet1_ratio"]["missing_inputs"] == ["cet1_ratio"]
    assert by_key["nonperforming_loan_ratio"]["status"] == "sin_datos"
    # ROE calculado y etiquetado; ROTE declarado ausente.
    assert by_key["return_on_tangible_equity"]["value"] == 100 / 800
    assert "ROE" in by_key["return_on_tangible_equity"]["label"]
    assert out["sector_model"]["key"] == "bank"
    assert out["sector_model"]["complete"] is False
    assert "ratio CET1" in out["sector_model"]["missing_core_metrics"]


def test_banco_con_cet1_y_npl_computa():
    db = _make_db()
    san = _company(db)
    _fact(db, san, "cet1_ratio", 2025, "0.13")
    _fact(db, san, "nonperforming_loan_ratio", 2025, "3.2")  # porcentaje
    db.commit()
    out = compute_red_flags(db, san)
    by_key = {flag["key"]: flag for flag in out["flags"]}
    assert by_key["cet1_ratio"]["status"] == "ok"
    assert by_key["cet1_ratio"]["value"] == 0.13
    assert by_key["nonperforming_loan_ratio"]["value"] == 0.032


def test_completitud_banco_sin_cet1_no_completa():
    db = _make_db()
    san = _company(db)
    db.commit()
    block = _bank_sector_block(db, san)
    assert block.applicable is True
    assert block.present is False
    assert "CET1" in block.detail_es

    industrial = _company(
        db,
        ticker="NVDA",
        sector="Technology",
        industry="Semiconductors",
        company_type="operating",
        valuation_model="standard_dcf",
    )
    db.commit()
    assert _bank_sector_block(db, industrial).applicable is False


def test_comparables_banco_usan_metricas_bancarias(monkeypatch):
    db = _make_db()
    san = _company(db)
    db.commit()
    service = PeerComparisonService()
    monkeypatch.setattr(service, "_find_peers", lambda db_, company, limit: ([], "test", {}))
    monkeypatch.setattr(
        service,
        "_company_row",
        lambda db_, participant, metric_names, is_target, refresh: {
            "ticker": participant.ticker,
            "is_target": is_target,
            "metrics": {},
        },
    )
    monkeypatch.setattr(service, "_benchmarks", lambda rows, metric_names: {})
    out = service.compare(db, san)
    assert out["metrics"] == ["roe", "roa", "net_margin", "roe_5y", "roa_5y"]
    assert "gross_margin" not in out["metrics"]


def test_moat_inferido_megacap_con_tam_cota_inferior():
    db = _make_db()
    nvda = _company(
        db,
        ticker="NVDA",
        sector="Technology",
        industry="Semiconductors",
        company_type="operating",
        valuation_model="standard_dcf",
        currency="USD",
    )
    _fact(db, nvda, "revenue", 2025, 130_000_000_000)
    _fact(db, nvda, "operating_income", 2025, 80_000_000_000)
    _fact(db, nvda, "net_income", 2025, 72_000_000_000)
    _fact(db, nvda, "total_equity", 2025, 80_000_000_000)
    db.commit()

    ctx = moat_inferred_context(db, nvda)
    assert ctx["provenance"] == "INFERIDO"
    assert ctx["is_megacap_by_revenue"] is True
    assert ctx["operating_margin"] == 80 / 130
    assert ctx["tam"]["value"] is None  # TAM no inventado
    assert ctx["tam"]["lower_bound"] == 130_000_000_000
    assert {s["key"] for s in ctx["signals"]} >= {"scale_megacap_revenue", "high_roe"}
