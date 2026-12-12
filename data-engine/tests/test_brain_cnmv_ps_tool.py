"""Cerebro: CNMV PS-ES tras flag apagado, ultimo por titular, N/D honesto."""
from __future__ import annotations
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.models.entities import Base, Company, Schedule13DGFiling
from app.services.brain_cnmv_ps_tool import answer_cnmv_ps_question, cnmv_ps_context

@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setenv("GERARAI_CNMV_PS_CEREBRO_ENABLED", "1")
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        co = Company(ticker="IBE", name="Iberdrola", exchange="BME", currency="EUR", company_type="operating", valuation_model="dcf")
        s.add(co); s.flush()
        for acc, pct, reg in [("cnmvps-1", 3.1, "2026-01-01"), ("cnmvps-2", 3.4, "2026-06-01")]:
            s.add(Schedule13DGFiling(tenant_id=1, accession_number=acc, form="PS-ES", parser_version="test", issuer_cik="A1",
                issuer_ticker="IBE", holder_name="Fondo X", percent_of_class=pct,
                holders=[{"holder_name":"Fondo X","pct_direct":pct,"pct_indirect":0,"pct_instruments":0,
                          "registry_date":reg,"document_url":"https://www.cnmv.es/x"}]))
        s.add(Schedule13DGFiling(tenant_id=2, accession_number="cnmvps-9", form="PS-ES", parser_version="test", issuer_cik="A1",
            issuer_ticker="IBE", holder_name="Otro Tenant", percent_of_class=9.9, holders=[]))
        s.commit()
        yield s, co

def test_ultimo_por_titular_y_tenant(db):
    s, co = db
    ctx = cnmv_ps_context(s, 1, co)
    assert len(ctx["holders"]) == 1 and ctx["holders"][0]["pct_total"] == 3.4

def test_flag_apagado_no_roba(db, monkeypatch):
    s, co = db
    monkeypatch.delenv("GERARAI_CNMV_PS_CEREBRO_ENABLED", raising=False)
    assert answer_cnmv_ps_question(s, "participaciones significativas de IBE", 1, co) is None

def test_responde_con_pct_fecha_y_cita(db):
    s, co = db
    a = answer_cnmv_ps_question(s, "¿Qué participaciones significativas tiene IBE según la CNMV?", 1, co)
    assert a is not None and "Fondo X" in a.answer and "3,40 %" in a.answer and "2026-06-01" in a.answer
    assert "N/D" in a.answer and a.sources[0]["url"].startswith("https://www.cnmv.es/")
    assert answer_cnmv_ps_question(s, "precio de IBE", 1, co) is None
