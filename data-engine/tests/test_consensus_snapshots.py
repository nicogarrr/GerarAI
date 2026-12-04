"""Snapshots del consenso de analistas (Finnhub /stock/recommendation).

Cubre: captura e inmutabilidad por periodo, la guarda de tenant (solo el
personal de Nico mientras la licencia sea de uso personal), el flag de
apertura futura y la ruta con atribucion visible. Cliente Finnhub sustituido
por un doble: sin red.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.estimates import analyst_recommendations
from app.models.analyst_consensus_snapshot import (
    FINNHUB_ATTRIBUTION,
    AnalystConsensusSnapshot,
)
from app.models.entities import Base, Company
from app.services import consensus_snapshots as svc

ROWS = [
    {"period": "2026-11-01", "strongBuy": 8, "buy": 20, "hold": 12, "sell": 1, "strongSell": 0},
    {"period": "2026-10-01", "strongBuy": 7, "buy": 19, "hold": 13, "sell": 2, "strongSell": 0},
]


class FakeFinnhub:
    def __init__(self, rows):
        self._rows = rows

    async def recommendation(self, ticker: str):
        return self._rows


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with sessionmaker(engine)() as session:
        session.add(Company(ticker="NVDA", name="NVIDIA", exchange="NASDAQ", company_type="research_candidate", valuation_model="standard_dcf"))
        session.commit()
        yield session


def _company(db) -> Company:
    return db.execute(select(Company).where(Company.ticker == "NVDA")).scalars().one()


def test_capture_creates_periods_with_attribution(db):
    created = asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(ROWS)))
    assert created == 2
    snaps = db.execute(select(AnalystConsensusSnapshot)).scalars().all()
    assert {s.period.isoformat() for s in snaps} == {"2026-11-01", "2026-10-01"}
    newest = max(snaps, key=lambda s: s.period)
    assert newest.strong_buy == 8 and newest.buy == 20 and newest.hold == 12
    assert newest.source == "finnhub"
    assert newest.attribution == FINNHUB_ATTRIBUTION
    assert newest.tenant_id == 2
    assert newest.payload["strongBuy"] == 8


def test_capture_is_idempotent_per_period(db):
    company = _company(db)
    assert asyncio.run(svc.capture_consensus(db, company, 2, client=FakeFinnhub(ROWS))) == 2
    # Segunda pasada con un periodo nuevo y los dos ya guardados: solo crea uno.
    rows = [{"period": "2026-12-01", "strongBuy": 9, "buy": 21, "hold": 10, "sell": 1, "strongSell": 0}] + ROWS
    assert asyncio.run(svc.capture_consensus(db, company, 2, client=FakeFinnhub(rows))) == 1
    assert db.execute(select(AnalystConsensusSnapshot)).scalars().all().__len__() == 3


def test_capture_skips_rows_without_valid_period(db):
    rows = [{"period": "no-fecha", "buy": 1}, {"buy": 2}] + ROWS[:1]
    assert asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(rows))) == 1


def test_tenant_guard_blocks_capture_and_read(db):
    with pytest.raises(PermissionError):
        asyncio.run(svc.capture_consensus(db, _company(db), 1, client=FakeFinnhub(ROWS)))
    asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(ROWS)))
    assert svc.latest_consensus(db, _company(db), 1) is None
    assert svc.latest_consensus(db, _company(db), 2)["period"] == "2026-11-01"


def test_open_to_all_flag_unlocks_other_tenants(db, monkeypatch):
    monkeypatch.setattr(
        svc, "get_settings", lambda: SimpleNamespace(analyst_consensus_open_to_all=True)
    )
    created = asyncio.run(svc.capture_consensus(db, _company(db), 7, client=FakeFinnhub(ROWS)))
    assert created == 2
    assert svc.latest_consensus(db, _company(db), 7) is not None


def test_route_returns_latest_with_attribution(db):
    db.info["tenant_id"] = 2
    asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(ROWS)))
    out = analyst_recommendations("NVDA", db=db)
    assert out["ticker"] == "NVDA"
    assert out["period"] == "2026-11-01"
    assert out["firms"] == 41
    assert out["attribution"] == FINNHUB_ATTRIBUTION
    assert out["source"] == "finnhub"


def test_route_404_for_other_tenants_and_without_data(db):
    asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(ROWS)))
    db.info["tenant_id"] = 1
    with pytest.raises(HTTPException) as exc:
        analyst_recommendations("NVDA", db=db)
    assert exc.value.status_code == 404
    db.info["tenant_id"] = 2
    with pytest.raises(HTTPException) as exc2:
        analyst_recommendations("AAPL", db=db)  # empresa inexistente
    assert exc2.value.status_code == 404
