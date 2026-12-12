"""A24-4: job de cortos tras flag apagado, sin red por defecto."""
from __future__ import annotations
import asyncio
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.models.entities import Base, Company, Position
from app.services import short_positions_service as svc

def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = Session(engine)
    s.info["tenant_id"] = 1
    co = Company(ticker="IBE", name="Iberdrola", exchange="BME", currency="EUR", company_type="operating", valuation_model="dcf")
    s.add(co); s.flush()
    s.add(Position(tenant_id=1, company_id=co.id, quantity=10))
    s.commit()
    return s, co

def test_flag_apagado_sin_red_ni_escritura(monkeypatch):
    monkeypatch.delenv("GERARAI_SHORTS_REFRESH_JOB_ENABLED", raising=False)
    s, _ = _db()
    out = asyncio.run(svc.refresh_shorts_for_tenant(s))
    assert out == {"status": "disabled", "flag": "GERARAI_SHORTS_REFRESH_JOB_ENABLED", "refreshed": 0}

def test_encendido_refresca_solo_cartera(monkeypatch):
    monkeypatch.setenv("GERARAI_SHORTS_REFRESH_JOB_ENABLED", "1")
    s, co = _db()
    seen = []
    async def fake(db, company):
        seen.append(company.ticker); return {"status": "available"}
    monkeypatch.setattr(svc, "refresh_shorts", fake)
    out = asyncio.run(svc.refresh_shorts_for_tenant(s))
    assert seen == ["IBE"] and out["refreshed"] == 1 and out["errors"] == 0
