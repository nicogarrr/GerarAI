"""Persistencia de derivados cripto: idempotencia y retencion declarada, con fixtures reales."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.cripto_derivados import CriptoFunding, CriptoOiSnapshot, CriptoVela
from app.models.cripto_signal import CriptoSignal
from app.services import cripto_derivados_store as store
from app.services.connectors import cripto_derivados as der
from app.services.connectors import cripto_spot as spot

FX = Path(__file__).parent / "fixtures" / "cripto_derivados_2026_12_10"
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
TENANT = 2
COINS = {c.simbolo: c for c in spot.UNIVERSE}


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[
            CriptoVela.__table__,
            CriptoFunding.__table__,
            CriptoOiSnapshot.__table__,
            CriptoSignal.__table__,
        ],
    )
    with Session(engine) as session:
        yield session


def load(name: str):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def test_save_velas_idempotente_con_fixture_real(db):
    velas = der.parse_kraken_ohlc(load("kraken_ohlc.json")["BTC"], COINS["BTC"], now=T0)
    assert store.save_velas(db, TENANT, velas) == 3
    assert store.save_velas(db, TENANT, velas) == 0  # regrabar no duplica
    rows = db.execute(select(CriptoVela)).scalars().all()
    assert len(rows) == 3
    v = rows[0]
    assert (v.simbolo, v.fuente, v.intervalo_min, v.tenant_id) == ("BTC", "Kraken", 60, TENANT)
    assert v.ts_utc == datetime(2026, 12, 10, 1, 0)  # sqlite la devuelve naive UTC
    assert float(v.apertura) == 49716.5 and float(v.volumen) == pytest.approx(367.94585202, abs=1e-8)
    assert store.save_velas(db, TENANT, []) == 0


def test_save_velas_no_mezcla_tenants(db):
    velas = der.parse_kraken_ohlc(load("kraken_ohlc.json")["BTC"], COINS["BTC"], now=T0)
    assert store.save_velas(db, 2, velas) == 3
    assert store.save_velas(db, 7, velas) == 3  # otra serie: otro tenant
    n = db.execute(select(func.count()).select_from(CriptoVela)).scalar_one()
    assert n == 6


def test_save_funding_idempotente_y_precision(db):
    f = der.parse_okx_funding(load("okx_funding.json")["BTC-USDT-SWAP"], "BTC", T0)
    assert store.save_funding(db, TENANT, f) is True
    assert store.save_funding(db, TENANT, f) is False
    row = db.execute(select(CriptoFunding)).scalar_one()
    assert float(row.tasa) == pytest.approx(-0.0000336664599349, abs=1e-15)
    assert row.proxima_tasa is None  # nextFundingRate "" en la captura real
    assert row.ts_funding_utc == datetime(2026, 12, 10, 8, 0)
    assert row.leido_utc == datetime(2026, 12, 10, 12, 0)


def test_save_oi_idempotente(db):
    o = der.parse_okx_oi(load("okx_open_interest.json")["BTC-USDT-SWAP"], "BTC", T0)
    assert store.save_oi(db, TENANT, o) is True
    assert store.save_oi(db, TENANT, o) is False
    row = db.execute(select(CriptoOiSnapshot)).scalar_one()
    assert float(row.usd) == pytest.approx(1540294813.47694520297164, rel=1e-9)
    assert row.ts_dato_utc == datetime(2026, 12, 10, 3, 41, 40, 785000)


def test_purge_respeta_la_retencion_declarada_en_el_borde(db):
    assert (store.RETENCION_VELAS_DIAS, store.RETENCION_FUNDING_DIAS, store.RETENCION_OI_DIAS) == (120, 120, 30)
    t = T0.replace(tzinfo=None)
    vieja_v, borde_v = t - timedelta(days=121), t - timedelta(days=120)  # el borde SE QUEDA
    vieja_f, borde_f = t - timedelta(days=121), t - timedelta(days=120)
    viejo_o, borde_o = t - timedelta(days=31), t - timedelta(days=30)
    for ts in (vieja_v, borde_v):
        db.add(CriptoVela(tenant_id=TENANT, simbolo="BTC", fuente="Kraken", intervalo_min=60, ts_utc=ts,
                          apertura=1, maximo=1, minimo=1, cierre=1, volumen=1))
    for ts in (vieja_f, borde_f):
        db.add(CriptoFunding(tenant_id=TENANT, simbolo="BTC", tasa=Decimal("0.0001"), proxima_tasa=None,
                             ts_funding_utc=ts, ts_dato_utc=ts, leido_utc=ts))
    for ts in (viejo_o, borde_o):
        db.add(CriptoOiSnapshot(tenant_id=TENANT, simbolo="BTC", contratos=1, usd=1,
                                ts_dato_utc=ts, leido_utc=ts))
    db.commit()
    borradas = store.purge_retencion(db, T0)
    assert borradas == {"cripto_velas": 1, "cripto_funding": 1, "cripto_oi_snapshots": 1}
    assert db.execute(select(func.count()).select_from(CriptoVela)).scalar_one() == 1
    assert db.execute(select(func.count()).select_from(CriptoFunding)).scalar_one() == 1
    assert db.execute(select(func.count()).select_from(CriptoOiSnapshot)).scalar_one() == 1


def test_save_signals_idempotente(db):
    from app.services.cripto_scanner import SignalDraft

    s = SignalDraft(simbolo="BTC", tipo="rsi_sobreventa", valor=29.99, umbral=30.0,
                    fuente="Kraken", ts_dato=T0, leido=T0)
    assert store.save_signals(db, TENANT, [s]) == 1
    assert store.save_signals(db, TENANT, [s]) == 0  # reevaluar no duplica
    otro_tenant = SignalDraft(**{**s.__dict__})
    assert store.save_signals(db, 7, [otro_tenant]) == 1  # otra serie: otro tenant
    mismo_ts_otro_tipo = SignalDraft(simbolo="BTC", tipo="volumen_anomalo", valor=3.1, umbral=2.0,
                                     fuente="Kraken", ts_dato=T0, leido=T0)
    assert store.save_signals(db, TENANT, [mismo_ts_otro_tipo]) == 1
    row = db.execute(select(CriptoSignal).where(CriptoSignal.tenant_id == TENANT)).scalars().all()
    assert {(r.tipo, float(r.valor), float(r.umbral), r.fuente) for r in row} == {
        ("rsi_sobreventa", 29.99, 30.0, "Kraken"), ("volumen_anomalo", 3.1, 2.0, "Kraken")
    }
    assert store.save_signals(db, TENANT, []) == 0
