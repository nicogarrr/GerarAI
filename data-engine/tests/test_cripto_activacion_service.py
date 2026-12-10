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


def _cliente(funding_rate="-0.0000337"):
    def handler(request: httpx.Request) -> httpx.Response:
        def load(name):
            return json.loads((FX / name).read_text(encoding="utf-8"))

        if request.url.host == "api.kraken.com":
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

    return der.CriptoDerivadosClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)), now=lambda: T0)


class TestCiclo:
    def test_tick_sin_senales_direccionales(self, db):
        # funding normal -> solo oi_salto si hay referencia; sin referencia: 0 senales
        r = asyncio.run(ciclo_escaner(db, TENANT, _cliente(), T0))
        assert r["monedas"] == 8
        assert r["senales_del_tick"] == 0 and r["paper_abiertos"] == 0
        assert r["paper_cerrados"] == 0 and r["alertas_creadas"] == 0
        # pero las lecturas se persistieron: 8 monedas x 3 velas del fixture
        assert db.execute(select(func.count()).select_from(CriptoVela)).scalar_one() == 24

    def test_tick_con_funding_extremo_abre_paper_y_alerta(self, db):
        r = asyncio.run(ciclo_escaner(db, TENANT, _cliente(funding_rate="-0.5"), T0))
        # funding -0,5 % < -0,1 % -> funding_extremo en las 8 monedas (tasa negativa -> long)
        assert r["senales_del_tick"] == 8
        assert r["paper_abiertos"] == 8
        assert r["alertas_creadas"] == 8
        tr = db.execute(select(CriptoPaperTrade)).scalars().first()
        assert tr.direccion == "long" and tr.status == "open"
        # entrada = ultimo cierre persistido (fixture real), nunca inventado
        ultima = db.execute(
            select(CriptoVela).where(CriptoVela.simbolo == tr.simbolo).order_by(CriptoVela.ts_utc.desc()).limit(1)
        ).scalars().one()
        assert tr.entrada_precio == ultima.cierre

    def test_tick_repetido_no_duplica_nada(self, db):
        asyncio.run(ciclo_escaner(db, TENANT, _cliente(funding_rate="-0.5"), T0))
        r2 = asyncio.run(ciclo_escaner(db, TENANT, _cliente(funding_rate="-0.5"), T0))
        assert r2["senales_del_tick"] == 8  # se releen pero...
        assert r2["paper_abiertos"] == 0  # ...paper no duplica (unique por signal_id)
        assert r2["alertas_creadas"] == 0  # ...ni alertas (fingerprint)
        assert db.execute(select(func.count()).select_from(CriptoSignal)).scalar_one() == 8
        assert db.execute(select(func.count()).select_from(CriptoPaperTrade)).scalar_one() == 8
        assert db.execute(select(func.count()).select_from(ResearchAlert)).scalar_one() == 8

    def test_entrada_paper_es_cierre_del_propio_tenant(self, db):
        """M2: el filtro tenant de _ultimo_cierre pineado.

        Tenant 7 con velas MAS NUEVAS y cierre distinto; el ciclo del tenant 2
        debe entrar al cierre del tenant 2, nunca al del 7 (precio inventado)."""
        for i, simbolo in enumerate(["BTC", "ETH", "SOL", "DOGE", "XRP", "ADA", "LINK", "AVAX"]):
            db.add(CriptoVela(
                tenant_id=7, simbolo=simbolo, fuente="kraken", intervalo_min=60,
                ts_utc=(T0 + timedelta(hours=1)).replace(tzinfo=None),
                apertura=Decimal("1"), maximo=Decimal("1"), minimo=Decimal("1"),
                cierre=Decimal("999999"), volumen=Decimal("1"),
            ))
        db.commit()
        r = asyncio.run(ciclo_escaner(db, TENANT, _cliente(funding_rate="-0.5"), T0))
        assert r["paper_abiertos"] == 8
        tr = db.execute(select(CriptoPaperTrade).where(CriptoPaperTrade.simbolo == "BTC")).scalars().one()
        assert tr.entrada_precio != Decimal("999999")
        propio = db.execute(
            select(CriptoVela).where(CriptoVela.tenant_id == TENANT, CriptoVela.simbolo == "BTC")
            .order_by(CriptoVela.ts_utc.desc()).limit(1)
        ).scalars().one()
        assert tr.entrada_precio == propio.cierre

    def test_cierre_por_horizonte_en_tick_posterior(self, db):
        asyncio.run(ciclo_escaner(db, TENANT, _cliente(funding_rate="-0.5"), T0))
        # Tick 25 h despues con el mismo cliente: abiertos cumplen horizonte
        r = asyncio.run(ciclo_escaner(db, TENANT, _cliente(funding_rate="-0.5"), T0 + timedelta(hours=25)))
        assert r["paper_cerrados"] == 8
        tr = db.execute(select(CriptoPaperTrade)).scalars().first()
        assert tr.status == "closed" and tr.pnl_pct_neto is not None
