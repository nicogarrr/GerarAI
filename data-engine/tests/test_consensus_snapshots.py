"""Snapshots del consenso de analistas (Finnhub /stock/recommendation).

Cubre: captura e inmutabilidad por periodo, la guarda de tenant (solo el
personal de Nico mientras la licencia sea de uso personal), el flag de
apertura futura y la ruta con atribucion visible. Cliente Finnhub sustituido
por un doble: sin red.
"""
from __future__ import annotations

import asyncio
from datetime import date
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


def test_route_404_existing_company_without_snapshot(db):
    # Empresa existente (NVDA) y tenant autorizado, sin snapshot: 404 con la
    # clave consensus_not_found (regresion del KeyError que daba 500).
    db.info["tenant_id"] = 2
    with pytest.raises(HTTPException) as exc:
        analyst_recommendations("NVDA", db=db)
    assert exc.value.status_code == 404
    assert "consenso" in exc.value.detail.lower()


def test_latest_consensus_filters_by_tenant_with_flag_open(db, monkeypatch):
    # Con el flag abierto y filas de dos tenants, la del OTRO tenant es mas
    # reciente: quitar el filtro tenant_id de la consulta devolveria la fila
    # ajena y este test fallaria.
    monkeypatch.setattr(
        svc, "get_settings", lambda: SimpleNamespace(analyst_consensus_open_to_all=True)
    )
    company = _company(db)
    asyncio.run(svc.capture_consensus(db, company, 1, client=FakeFinnhub(
        [{"period": "2026-12-01", "strongBuy": 1, "buy": 1, "hold": 1, "sell": 1, "strongSell": 1}]
    )))
    asyncio.run(svc.capture_consensus(db, company, 2, client=FakeFinnhub(ROWS)))
    out = svc.latest_consensus(db, company, 2)
    assert out is not None
    assert out["period"] == "2026-11-01"  # la del tenant 2, no la mas reciente ajena
    assert svc.latest_consensus(db, company, 1)["period"] == "2026-12-01"


def test_capture_existing_set_is_scoped_by_tenant(db, monkeypatch):
    # Un periodo ya guardado por OTRO tenant no impide capturarlo para el
    # propio: quitar tenant_id del set 'existing' saltaria la fila y este
    # test fallaria.
    monkeypatch.setattr(
        svc, "get_settings", lambda: SimpleNamespace(analyst_consensus_open_to_all=True)
    )
    company = _company(db)
    assert asyncio.run(svc.capture_consensus(db, company, 1, client=FakeFinnhub(ROWS))) == 2
    assert asyncio.run(svc.capture_consensus(db, company, 2, client=FakeFinnhub(ROWS))) == 2
    snaps = db.execute(select(AnalystConsensusSnapshot)).scalars().all()
    assert len(snaps) == 4
    assert {s.tenant_id for s in snaps} == {1, 2}


def test_latest_consensus_guard_with_rows_of_closed_tenant(db):
    # Fila del tenant 1 escrita con el flag abierto; al cerrarlo, la guarda
    # interna sigue devolviendo None aunque haya datos.
    company = _company(db)
    db.add(AnalystConsensusSnapshot(
        tenant_id=1, company_id=company.id, period=date(2026, 11, 1),
        strong_buy=1, buy=2, hold=3, sell=4, strong_sell=5,
        source="finnhub", attribution=FINNHUB_ATTRIBUTION, payload={},
    ))
    db.commit()
    assert svc.latest_consensus(db, company, 1) is None


def test_daily_job_skips_when_flag_off(db, monkeypatch):
    # Flag diario apagado: ni Finnhub ni la BD; el motivo lo dice.
    monkeypatch.setattr(
        svc,
        "get_settings",
        lambda: SimpleNamespace(
            analyst_consensus_open_to_all=False,
            analyst_consensus_daily_capture_enabled=False,
        ),
    )
    out = svc.capture_tracked_consensus()
    assert out["skipped"] is True
    assert "daily_capture_enabled" in out["reason"]


def test_daily_job_skips_unauthorized_tenant(db, monkeypatch):
    # consensus_allowed False => ni Finnhub ni la BD se tocan.
    calls = []

    async def fake_capture(*a, **k):
        calls.append(1)
        return 0

    monkeypatch.setattr(svc, "consensus_allowed", lambda _t: False)
    monkeypatch.setattr(svc, "get_settings", lambda: _settings_daily())
    monkeypatch.setattr(svc, "capture_consensus", fake_capture)
    out = svc.capture_tracked_consensus()
    assert out["skipped"] is True
    assert out["reason"] == "tenant no autorizado"
    assert calls == []


def _settings_daily(open_to_all=False):
    return SimpleNamespace(
        analyst_consensus_open_to_all=open_to_all,
        analyst_consensus_daily_capture_enabled=True,
    )


def test_daily_job_uses_tenant_2_and_skips_unknown_company(db, monkeypatch):
    # watchlist_tickers recibe el tenant personal (no None, que mezclaria
    # tickers de todos los tenants) y una empresa inexistente se salta.
    import app.core.database as database
    import app.services.insider_monitor as insider_monitor

    seen = {}

    def fake_watchlist(_db, tenant_id):
        seen["tenant_id"] = tenant_id
        return ["NVDA", "GHOST"]

    calls = []

    async def fake_capture(_db, company, tenant_id, *, client=None):
        calls.append((company.ticker, tenant_id))
        return 2

    monkeypatch.setattr(svc, "get_settings", lambda: _settings_daily())
    monkeypatch.setattr(insider_monitor, "watchlist_tickers", fake_watchlist)
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    monkeypatch.setattr(svc, "capture_consensus", fake_capture)
    out = svc.capture_tracked_consensus()
    assert seen["tenant_id"] == 2
    assert calls == [("NVDA", 2)]  # GHOST no esta en BD: se salta
    assert out == {"captured": 2, "tickers": 2, "failed": []}


def test_daily_job_one_failure_does_not_stop_others(db, monkeypatch):
    import app.core.database as database
    import app.services.insider_monitor as insider_monitor

    monkeypatch.setattr(
        insider_monitor, "watchlist_tickers", lambda _db, tenant_id: ["NVDA", "FAIL"]
    )
    monkeypatch.setattr(database, "SessionLocal", lambda: db)
    monkeypatch.setattr(svc, "get_settings", lambda: _settings_daily())
    db.add(Company(ticker="FAIL", name="Fail Co", exchange="NASDAQ",
                   company_type="research_candidate", valuation_model="standard_dcf"))
    db.commit()

    async def flaky(_db, company, tenant_id, *, client=None):
        if company.ticker == "FAIL":
            raise RuntimeError("finnhub caido")
        return 3

    monkeypatch.setattr(svc, "capture_consensus", flaky)
    out = svc.capture_tracked_consensus()
    assert out == {"captured": 3, "tickers": 2, "failed": ["FAIL"]}
    # La sesion sigue viva tras el rollback del fallo.
    assert _company(db) is not None


def test_daily_job_registered_in_scheduler():
    from app.workers import scheduler

    jobs = scheduler.build_scheduler(background=True).get_jobs()
    assert "consensus_snapshots_daily" in {j.id for j in jobs}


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


def test_cifra_ausente_se_guarda_none_y_se_sirve_null(db):
    """Ausente != 0: una categoria que Finnhub no publica queda NULL y se sirve null."""
    rows = [{"period": "2026-11-01", "buy": 20, "hold": 12}]  # sin strongBuy/sell/strongSell
    assert asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(rows))) == 1
    snap = db.execute(select(AnalystConsensusSnapshot)).scalars().one()
    assert snap.strong_buy is None and snap.sell is None and snap.strong_sell is None
    assert snap.buy == 20 and snap.hold == 12
    out = svc.latest_consensus(db, _company(db), 2)
    assert out["strong_buy"] is None and out["sell"] is None and out["strong_sell"] is None
    assert out["buy"] == 20 and out["hold"] == 12
    assert out["firms"] is None  # total desconocido: falta una categoria


def test_cero_real_se_conserva_cero(db):
    """Un 0 publicado por la fuente es un dato: se conserva y el total suma."""
    rows = [{"period": "2026-11-01", "strongBuy": 0, "buy": 3, "hold": 2, "sell": 0, "strongSell": 0}]
    assert asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(rows))) == 1
    snap = db.execute(select(AnalystConsensusSnapshot)).scalars().one()
    assert snap.strong_buy == 0 and snap.sell == 0 and snap.strong_sell == 0
    out = svc.latest_consensus(db, _company(db), 2)
    assert out["strong_buy"] == 0 and out["firms"] == 5


def test_valor_ilegible_es_ausente_no_cero(db):
    """Un valor que no se puede leer tampoco es un 0: se trata como ausente."""
    rows = [{"period": "2026-11-01", "strongBuy": "manchego", "buy": 3, "hold": 2, "sell": 1, "strongSell": 0}]
    assert asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(rows))) == 1
    snap = db.execute(select(AnalystConsensusSnapshot)).scalars().one()
    assert snap.strong_buy is None and snap.buy == 3


def test_route_sirve_null_no_cero_cuando_la_fuente_no_publica(db):
    """El contrato de la API sirve null (N/D), nunca 0, para una categoria ausente."""
    db.info["tenant_id"] = 2
    rows = [{"period": "2026-11-01", "buy": 20, "hold": 12}]
    asyncio.run(svc.capture_consensus(db, _company(db), 2, client=FakeFinnhub(rows)))
    out = analyst_recommendations("NVDA", db=db)
    assert out["strong_buy"] is None and out["sell"] is None and out["strong_sell"] is None
    assert out["firms"] is None
    assert out["buy"] == 20 and out["hold"] == 12


def test_fila_creada_sin_conteos_queda_null_no_cero(db):
    """Sin default 0 en el modelo: una fila creada sin la cifra queda NULL."""
    company = _company(db)
    db.add(AnalystConsensusSnapshot(
        tenant_id=2, company_id=company.id, period=date(2026, 11, 1),
        source="finnhub", attribution=FINNHUB_ATTRIBUTION, payload={},
    ))
    db.commit()
    snap = db.execute(select(AnalystConsensusSnapshot)).scalars().one()
    assert snap.strong_buy is None and snap.buy is None and snap.hold is None
    assert snap.sell is None and snap.strong_sell is None
