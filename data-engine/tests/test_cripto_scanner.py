"""Escaner cripto: reglas puras con bordes estrictos pineados (en el borde NO hay senal)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services import cripto_scanner as sc

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
K = {"ts_dato": T0, "leido": T0}


def ev(simbolo="BTC", **kw):
    base = {"rsi": None, "volumen_relativo": None, "funding_tasa": None, "oi_cambio_pct": None}
    return sc.evaluar(simbolo, **(base | kw), **K)


def test_umbrales_declarados_pineados():
    assert (sc.RSI_SOBREVENTA, sc.RSI_SOBRECOMPRA) == (30.0, 70.0)
    assert (sc.VOLUMEN_ANOMALO, sc.FUNDING_EXTREMO_ABS, sc.OI_SALTO_PCT) == (2.0, 0.001, 10.0)


def test_sin_datos_no_hay_senal():
    assert ev() == []


def test_rsi_borde_estricto():
    assert ev(rsi=30.0) == []  # en el borde NO dispara
    assert ev(rsi=70.0) == []
    (s,) = ev(rsi=29.99)
    assert s.tipo == "rsi_sobreventa" and s.valor == 29.99 and s.umbral == 30.0 and s.fuente == "Kraken"
    (s,) = ev(rsi=70.01)
    assert s.tipo == "rsi_sobrecompra" and s.fuente == "Kraken"


def test_volumen_borde_estricto():
    assert ev(volumen_relativo=2.0) == []
    (s,) = ev(volumen_relativo=2.01)
    assert s.tipo == "volumen_anomalo" and s.umbral == 2.0


def test_funding_extremo_en_ambos_signos():
    assert ev(funding_tasa=0.001) == []  # borde estricto
    assert ev(funding_tasa=-0.001) == []
    (s,) = ev(funding_tasa=-0.0015)
    assert s.tipo == "funding_extremo" and s.valor == -0.0015 and s.fuente == "OKX"
    (s,) = ev(funding_tasa=0.0015)
    assert s.tipo == "funding_extremo"


def test_oi_salto_en_ambos_signos():
    assert ev(oi_cambio_pct=10.0) == [] and ev(oi_cambio_pct=-10.0) == []
    (s,) = ev(oi_cambio_pct=-12.5)
    assert s.tipo == "oi_salto" and s.valor == -12.5 and s.umbral == 10.0 and s.fuente == "OKX"


def test_varias_reglas_a_la_vez_y_tiempos():
    out = ev("SOL", rsi=25.0, volumen_relativo=3.0, funding_tasa=-0.002, oi_cambio_pct=15.0)
    assert [s.tipo for s in out] == ["rsi_sobreventa", "volumen_anomalo", "funding_extremo", "oi_salto"]
    assert all(s.simbolo == "SOL" and s.ts_dato == T0 and s.leido == T0 for s in out)


def _db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.database import Base
    from app.models.cripto_derivados import CriptoFunding, CriptoOiSnapshot, CriptoVela
    from app.models.cripto_signal import CriptoSignal

    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[CriptoVela.__table__, CriptoFunding.__table__, CriptoOiSnapshot.__table__, CriptoSignal.__table__],
    )
    return Session(engine)


def _cliente_mock():
    import json
    from pathlib import Path

    import httpx

    from app.services.connectors import cripto_derivados as der

    fx = Path(__file__).parent / "fixtures" / "cripto_derivados_2026_12_10"

    def handler(request: httpx.Request) -> httpx.Response:
        def load(name):
            return json.loads((fx / name).read_text(encoding="utf-8"))

        if request.url.host == "api.kraken.com":
            return httpx.Response(200, json=load("kraken_ohlc.json")["BTC"])
        inst = request.url.params["instId"]
        if "funding-rate" in request.url.path:
            return httpx.Response(200, json=load("okx_funding.json")[inst])
        return httpx.Response(200, json=load("okx_open_interest.json")[inst])

    return der.CriptoDerivadosClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), now=lambda: T0)


def test_scan_coin_persiste_y_evalua_con_fixtures_reales():
    import asyncio
    from decimal import Decimal

    from sqlalchemy import select

    from app.models.cripto_derivados import CriptoFunding, CriptoOiSnapshot, CriptoVela
    from app.models.cripto_signal import CriptoSignal
    from app.services.connectors import cripto_spot as spot

    coins = {c.simbolo: c for c in spot.UNIVERSE}
    db = _db()
    with db:
        # Referencia de OI de hace 24 h (dentro de la ventana 23-25 h): 1.000 M$.
        db.add(
            CriptoOiSnapshot(
                tenant_id=2, simbolo="BTC", contratos=Decimal("1"), usd=Decimal("1000000000"),
                ts_dato_utc=T0.replace(tzinfo=None) - timedelta(hours=24),
                leido_utc=T0.replace(tzinfo=None) - timedelta(hours=24),
            )
        )
        db.commit()
        drafts = asyncio.run(sc.scan_coin(db, 2, coins["BTC"], _cliente_mock(), T0))
        # Fixture real: funding -0,0000337 (no extremo), 3 velas (sin RSI/volumen), OI 1.540 M$
        # contra 1.000 M$ = +54,0 % -> UNICA senal: oi_salto.
        assert [d.tipo for d in drafts] == ["oi_salto"]
        assert drafts[0].valor == pytest.approx(54.02948134769452, rel=1e-6)
        rows = db.execute(select(CriptoSignal)).scalars().all()
        assert len(rows) == 1 and rows[0].tipo == "oi_salto" and rows[0].fuente == "OKX"
        assert len(db.execute(select(CriptoVela)).scalars().all()) == 3
        assert len(db.execute(select(CriptoFunding)).scalars().all()) == 1
        assert len(db.execute(select(CriptoOiSnapshot)).scalars().all()) == 2
        # Reevaluar la misma lectura no duplica nada.
        drafts2 = asyncio.run(sc.scan_coin(db, 2, coins["BTC"], _cliente_mock(), T0))
        assert len(drafts2) == 1 and len(db.execute(select(CriptoSignal)).scalars().all()) == 1


def test_oi_cambio_pct_bordes_de_ventana_y_sin_referencia():
    from decimal import Decimal

    from app.models.cripto_derivados import CriptoOiSnapshot

    db = _db()
    with db:
        assert sc.oi_cambio_pct_24h(db, 2, "BTC", 1100.0, T0) is None  # sin referencia
        t = T0.replace(tzinfo=None)
        db.add(CriptoOiSnapshot(tenant_id=2, simbolo="BTC", contratos=1, usd=Decimal("1000"),
                                ts_dato_utc=t - timedelta(hours=24), leido_utc=t - timedelta(hours=24)))
        db.commit()
        assert sc.oi_cambio_pct_24h(db, 2, "BTC", 1100.0, T0) == pytest.approx(10.0)
        assert sc.oi_cambio_pct_24h(db, 7, "BTC", 1100.0, T0) is None  # otro tenant: sin referencia
