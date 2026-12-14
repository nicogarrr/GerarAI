"""Inferencia de objetivos solo en estados inferibles (insufficient_data, quema_de_caja).

Mutante cubierto: anadir "draft" a _INFERABLE_STATUSES haria que una tesis en
borrador (con valoracion ya calculada) intentara inferir el margen FCF por LLM.
Un draft no es un hueco de datos: no se infiere nada.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base as CoreBase  # noqa: F401
from app.models.entities import Base, Company


@pytest.fixture()
def db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        s.info["tenant_id"] = 1
        yield s
    eng.dispose()


def test_status_draft_no_infiere_objetivo_fcf(db, monkeypatch):
    from app.services import thesis_input_inference as mod
    from app.services.valuation_service import ValuationService
    from app.valuation.engines import base as engines_base

    company = Company(
        ticker="DRF",
        name="Drf",
        exchange="NASDAQ",
        company_type="growth",
        valuation_model="pre_revenue",
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    monkeypatch.setattr(mod, "refresh_fmp_for_cross_check", lambda *a: "ok")
    monkeypatch.setattr(engines_base, "traceable_wacc", lambda *a: object())
    monkeypatch.setattr(mod, "_prepare_sector_inputs", lambda *a: {})
    monkeypatch.setattr(
        ValuationService,
        "value_company",
        lambda *a: {"status": "draft", "missing_inputs": ["non_negative_fcf_margin"]},
    )
    out = mod.prepare_missing_inputs(db, company)
    assert out["fcf_margin_target"] == "no_aplica"


def _company(db, ticker="ASTS"):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ",
        company_type="growth", valuation_model="pre_revenue", factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_wacc_ausente_se_infiere_con_llm_etiquetado(db, monkeypatch):
    """Sin WACC trazable tras la métrica: se infiere WACC (+terminal) con el
    LLM mockeado; queda como supuesto inferido, nunca oficial."""
    from types import SimpleNamespace

    from app.services import inferred_input_llm_service as llm_mod
    from app.services import thesis_input_inference as mod
    from app.services.metric_calculation_service import MetricCalculationService
    from app.services.valuation_service import ValuationService
    from app.valuation.engines import base as engines_base

    company = _company(db)
    monkeypatch.setattr(mod, "refresh_fmp_for_cross_check", lambda *a: "ok")
    monkeypatch.setattr(engines_base, "traceable_wacc", lambda *a: None)
    monkeypatch.setattr(
        MetricCalculationService, "calculate",
        lambda *a, **k: SimpleNamespace(status="insufficient_data"),
    )
    monkeypatch.setattr(mod, "_prepare_sector_inputs", lambda *a: {})
    monkeypatch.setattr(
        ValuationService, "value_company",
        lambda *a: {"status": "draft", "missing_inputs": []},
    )
    calls = []

    async def fake_infer(db_, ticker, *, input_key, **kwargs):
        calls.append((ticker, input_key))
        return SimpleNamespace(value=0.12 if input_key == "wacc" else 0.025)

    monkeypatch.setattr(llm_mod, "infer_input", fake_infer)
    out = mod.prepare_missing_inputs(db, company)
    assert calls == [("ASTS", "wacc"), ("ASTS", "terminal_growth")]
    assert out["wacc_inferred"].startswith("inferido")
    assert out["terminal_growth_inferred"].startswith("inferido")


def test_sin_cuota_llm_no_se_finge_inferencia(db, monkeypatch):
    """Cerebro sin cuota: se anota el motivo y no hay cifra inventada; en la
    siguiente valoración con cuota se poblará solo."""
    from types import SimpleNamespace

    from app.services import inferred_input_llm_service as llm_mod
    from app.services import thesis_input_inference as mod
    from app.services.metric_calculation_service import MetricCalculationService
    from app.services.valuation_service import ValuationService
    from app.valuation.engines import base as engines_base

    company = _company(db, "RKLB")
    monkeypatch.setattr(mod, "refresh_fmp_for_cross_check", lambda *a: "ok")
    monkeypatch.setattr(engines_base, "traceable_wacc", lambda *a: None)
    monkeypatch.setattr(
        MetricCalculationService, "calculate",
        lambda *a, **k: SimpleNamespace(status="insufficient_data"),
    )
    monkeypatch.setattr(mod, "_prepare_sector_inputs", lambda *a: {})
    monkeypatch.setattr(
        ValuationService, "value_company",
        lambda *a: {"status": "draft", "missing_inputs": []},
    )

    async def no_quota(db_, ticker, *, input_key, **kwargs):
        raise llm_mod.InferenceRejected("presupuesto_agotado")

    monkeypatch.setattr(llm_mod, "infer_input", no_quota)
    out = mod.prepare_missing_inputs(db, company)
    assert out["wacc_inferred"] == "omitido:presupuesto_agotado"
    assert "terminal_growth_inferred" not in out
