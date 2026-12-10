"""PR 11 ciclo del escaner: un tick encadena scan -> paper -> alertas, idempotente."""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.cripto_derivados import CriptoFunding, CriptoOiSnapshot, CriptoVela
from app.models.cripto_paper import CriptoPaperTrade
from app.models.cripto_signal import CriptoSignal
from app.models.entities import AlertDelivery, ResearchAlert
from app.services.connectors import cripto_derivados as der
from app.services.connectors import cripto_spot as spot_mod
from app.services.cripto_activacion_service import ciclo_escaner

FX = Path(__file__).parent / "fixtures" / "cripto_derivados_2026_12_10"
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
TENANT = 2
TABLAS = [CriptoVela.__table__, CriptoFunding.__table__, CriptoOiSnapshot.__table__,
          CriptoSignal.__table__, CriptoPaperTrade.__table__, ResearchAlert.__table__,
          AlertDelivery.__table__]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=TABLAS)
    with Session(engine) as session:
        yield session


FX_SPOT = Path(__file__).parent / "fixtures" / "cripto_mercado_2026_12_10"


def _cliente(funding_rate="-0.0000337"):
    def handler(request: httpx.Request) -> httpx.Response:
        def load(name):
            return json.loads((FX / name).read_text(encoding="utf-8"))

        if request.url.host == "api.kraken.com":
            if request.url.path.endswith("/Ticker"):
                return httpx.Response(
                    200, json=json.loads((FX_SPOT / "kraken_ticker.json").read_text(encoding="utf-8"))
                )
            # Mismo OHLC real para cada moneda, reclaveado a su par Kraken.
            from app.services.connectors import cripto_spot as spot

            payload = load("kraken_ohlc.json")["BTC"]
            rows = next(v for k, v in payload["result"].items() if k != "last")
            coin = next(c for c in spot.UNIVERSE if c.kraken_pair == request.url.params["pair"])
            return httpx.Response(200, json={"error": [], "result": {coin.kraken_keys[0]: rows, "last": payload["result"]["last"]}})
        inst = request.url.params["instId"]
        if "funding-rate" in request.url.path:
            payload = load("okx_funding.json")[inst]
            payload["data"][0]["fundingRate"] = funding_rate
            return httpx.Response(200, json=payload)
        return httpx.Response(200, json=load("okx_open_interest.json")[inst])

    transport = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    spot_client = spot_mod.CriptoSpotClient(transport, now=lambda: T0)
    return der.CriptoDerivadosClient(transport, now=lambda: T0), spot_client


class TestCiclo:
    def test_tick_sin_senales_direccionales(self, db):
        # funding normal -> solo oi_salto si hay referencia; sin referencia: 0 senales
        r = asyncio.run(ciclo_escaner(db, TENANT, (c := _cliente())[0], T0, c[1]))
        assert r["monedas"] == 8
        assert r["senales_del_tick"] == 0 and r["paper_abiertos"] == 0
        assert r["paper_cerrados"] == 0 and r["alertas_creadas"] == 0
        # pero las lecturas se persistieron: 8 monedas x 3 velas del fixture
        assert db.execute(select(func.count()).select_from(CriptoVela)).scalar_one() == 24

    def test_tick_con_funding_extremo_abre_paper_y_alerta(self, db):
        r = asyncio.run(ciclo_escaner(db, TENANT, (c := _cliente(funding_rate="-0.5"))[0], T0, c[1]))
        # funding -0,5 % < -0,1 % -> funding_extremo en las 8 monedas (tasa negativa -> long)
        assert r["senales_del_tick"] == 8
        assert r["paper_abiertos"] == 8
        assert r["alertas_creadas"] == 8
        tr = db.execute(select(CriptoPaperTrade)).scalars().first()
        assert tr.direccion == "long" and tr.status == "open"
        # L1: entrada = precio VIVO del Ticker de Kraken (fixture real 50266,2),
        # NO el cierre de la ultima vela cerrada (48994,5, de hace hasta 1 h)
        assert tr.entrada_precio == Decimal("50266.2")
        # y la hora guardada es la de la lectura del precio, no la de la vela
        assert tr.entrada_leido_utc == T0.replace(tzinfo=None)

    def test_tick_repetido_no_duplica_nada(self, db):
        asyncio.run(ciclo_escaner(db, TENANT, (c := _cliente(funding_rate="-0.5"))[0], T0, c[1]))
        r2 = asyncio.run(ciclo_escaner(db, TENANT, (c := _cliente(funding_rate="-0.5"))[0], T0, c[1]))
        assert r2["senales_del_tick"] == 8  # se releen pero...
        assert r2["paper_abiertos"] == 0  # ...paper no duplica (unique por signal_id)
        assert r2["alertas_creadas"] == 0  # ...ni alertas (fingerprint)
        assert db.execute(select(func.count()).select_from(CriptoSignal)).scalar_one() == 8
        assert db.execute(select(func.count()).select_from(CriptoPaperTrade)).scalar_one() == 8
        assert db.execute(select(func.count()).select_from(ResearchAlert)).scalar_one() == 8

    def test_entrada_paper_es_precio_vivo_no_vela_persistida(self, db):
        """L1: el fill es el Ticker vivo; ninguna vela persistida (de ningun
        tenant) puede contaminar la entrada. Fila envenenada a 999999 en el
        tenant 7 Y cierre distinto en el propio: la entrada es 50266,2."""
        for tenant, cierre in ((7, Decimal("999999")), (TENANT, Decimal("48994.5"))):
            for simbolo in ["BTC", "ETH", "SOL", "DOGE", "XRP", "ADA", "LINK", "AVAX"]:
                db.add(CriptoVela(
                    tenant_id=tenant, simbolo=simbolo, fuente="kraken", intervalo_min=60,
                    ts_utc=(T0 + timedelta(hours=1)).replace(tzinfo=None),
                    apertura=Decimal("1"), maximo=Decimal("1"), minimo=Decimal("1"),
                    cierre=cierre, volumen=Decimal("1"),
                ))
        db.commit()
        r = asyncio.run(ciclo_escaner(db, TENANT, (c := _cliente(funding_rate="-0.5"))[0], T0, c[1]))
        assert r["paper_abiertos"] == 8 and r["precio_fuente"] == "kraken_ticker"
        tr = db.execute(select(CriptoPaperTrade).where(CriptoPaperTrade.simbolo == "BTC")).scalars().one()
        assert tr.entrada_precio == Decimal("50266.2")

    def test_ticker_caido_no_abre_ni_cierra_nada(self, db):
        """L1: sin precio vivo no hay fill (nunca a precio rancio o inventado)."""
        der_client, _ = _cliente(funding_rate="-0.5")

        class _SpotCaido:
            async def kraken(self):
                from app.services.connectors.cripto_spot import CriptoSpotError

                raise CriptoSpotError("ticker caido")

        r = asyncio.run(ciclo_escaner(db, TENANT, der_client, T0, _SpotCaido()))
        assert r["senales_del_tick"] == 8  # las senales se graban igual
        assert r["precio_fuente"] == "sin_precio_vivo"
        assert r["paper_abiertos"] == 0 and r["paper_cerrados"] == 0
        assert db.execute(select(func.count()).select_from(CriptoPaperTrade)).scalar_one() == 0

    def test_cierre_por_horizonte_en_tick_posterior(self, db):
        c0 = _cliente(funding_rate="-0.5")
        asyncio.run(ciclo_escaner(db, TENANT, c0[0], T0, c0[1]))
        # Tick 25 h despues con el mismo cliente: abiertos cumplen horizonte
        r = asyncio.run(ciclo_escaner(db, TENANT, (c := _cliente(funding_rate="-0.5"))[0], T0 + timedelta(hours=25), c[1]))
        assert r["paper_cerrados"] == 8
        tr = db.execute(select(CriptoPaperTrade)).scalars().first()
        assert tr.status == "closed" and tr.pnl_pct_neto is not None
