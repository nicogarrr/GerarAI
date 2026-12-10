"""Escaner cripto: reglas puras con bordes estrictos pineados (en el borde NO hay senal)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services import cripto_scanner as sc

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
K = {"ts_vela": T0, "ts_funding": T0, "ts_oi": T0, "leido": T0}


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


def test_cada_senal_lleva_el_ts_de_su_fuente_en_bucket_de_vela():
    """D1+D3: ts por fuente (Kraken vs OKX) y dedup por hora de vela."""
    tk = datetime(2026, 12, 10, 11, 0, tzinfo=UTC)  # apertura de la ultima vela cerrada
    tf = datetime(2026, 12, 10, 11, 47, 13, tzinfo=UTC)  # ts que publica OKX (funding)
    to = datetime(2026, 12, 10, 11, 47, 40, tzinfo=UTC)  # ts que publica OKX (OI)
    out = sc.evaluar(
        "BTC", rsi=25.0, volumen_relativo=None, funding_tasa=0.002, oi_cambio_pct=12.0,
        ts_vela=tk, ts_funding=tf, ts_oi=to, leido=T0,
    )
    por_tipo = {s.tipo: s for s in out}
    assert por_tipo["rsi_sobreventa"].fuente == "Kraken"
    assert por_tipo["rsi_sobreventa"].ts_dato == tk  # la vela, no el ts de OKX
    # los ts de OKX caen al bucket de su hora: la dedup no depende del refresco
    assert por_tipo["funding_extremo"].ts_dato == tk
    assert por_tipo["oi_salto"].ts_dato == tk
    assert sc._hora_vela(datetime(2026, 12, 10, 11, 47, 40, tzinfo=UTC)) == tk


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


def _cliente_con_ts_oi(ts_ms: int | None):
    """Cliente mock como _cliente_mock pero con el ts de OI de OKX variable.

    ts_ms=None reproduce el fixture tal cual (04:41:40 UTC del 2026-12-10)."""
    import copy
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
        payload = copy.deepcopy(load("okx_open_interest.json")[inst])
        if ts_ms is not None:
            payload["data"][0]["ts"] = str(ts_ms)
        return httpx.Response(200, json=payload)

    return der.CriptoDerivadosClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), now=lambda: T0)


def test_dedup_por_hora_de_vela_con_ts_de_okx_movil():
    """D1, caso real del auditor: el ts de OI de OKX se mueve en cada refresco.

    Tres ticks con la MISMA condicion (OI +54 % sobre la referencia) y ts de
    OKX distintos: 03:41 (fixture), 03:23 (misma vela de 1 h) y 04:05 (vela
    nueva). Los dos primeros caen en el bucket 03:00 -> UNA senal; el tercero
    abre la vela de las 04:00 -> una senal NUEVA legitima."""
    import asyncio
    from decimal import Decimal

    from sqlalchemy import select

    from app.models.cripto_derivados import CriptoOiSnapshot
    from app.models.cripto_signal import CriptoSignal
    from app.services.connectors import cripto_spot as spot

    coins = {c.simbolo: c for c in spot.UNIVERSE}
    db = _db()
    with db:
        db.add(
            CriptoOiSnapshot(
                tenant_id=2, simbolo="BTC", contratos=Decimal("1"), usd=Decimal("1000000000"),
                ts_dato_utc=T0.replace(tzinfo=None) - timedelta(hours=24),
                leido_utc=T0.replace(tzinfo=None) - timedelta(hours=24),
            )
        )
        db.commit()
        cuenta = lambda: len(db.execute(select(CriptoSignal)).scalars().all())

        # Tick 1: fixture tal cual (ts 03:41:40 -> bucket 03:00)
        d1 = asyncio.run(sc.scan_coin(db, 2, coins["BTC"], _cliente_con_ts_oi(None), T0))
        assert [d.tipo for d in d1] == ["oi_salto"]
        assert d1[0].ts_dato == datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
        assert cuenta() == 1
        # Tick 2: OKX refresca y el ts se mueve a 03:23 dentro de la MISMA vela
        d2 = asyncio.run(sc.scan_coin(db, 2, coins["BTC"], _cliente_con_ts_oi(1796872980000), T0))
        assert [d.tipo for d in d2] == ["oi_salto"]  # la regla sigue disparando...
        assert cuenta() == 1  # ...pero NO duplica la senal (misma hora de vela)
        # Tick 3: vela nueva (04:05 -> bucket 04:00): senal nueva legitima
        asyncio.run(sc.scan_coin(db, 2, coins["BTC"], _cliente_con_ts_oi(1796875500000), T0))
        assert cuenta() == 2
        ts_guardados = sorted(r.ts_dato_utc for r in db.execute(select(CriptoSignal)).scalars().all())
        assert ts_guardados == [datetime(2026, 12, 10, 3, 0), datetime(2026, 12, 10, 4, 0)]


def test_vela_en_formacion_no_se_persiste_ni_alimenta_el_tick():
    """D2 a nivel de scan: con now dentro de la hora, la vela abierta queda fuera."""
    import asyncio
    import json
    from pathlib import Path

    import httpx
    from sqlalchemy import select

    from app.models.cripto_derivados import CriptoVela
    from app.services.connectors import cripto_derivados as der
    from app.services.connectors import cripto_spot as spot

    fx = Path(__file__).parent / "fixtures" / "cripto_derivados_2026_12_10"
    captura = datetime(2026, 12, 10, 4, 41, tzinfo=UTC)  # hora real de la captura
    vela_abierta = [1796875200, "50200.0", "50250.0", "50180.0", "50210.0", "50220.0", "3.5", 40]  # 04:00

    def handler(request: httpx.Request) -> httpx.Response:
        def load(name):
            return json.loads((fx / name).read_text(encoding="utf-8"))

        if request.url.host == "api.kraken.com":
            payload = load("kraken_ohlc.json")["BTC"]
            key = next(k for k in payload["result"] if k != "last")
            rows = [list(r) for r in payload["result"][key]] + [vela_abierta]
            return httpx.Response(200, json={"error": [], "result": {key: rows, "last": 1796875200}})
        inst = request.url.params["instId"]
        if "funding-rate" in request.url.path:
            return httpx.Response(200, json=load("okx_funding.json")[inst])
        return httpx.Response(200, json=load("okx_open_interest.json")[inst])

    cliente = der.CriptoDerivadosClient(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)), now=lambda: captura
    )
    coins = {c.simbolo: c for c in spot.UNIVERSE}
    db = _db()
    with db:
        asyncio.run(sc.scan_coin(db, 2, coins["BTC"], cliente, captura))
        ts_velas = sorted(v.ts_utc for v in db.execute(select(CriptoVela)).scalars().all())
        # la vela de las 04:00 (abierta a las 04:41) NO se persiste:
        assert ts_velas == [
            datetime(2026, 12, 10, 1, 0), datetime(2026, 12, 10, 2, 0), datetime(2026, 12, 10, 3, 0)
        ]
