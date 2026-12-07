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
