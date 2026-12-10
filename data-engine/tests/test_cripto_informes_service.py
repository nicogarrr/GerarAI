"""PR 9 informes cripto: agregados calculados a mano, SIN_DATOS honesto."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.cripto_paper import CriptoPaperTrade
from app.models.cripto_signal import CriptoSignal
from app.services.cripto_informes_service import MUESTRA_MINIMA_CERRADOS, informe_paper
from app.services.cripto_paper_service import abrir_desde_senal, cerrar_por_horizonte

TS = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
TENANT = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[CriptoSignal.__table__, CriptoPaperTrade.__table__])
    with Session(engine) as session:
        yield session


def _senal(db, tipo, i, simbolo="BTC"):
    s = CriptoSignal(
        tenant_id=TENANT, simbolo=simbolo, tipo=tipo, valor=Decimal("29"),
        umbral=Decimal("30"), fuente="kraken",
        ts_dato_utc=(TS + timedelta(hours=i)).replace(tzinfo=None), leido_utc=TS.replace(tzinfo=None),
    )
    db.add(s); db.commit(); db.refresh(s)
    return s


class TestSinDatos:
    def test_vacio_todo_none(self, db):
        r = informe_paper(db, TENANT)
        assert (r.abiertos, r.cerrados) == (0, 0)
        assert r.pnl_total_pct is None and r.pnl_medio_pct is None and r.win_rate_pct is None
        assert r.por_tipo == []

    def test_solo_abiertos_no_cuentan(self, db):
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        r = informe_paper(db, TENANT)
        assert r.abiertos == 1 and r.cerrados == 0 and r.pnl_total_pct is None


class TestMuestraInsuficiente:
    def test_umbral_declarado_pineado(self):
        assert MUESTRA_MINIMA_CERRADOS == 30

    def test_pocos_cerrados_ocultan_rendimientos_con_aviso(self, db):
        """D5: con < 30 cerrados el win rate/PnL serian ruido (1 acierto = "100 %").

        Los conteos son hechos y se quedan; los rendimientos salen None con aviso."""
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobrecompra", 1), Decimal("100000"), TS)
        n = cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        assert n == 2
        r = informe_paper(db, TENANT)
        assert r.cerrados == 2 and r.abiertos == 0
        assert r.pnl_total_pct is None and r.pnl_medio_pct is None and r.win_rate_pct is None
        assert r.aviso == (
            "Muestra insuficiente: 2 trades cerrados; los rendimientos se muestran a partir de 30."
        )
        tipos = {t.tipo: t for t in r.por_tipo}
        # conteos por tipo se conservan; rendimientos por tipo, ocultos
        assert tipos["rsi_sobreventa"].cerrados == 1 and tipos["rsi_sobreventa"].aciertos == 1
        assert tipos["rsi_sobreventa"].pnl_medio_pct is None
        assert tipos["rsi_sobreventa"].win_rate_pct is None
        assert tipos["rsi_sobrecompra"].cerrados == 1 and tipos["rsi_sobrecompra"].aciertos == 0

    def test_abiertos_no_cambian_la_regla(self, db):
        """1 abierto + 2 cerrados: los abiertos no cuentan para la muestra."""
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobrecompra", 1), Decimal("100000"), TS)
        # Tercera senal queda ABIERTA (fuera del cierre por horizonte)
        # Tercera senal (ETH: L2 no permite dos largos BTC abiertos a la vez)
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 2, "ETH"), Decimal("100000"), TS + timedelta(hours=25))
        n = cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        assert n == 2
        r = informe_paper(db, TENANT)
        assert r.abiertos == 1 and r.cerrados == 2
        assert r.win_rate_pct is None and r.aviso is not None


class TestMuestraSuficiente:
    def test_con_30_cerrados_los_agregados_exactos_vuelven(self, db):
        """En el umbral (30 cerrados) los rendimientos se muestran, sin aviso.

        15 largos +0,196 % neto y 15 cortos -1,804 % neto: total -24,120;
        medio -0,804; win rate 50 % (calculado a mano)."""
        # L2: dos trades del mismo simbolo y direccion no coexisten abiertos;
        # se abren y cierran en serie (largo + corto a la vez SI caben).
        n = 0
        for i in range(15):
            t = TS + timedelta(days=i)
            abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", i), Decimal("100000"), t)
            abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobrecompra", 15 + i), Decimal("100000"), t)
            n += cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, t + timedelta(hours=24))
        assert n == 30
        r = informe_paper(db, TENANT)
        assert r.cerrados == 30 and r.aviso is None
        assert r.pnl_total_pct == Decimal("-24.120000")
        assert r.pnl_medio_pct == Decimal("-0.804000")
        assert r.win_rate_pct == Decimal("50.000000")
        tipos = {t.tipo: t for t in r.por_tipo}
        assert tipos["rsi_sobreventa"].pnl_medio_pct == Decimal("0.196000")
        assert tipos["rsi_sobreventa"].win_rate_pct == Decimal("100.000000")
        assert tipos["rsi_sobrecompra"].pnl_medio_pct == Decimal("-1.804000")


class TestConCerrados:
    def test_aislamiento_tenant(self, db):
        abrir_desde_senal(db, 999, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        cerrar_por_horizonte(db, 999, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        r = informe_paper(db, TENANT)
        assert r.cerrados == 0 and r.pnl_total_pct is None
