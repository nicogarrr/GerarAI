"""Calidad de datos del Laboratorio: huecos, saltos, checksum y universo.

Lo que se prueba: la logica de analisis sobre series sinteticas y las
agregaciones sobre una BD SQLite en memoria. No se prueba Postgres ni los datos
reales de produccion (no medido).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import strategy_lab as routes
from app.core.database import Base
from app.models import Company, MarketPrice, Tenant
from app.models.benchmark_price import BenchmarkPrice
from app.services import strategy_lab_data_quality as dq

D = date(2024, 1, 2)  # martes


def bars(*prices, start=D, step=1):
    return [(start + timedelta(days=i * step), p) for i, p in enumerate(prices)]


class TestAnalyzeSeries:
    def test_serie_limpia_es_ok(self):
        r = dq.analyze_series(bars(10, 11, 12))
        assert r["estado"] == "OK" and r["avisos"] == []
        assert (r["filas"], r["filas_validas"], r["filas_sin_adj_close"]) == (3, 3, 0)
        assert (r["primera_fecha"], r["ultima_fecha"]) == ("2024-01-02", "2024-01-04")
        assert r["huecos"] == 0 and r["saltos_extremos"] == 0

    def test_vacia_avisa_sin_cierre(self):
        r = dq.analyze_series([])
        assert r["estado"] == "AVISO" and r["checksum"] is None
        assert r["primera_fecha"] is None and r["avisos"] == ["Sin ningún cierre ajustado utilizable."]

    def test_hueco_de_5_dias_no_cuenta_y_de_6_si(self):
        ok = dq.analyze_series(bars(10, 10, step=5))
        assert ok["huecos"] == 0
        gap = dq.analyze_series(bars(10, 10, step=6))
        assert gap["huecos"] == 1
        assert gap["huecos_mayores"] == [{"desde": "2024-01-02", "hasta": "2024-01-08", "dias": 6}]
        assert gap["avisos"] == ["1 huecos de más de 5 días sin datos."]

    def test_huecos_mayores_ordena_por_dias_y_limita_a_5(self):
        data = []
        day = D
        for gap in (7, 9, 8, 10, 6, 11, 12):
            data.append((day, Decimal(10)))
            day += timedelta(days=gap)
        data.append((day, Decimal(10)))
        r = dq.analyze_series(data)
        assert r["huecos"] == 7
        assert [g["dias"] for g in r["huecos_mayores"]] == [12, 11, 10, 9, 8]

    def test_salto_exacto_50_no_cuenta_y_mas_si(self):
        assert dq.analyze_series(bars(10, 15))["saltos_extremos"] == 0
        assert dq.analyze_series(bars(10, 15.01))["saltos_extremos"] == 1
        down = dq.analyze_series(bars(10, 4.9))
        assert down["saltos_extremos"] == 1
        assert down["saltos_ejemplos"] == [{"fecha": "2024-01-03", "cambio": -0.51}]
        assert down["avisos"] == [
            "1 cambios diarios de más del 50% (pueden ser splits sin ajustar o datos erróneos); no se corrigen."
        ]

    def test_ejemplos_de_saltos_limitados_a_5(self):
        r = dq.analyze_series(bars(1, 3, 1, 3, 1, 3, 1, 3))
        assert r["saltos_extremos"] == 7 and len(r["saltos_ejemplos"]) == 5

    @pytest.mark.parametrize("bad", [None, 0, -1, Decimal("NaN"), Decimal("Infinity"), "x", True])
    def test_adj_close_no_utilizable_se_ignora_y_se_cuenta(self, bad):
        data = [(D, Decimal(10)), (D + timedelta(days=1), bad), (D + timedelta(days=2), Decimal(11))]
        r = dq.analyze_series(data)
        assert (r["filas"], r["filas_validas"], r["filas_sin_adj_close"]) == (3, 2, 1)
        assert r["avisos"] == ["1 filas sin adj_close utilizable (vacío o 0); se ignoran."]
        assert r["estado"] == "AVISO"

    def test_fechas_repetidas_con_valor_vacio_no_revientan(self):
        r = dq.analyze_series([(D, None), (D, Decimal(10)), (D + timedelta(days=1), Decimal(11))])
        assert r["filas"] == 3 and r["filas_validas"] == 2 and r["checksum_version"] == "adjclose-sha256-v1"

    def test_cambio_se_redondea_a_6_decimales(self):
        assert dq.analyze_series(bars(3, 1))["saltos_ejemplos"] == [{"fecha": "2024-01-03", "cambio": -0.666667}]

    def test_desordenada_equivale_a_ordenada(self):
        ordered = bars(10, 11, 12, 13)
        assert dq.analyze_series(list(reversed(ordered))) == dq.analyze_series(ordered)

    def test_checksum_incluye_valores_no_solo_fechas(self):
        a = dq.analyze_series(bars(10, 11, 12))["checksum"]
        b = dq.analyze_series(bars(10, 11, 12.000001))["checksum"]
        same = dq.analyze_series(bars(10, 11, 12))["checksum"]
        assert a == same and a != b and len(a) == 64


class TestChecksum:
    def test_valor_fijo_y_orden_independiente(self):
        pts = [(date(2024, 1, 3), Decimal("1")), (date(2024, 1, 2), Decimal("2.5"))]
        import hashlib
        expected = hashlib.sha256(b"2024-01-02:2.500000\n2024-01-03:1.000000\n").hexdigest()
        assert dq.series_checksum(pts) == expected
        assert dq.series_checksum(reversed(pts)) == expected
        assert dq.CHECKSUM_VERSION == "adjclose-sha256-v1"

    def test_misma_fecha_conserva_el_orden_de_entrada(self):
        d = date(2024, 1, 2)
        one = dq.series_checksum([(d, Decimal("2")), (d, Decimal("1"))])
        other = dq.series_checksum([(d, Decimal("1")), (d, Decimal("2"))])
        assert one != other

    def test_vacio_es_hash_de_cadena_vacia(self):
        import hashlib
        assert dq.series_checksum([]) == hashlib.sha256(b"").hexdigest()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    s = sessionmaker(engine)()
    s.add(Tenant(id=1, external_id="a"))
    s.commit()
    s.info["tenant_id"] = 1
    return s


def company(db, cid, ticker, delisted=False):
    db.add(Company(id=cid, ticker=ticker, name=ticker, exchange="NYSE", currency="USD", sector="x",
                   industry="x", company_type="large_cap", valuation_model="dcf",
                   delisted_at=datetime(2026, 9, 1, tzinfo=UTC) if delisted else None))
    db.commit()


def prices(db, cid, n, *, close=10.0, adj=10.0, source="yfinance", start=D):
    db.add_all([MarketPrice(company_id=cid, date=start + timedelta(days=i), open=close, high=close, low=close,
                            close=close, adj_close=adj, source=source) for i in range(n)])
    db.commit()


class TestUniverse:
    def test_vacio(self, db):
        r = dq.universe_report(db)
        assert r["empresas"] == 0 and r["con_adj_close"] == 0 and r["sin_ningun_cierre"] == 0
        assert r["primera_fecha"] is None and r["ultima_fecha"] is None
        assert r["sesgo_supervivencia"] == "NO_MEDIDO"
        assert r["benchmark"]["filas_validas"] == 0 and r["benchmark"]["primera_fecha"] is None

    def test_cuenta_sin_cierre_con_adj_y_tramos(self, db):
        company(db, 1, "AAA")
        company(db, 2, "BBB")
        company(db, 3, "CCC")            # sin filas
        company(db, 4, "DDD", delisted=True)
        prices(db, 1, 300)
        prices(db, 2, 5, close=0.0, adj=None)   # filas pero ningun cierre
        prices(db, 4, 260, start=date(2020, 1, 1))
        r = dq.universe_report(db)
        assert r["empresas"] == 4
        assert r["sin_ningun_cierre"] == 2       # BBB y CCC
        assert r["con_adj_close"] == 2
        assert r["historia_sesiones"] == {">=252": 2, ">=1260": 0, ">=2520": 0}
        assert r["primera_fecha"] == "2020-01-01"
        assert r["ultima_fecha"] == (D + timedelta(days=299)).isoformat()
        assert (r["deslistadas_registradas"], r["deslistadas_con_datos"]) == (1, 1)
        assert r["sesgo_supervivencia"] == "PARCIAL"
        assert r["avisos"] == [dq.SURVIVORSHIP_WARNING, dq.POST_FILTER_WARNING]

    def test_fronteras_de_precio_y_de_tramo(self, db):
        company(db, 1, "AAA")
        company(db, 2, "BBB")
        prices(db, 1, 252, close=0.5, adj=0.5)       # exactamente 252 sesiones, precio < 1
        prices(db, 2, 300, close=0.5, adj=0.0)       # adj 0 no es dato; close 0,5 si
        r = dq.universe_report(db)
        assert r["con_adj_close"] == 1 and r["sin_ningun_cierre"] == 0
        assert r["historia_sesiones"][">=252"] == 1
        assert r["fuente"] == "market_prices (yfinance y otras fuentes registradas por fila)"

    def test_tramos_cuentan_sesiones_con_adj_no_con_close(self, db):
        company(db, 1, "AAA")
        db.add_all([MarketPrice(company_id=1, date=D + timedelta(days=i), open=1, high=1, low=1, close=5,
                                adj_close=5 if i < 10 else None, source="t") for i in range(300)])
        db.commit()
        assert dq.universe_report(db)["historia_sesiones"][">=252"] == 0

    def test_una_sola_fila_valida_ya_cuenta(self, db):
        company(db, 1, "AAA", delisted=True)
        company(db, 2, "BBB", delisted=True)
        prices(db, 1, 1)
        prices(db, 2, 4, close=5.0, adj=None)    # con cierre pero sin adj_close
        r = dq.universe_report(db)
        assert r["con_adj_close"] == 1
        assert (r["deslistadas_registradas"], r["deslistadas_con_datos"]) == (2, 1)

    def test_deslistada_sin_filas_no_cuenta_con_datos(self, db):
        company(db, 1, "DDD", delisted=True)
        r = dq.universe_report(db)
        assert (r["deslistadas_registradas"], r["deslistadas_con_datos"]) == (1, 0)
        assert r["sin_ningun_cierre"] == 1

    def test_cierre_sin_adj_cuenta_como_con_cierre_pero_sin_adj(self, db):
        company(db, 1, "AAA")
        prices(db, 1, 3, close=10.0, adj=None)
        r = dq.universe_report(db)
        assert r["sin_ningun_cierre"] == 0 and r["con_adj_close"] == 0

    def test_benchmark_spy(self, db):
        db.add_all([BenchmarkPrice(symbol="SPY", date=D + timedelta(days=i), close=1, adj_close=1) for i in range(3)])
        db.add(BenchmarkPrice(symbol="SPY", date=D - timedelta(days=9), close=1, adj_close=None))
        db.add(BenchmarkPrice(symbol="SPY", date=D - timedelta(days=8), close=1, adj_close=0))
        db.add(BenchmarkPrice(symbol="QQQ", date=D, close=1, adj_close=1))
        db.commit()
        b = dq.universe_report(db)["benchmark"]
        assert b == {"simbolo": "SPY", "fuente": "benchmark_prices", "filas_validas": 3,
                     "primera_fecha": "2024-01-02", "ultima_fecha": "2024-01-04"}


class TestTicker:
    def test_desconocido_es_none(self, db):
        assert dq.ticker_report(db, "NOPE") is None
        assert dq.ticker_report(db, "SPY") is None

    def test_empresa_con_fuentes(self, db):
        company(db, 1, "AAA")
        prices(db, 1, 3, source="yfinance")
        prices(db, 1, 1, source="alt", start=D + timedelta(days=10))
        r = dq.ticker_report(db, " aaa ")
        assert r["ticker"] == "AAA" and r["fuente"] == "market_prices"
        assert r["fuentes_por_fila"] == ["alt", "yfinance"] and r["huecos"] == 1

    def test_spy_usa_benchmark(self, db):
        db.add_all([BenchmarkPrice(symbol="SPY", date=D + timedelta(days=i), close=5, adj_close=5 + i, source="yf")
                    for i in range(3)])
        db.commit()
        r = dq.ticker_report(db, "spy")
        assert r["ticker"] == "SPY" and r["fuente"] == "benchmark_prices"
        assert r["filas_validas"] == 3 and r["fuentes_por_fila"] == ["yf"]


class TestRoutes:
    def test_resumen_y_detalle(self, db):
        company(db, 1, "AAA")
        prices(db, 1, 3)
        assert asyncio.run(routes.data_quality(db=db))["empresas"] == 1
        assert asyncio.run(routes.data_quality_ticker(ticker="AAA", db=db))["filas"] == 3

    def test_ticker_desconocido_es_404(self, db):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(routes.data_quality_ticker(ticker="NOPE", db=db))
        assert exc.value.status_code == 404
