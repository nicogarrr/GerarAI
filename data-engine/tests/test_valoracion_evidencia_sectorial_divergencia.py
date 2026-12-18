"""Residual de valoración: evidencia fuerte sectorial y divergencia DCF.

Dos vetos que no dependían de la evidencia de la propia lectura:

1. Banco/aseguradora/REIT nunca alcanzaban evidencia fuerte: el motor
   sectorial no emitía ``trace.evidence_confidence`` y el ancla de
   guardarraíles solo aceptaba un hecho ``cost_of_equity``, cuando la
   vía normal es el CAPM calculado desde hechos (rf/beta/ERP con su
   ``fact_id`` en la ficha del input estimado). Un potencial extremo
   sectorial quedaba bloqueado siempre, con la tasa trazable o sin ella.
2. La divergencia DCF↔relativos bloqueaba los múltiplos por disentir
   de cualquier DCF, también de uno orientativo (WACC de tags, parcial,
   con bloqueos). Disentir de una orientación se declara; solo un DCF
   firme (ok, publicable, sin bloqueos) veta.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core.database import SessionLocal, init_db
from app.models import Company, FinancialFact
from app.services.valuation_service import ValuationService
from app.valuation.engines.relative_multiples import RelativeMultiplesEngine
from app.valuation.guardrails import apply_valuation_guardrails

CAPM_SOURCES = [
    {"source": "risk_free_rate (FRED)", "value": 0.04, "period": "FY2025", "fact_id": 11},
    {"source": "beta (market)", "value": 1.0, "period": "FY2025", "fact_id": 12},
    {"source": "equity_risk_premium (policy)", "value": 0.05, "period": "FY2025", "fact_id": 13},
]


def _sector_result(engine: str, **trace_overrides) -> dict:
    """Potencial extremo (+200 %) con la traza que emite el motor sectorial."""
    trace = {
        "engine": engine,
        "evidence_confidence": 0.92,
        "comparable_price": 10.0,
        "fact_ids": {},
        "assumptions": {},
        "probabilities": {"bear": 0.2, "base": 0.6, "bull": 0.2},
    }
    trace.update(trace_overrides)
    return {
        "status": "ok",
        "publishable": True,
        "current_price": 10.0,
        "bear_value": 25.0,
        "base_value": 30.0,
        "bull_value": 35.0,
        "expected_value": 30.0,
        "publication_blockers": [],
        "trace": trace,
    }


def _capm_trace(**overrides) -> dict:
    trace = {
        "assumptions": {"cost_of_equity": 0.09, "cost_of_equity_source": "calculated_capm"},
        "estimated_inputs": [
            {"metric": "cost_of_equity", "value": 0.09, "sources": CAPM_SOURCES}
        ],
    }
    trace.update(overrides)
    return trace


@pytest.mark.parametrize("engine", ["bank", "insurer"])
def test_capm_trazable_sostiene_evidencia_fuerte_sectorial(engine):
    result = apply_valuation_guardrails(_sector_result(engine, **_capm_trace()))
    guard = result["guardrails"]
    assert guard["extreme_upside"] is True
    assert guard["strong_evidence"] is True
    assert guard["evidence"]["traceable_anchor"] == "cost_of_equity_capm_traceable"
    assert "extreme_upside_without_strong_evidence" not in result.get(
        "publication_blockers", []
    )
    assert any(w["code"] == "extreme_upside_review" for w in result["warnings"])


def test_reit_cap_rate_con_hecho_sostiene_evidencia_fuerte():
    result = apply_valuation_guardrails(
        _sector_result(
            "reit",
            fact_ids={"cap_rate": 21},
            assumptions={"cap_rate": 0.05, "cap_rate_source": "market"},
        )
    )
    assert result["guardrails"]["strong_evidence"] is True
    assert result["guardrails"]["evidence"]["traceable_anchor"] == "cap_rate_fact"


@pytest.mark.parametrize(
    "trace",
    [
        # Etiqueta CAPM sin piezas: no hay tasa trazable.
        {
            "assumptions": {
                "cost_of_equity": 0.09,
                "cost_of_equity_source": "calculated_capm",
            },
            "estimated_inputs": [],
        },
        # Falta una pieza (beta sin fact_id).
        {
            "assumptions": {
                "cost_of_equity": 0.09,
                "cost_of_equity_source": "calculated_capm",
            },
            "estimated_inputs": [
                {
                    "metric": "cost_of_equity",
                    "value": 0.09,
                    "sources": [
                        CAPM_SOURCES[0],
                        {"source": "beta (market)", "value": 1.0, "period": "FY2025"},
                        CAPM_SOURCES[2],
                    ],
                }
            ],
        },
        # La ficha no cuadra con el supuesto usado.
        {
            "assumptions": {
                "cost_of_equity": 0.07,
                "cost_of_equity_source": "calculated_capm",
            },
            "estimated_inputs": [
                {"metric": "cost_of_equity", "value": 0.09, "sources": CAPM_SOURCES}
            ],
        },
        # Sin confianza de evidencia (traza antigua): sigue sin ser fuerte.
        {**_capm_trace(), "evidence_confidence": None},
        # Confianza baja aunque la tasa sea trazable.
        {**_capm_trace(), "evidence_confidence": 0.5},
    ],
)
def test_capm_sin_trazabilidad_o_confianza_no_es_evidencia_fuerte(trace):
    result = apply_valuation_guardrails(_sector_result("bank", **trace))
    assert result["guardrails"]["strong_evidence"] is False
    assert "extreme_upside_without_strong_evidence" in result["publication_blockers"]


def test_reit_cap_rate_inferido_no_es_ancla():
    result = apply_valuation_guardrails(
        _sector_result(
            "reit",
            assumptions={"cap_rate": 0.05, "cap_rate_source": "inferred_input"},
            estimated_inputs=[
                {
                    "metric": "cap_rate",
                    "value": 0.05,
                    "sources": [{"source": "documento", "url": "https://example.test/x"}],
                }
            ],
        )
    )
    assert result["guardrails"]["strong_evidence"] is False
    assert result["guardrails"]["evidence"]["traceable_anchor"] is None


# ------------------------------------------------- motor sectorial real

SECTOR_CASES = {
    "ZEVBANK": (
        "bank",
        "bank_residual_income",
        {
            "tangible_book_value": 1000,
            "shares_diluted": 100,
            "roe": 0.14,
            "book_value_growth": 0.03,
            "risk_free_rate": 0.04,
            "beta": 1.0,
            "equity_risk_premium": 0.05,
        },
        "cost_of_equity_capm_traceable",
        ("cost_of_equity_source", "calculated_capm"),
    ),
    "ZEVINS": (
        "insurer",
        "insurance_book_value",
        {
            "book_value": 1200,
            "shares_diluted": 100,
            "roe": 0.13,
            "combined_ratio": 0.95,
            "book_value_growth": 0.03,
            "risk_free_rate": 0.04,
            "beta": 1.0,
            "equity_risk_premium": 0.05,
        },
        "cost_of_equity_capm_traceable",
        ("cost_of_equity_source", "calculated_capm"),
    ),
    "ZEVREIT": (
        "reit",
        "reit_nav",
        {
            "net_operating_income": 100,
            "cap_rate": 0.05,
            "net_debt": 600,
            "shares_diluted": 100,
        },
        "cap_rate_fact",
        ("cap_rate_source", "sector_evidence_test"),
    ),
}


def test_motor_sectorial_emite_confianza_y_ancla_trazable():
    init_db()
    db = SessionLocal()
    company_ids: list[int] = []
    try:
        for ticker, (company_type, model, facts, anchor, assumption) in SECTOR_CASES.items():
            existing = db.scalar(select(Company).where(Company.ticker == ticker))
            if existing:
                db.execute(delete(FinancialFact).where(FinancialFact.company_id == existing.id))
                db.delete(existing)
                db.commit()
            company = Company(
                ticker=ticker,
                name=f"{company_type} evidence test",
                exchange="TEST",
                currency="USD",
                sector="Financials" if company_type != "reit" else "Real Estate",
                industry="Test",
                company_type=company_type,
                valuation_model=model,
                special_sources=[],
                special_risks=[],
                factor_tags=[],
            )
            db.add(company)
            db.flush()
            company_ids.append(company.id)
            for metric, value in facts.items():
                db.add(
                    FinancialFact(
                        company_id=company.id,
                        metric=metric,
                        value=Decimal(str(value)),
                        unit="decimal" if abs(value) <= 1 else "USD",
                        period="FY2025",
                        fiscal_year=2025,
                        fiscal_quarter="FY",
                        source_type="sector_evidence_test",
                        is_reported=True,
                        confidence=Decimal("0.92"),
                    )
                )
            db.commit()

            result = ValuationService().value_company(db, company)
            assert result["status"] == "ok", ticker
            assert result["publishable"] is True, ticker
            assert result["trace"]["evidence_confidence"] == pytest.approx(0.92), ticker
            key, expected_source = assumption
            assert result["trace"]["assumptions"][key] == expected_source, ticker
            guard = result["guardrails"]
            assert guard["strong_evidence"] is True, ticker
            assert guard["evidence"]["traceable_anchor"] == anchor, ticker
    finally:
        if company_ids:
            db.execute(delete(FinancialFact).where(FinancialFact.company_id.in_(company_ids)))
            db.execute(delete(Company).where(Company.id.in_(company_ids)))
            db.commit()
        db.close()


# ------------------------------------------------ divergencia DCF/relativos


def _divergence(monkeypatch, intrinsic: dict) -> dict:
    class _FakeDCF:
        def value(self, context):
            return intrinsic

    monkeypatch.setattr(
        "app.valuation.engines.relative_multiples.StandardDCFEngine", _FakeDCF
    )
    context = SimpleNamespace(
        snapshot=SimpleNamespace(coherent=True), current_price=20.0
    )
    # Relativos 30 frente a DCF 10: desacuerdo del 200 %, sobre el umbral.
    return RelativeMultiplesEngine()._divergence(context, 30.0)


def test_divergencia_con_dcf_firme_bloquea(monkeypatch):
    report = _divergence(
        monkeypatch,
        {
            "status": "ok",
            "publishable": True,
            "expected_value": 10.0,
            "publication_blockers": [],
        },
    )
    assert report["warning"] is True
    assert report["dcf_firm"] is True
    assert report["blocking_warning"] is True


@pytest.mark.parametrize(
    "intrinsic",
    [
        # Orientativo por WACC sin fuente trazable (el caso del dorado).
        {
            "status": "partial",
            "publishable": False,
            "expected_value": 10.0,
            "publication_blockers": ["traceable_wacc"],
        },
        # Potencial extremo sin evidencia fuerte: tampoco es firme.
        {
            "status": "partial",
            "publishable": False,
            "expected_value": 10.0,
            "publication_blockers": ["extreme_upside_without_strong_evidence"],
        },
        # Estado parcial aunque la etiqueta diga publicable.
        {
            "status": "partial",
            "publishable": True,
            "expected_value": 10.0,
            "publication_blockers": [],
        },
        # Bloqueos presentes aunque estado y etiqueta digan ok.
        {
            "status": "ok",
            "publishable": True,
            "expected_value": 10.0,
            "publication_blockers": ["forecast_is_not_the_driver"],
        },
    ],
)
def test_divergencia_con_dcf_no_firme_se_declara_sin_vetar(monkeypatch, intrinsic):
    report = _divergence(monkeypatch, intrinsic)
    # El desacuerdo sigue publicado en la traza, con su motivo...
    assert report["warning"] is True
    assert report["gap_pct"] == pytest.approx(2.0)
    assert report["dcf_firm"] is False
    assert report["dcf_publication_blockers"] == intrinsic["publication_blockers"]
    # ...pero no veta unos múltiplos que sí sostienen publicación.
    assert report["blocking_warning"] is False
