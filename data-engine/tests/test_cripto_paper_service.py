"""PR 7 paper trading cripto: direccion declarada, idempotencia, horizonte y PnL neto."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.cripto_paper import CriptoPaperTrade
from app.models.cripto_signal import CriptoSignal
from app.services.cripto_paper_service import abrir_desde_senal, cerrar_por_horizonte, direccion_de

TS = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
TENANT = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[CriptoSignal.__table__, CriptoPaperTrade.__table__])
    with Session(engine) as session:
        yield session


def _senal(db, tenant_id, simbolo, tipo, valor, ts_dato=TS):
    s = CriptoSignal(
        tenant_id=tenant_id, simbolo=simbolo, tipo=tipo, valor=Decimal(valor),
        umbral=Decimal("30"), detalle=None, fuente="kraken", ts_dato_utc=ts_dato.replace(tzinfo=None),
        leido_utc=TS.replace(tzinfo=None),
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


class TestDireccionDeclarada:
    def test_mapa_y_contrarian(self, db):
        assert direccion_de(_senal(db, TENANT, "BTC", "rsi_sobreventa", "29")) == "long"
        assert direccion_de(_senal(db, TENANT, "BTC", "rsi_sobrecompra", "71")) == "short"
        assert direccion_de(_senal(db, TENANT, "BTC", "funding_extremo", "-0.5")) == "long"
        assert direccion_de(_senal(db, TENANT, "BTC", "funding_extremo", "0.5")) == "short"
        assert direccion_de(_senal(db, TENANT, "BTC", "volumen_anomalo", "3")) is None
        assert direccion_de(_senal(db, TENANT, "BTC", "oi_salto", "12")) is None

    def test_senal_sin_direccion_no_abre(self, db):
        s = _senal(db, TENANT, "ETH", "volumen_anomalo", "3")
        assert abrir_desde_senal(db, TENANT, s, Decimal("3000"), TS) is None
        assert db.execute(select(func.count()).select_from(CriptoPaperTrade)).scalar_one() == 0


class TestApertura:
    def test_abre_con_datos_declarados(self, db):
        s = _senal(db, TENANT, "BTC", "rsi_sobreventa", "29")
        tr = abrir_desde_senal(db, TENANT, s, Decimal("100000"), TS)
        assert tr is not None and tr.direccion == "long" and tr.status == "open"
        # fee declarada 0,40 % de 100000 * 1 = 400
        assert tr.fee_entrada == Decimal("400.00000000")
        assert tr.version_coste == "kraken-taker-40bps-declarada-2026-12-10"
        assert tr.salida_precio is None and tr.pnl_pct_neto is None

    def test_idempotente_por_senal(self, db):
        s = _senal(db, TENANT, "BTC", "rsi_sobreventa", "29")
        assert abrir_desde_senal(db, TENANT, s, Decimal("100000"), TS) is not None
        assert abrir_desde_senal(db, TENANT, s, Decimal("101000"), TS) is None
        assert db.execute(select(func.count()).select_from(CriptoPaperTrade)).scalar_one() == 1


class TestCierre:
    def test_borde_horizonte_23_59_no_cierra(self, db):
        s = _senal(db, TENANT, "BTC", "rsi_sobreventa", "29")
        abrir_desde_senal(db, TENANT, s, Decimal("100000"), TS)
        n = cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=23, minutes=59))
        assert n == 0

    def test_cierra_a_24h_pnl_neto_largo(self, db):
        s = _senal(db, TENANT, "BTC", "rsi_sobreventa", "29")
        abrir_desde_senal(db, TENANT, s, Decimal("100000"), TS)
        n = cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        assert n == 1
        tr = db.execute(select(CriptoPaperTrade)).scalars().one()
        assert tr.status == "closed" and tr.salida_motivo == "horizonte_24h"
        # bruto +1000; fees 400 + 404; neto 196 -> 0,196 %
        assert tr.fee_salida == Decimal("404.00000000")
        assert tr.pnl_pct_neto == Decimal("0.196000")

    def test_pnl_neto_corto_perdedor(self, db):
        s = _senal(db, TENANT, "BTC", "rsi_sobrecompra", "71")
        abrir_desde_senal(db, TENANT, s, Decimal("100000"), TS)
        cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24))
        tr = db.execute(select(CriptoPaperTrade)).scalars().one()
        # corto: bruto -1000; fees 400 + 404; neto -1804 -> -1,804 %
        assert tr.pnl_pct_neto == Decimal("-1.804000")

    def test_sin_precio_no_cierra(self, db):
        s = _senal(db, TENANT, "BTC", "rsi_sobreventa", "29")
        abrir_desde_senal(db, TENANT, s, Decimal("100000"), TS)
        assert cerrar_por_horizonte(db, TENANT, {}, TS + timedelta(hours=25)) == 0
        assert db.execute(select(CriptoPaperTrade)).scalars().one().status == "open"

    def test_aislamiento_tenant(self, db):
        s = _senal(db, 999, "BTC", "rsi_sobreventa", "29")
        abrir_desde_senal(db, 999, s, Decimal("100000"), TS)
        assert cerrar_por_horizonte(db, TENANT, {"BTC": Decimal("101000")}, TS + timedelta(hours=24)) == 0
