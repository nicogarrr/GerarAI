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
from app.services.cripto_informes_service import informe_paper
from app.services.cripto_paper_service import abrir_desde_senal, cerrar_por_horizonte

TS = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
TENANT = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[CriptoSignal.__table__, CriptoPaperTrade.__table__])
    with Session(engine) as session:
        yield session


def _senal(db, tipo, i):
    s = CriptoSignal(
        tenant_id=TENANT, simbolo="BTC", tipo=tipo, valor=Decimal("29"),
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


class TestConCerrados:
    def test_agregados_exactos(self, db):
        # Largo: 100000 -> 101000 = +0,196 % neto (fees 400+404)
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        # Corto: 100000 -> 101000 = -1,804 % neto
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobrecompra", 1), Decimal("100000"), TS)
        n = cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        assert n == 2
        r = informe_paper(db, TENANT)
        assert r.cerrados == 2 and r.abiertos == 0
        # total 0,196 - 1,804 = -1,608; medio -0,804; win rate 50 %
        assert r.pnl_total_pct == Decimal("-1.608000")
        assert r.pnl_medio_pct == Decimal("-0.804000")
        assert r.win_rate_pct == Decimal("50.000000")
        tipos = {t.tipo: t for t in r.por_tipo}
        assert tipos["rsi_sobreventa"].pnl_medio_pct == Decimal("0.196000")
        assert tipos["rsi_sobreventa"].win_rate_pct == Decimal("100.000000")
        assert tipos["rsi_sobrecompra"].pnl_medio_pct == Decimal("-1.804000")
        assert tipos["rsi_sobrecompra"].aciertos == 0

    def test_abiertos_no_inflan_el_denominador(self, db):
        """M2: 1 abierto + 2 cerrados (1 acierto) -> win 50 %, no 33,333 %."""
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobrecompra", 1), Decimal("100000"), TS)
        # Tercera senal queda ABIERTA (fuera del cierre por horizonte)
        abrir_desde_senal(db, TENANT, _senal(db, "rsi_sobreventa", 2), Decimal("100000"), TS + timedelta(hours=25))
        n = cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        assert n == 2
        r = informe_paper(db, TENANT)
        assert r.abiertos == 1 and r.cerrados == 2
        assert r.win_rate_pct == Decimal("50.000000")
        assert r.pnl_medio_pct == Decimal("-0.804000")

    def test_aislamiento_tenant(self, db):
        abrir_desde_senal(db, 999, _senal(db, "rsi_sobreventa", 0), Decimal("100000"), TS)
        cerrar_por_horizonte(db, 999, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        r = informe_paper(db, TENANT)
        assert r.cerrados == 0 and r.pnl_total_pct is None
