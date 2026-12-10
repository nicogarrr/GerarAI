"""PR 10 panel cripto: desfasado sin cifra, vigente con cifra, N/D honesto, candado tenant."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.cripto import cripto_informe, cripto_senales
from app.core.database import Base
from app.models.cripto_paper import CriptoPaperTrade
from app.models.cripto_signal import CriptoSignal
from app.services.cripto_panel_service import LIMITE_SENALES, senales_panel

NOW = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
TENANT = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[CriptoSignal.__table__, CriptoPaperTrade.__table__])
    with Session(engine) as session:
        yield session


def _senal(db, tenant_id, horas_atras, valor="29"):
    ts = NOW - timedelta(hours=horas_atras)
    s = CriptoSignal(
        tenant_id=tenant_id, simbolo="BTC", tipo="rsi_sobreventa", valor=Decimal(valor),
        umbral=Decimal("30"), fuente="kraken", ts_dato_utc=ts.replace(tzinfo=None),
        leido_utc=ts.replace(tzinfo=None),
    )
    db.add(s); db.commit(); db.refresh(s)
    return s


class TestDesfase:
    def test_vigente_con_cifra_y_borde_2h(self, db):
        _senal(db, TENANT, 2)  # exactamente 2 intervalos: aun vigente
        out = senales_panel(db, TENANT, NOW)
        assert out["senales"][0]["estado"] == "vigente"
        assert out["senales"][0]["valor"] == "29"

    def test_desfasado_sin_cifra(self, db):
        _senal(db, TENANT, 3)  # 3 h > 2 intervalos
        out = senales_panel(db, TENANT, NOW)
        s = out["senales"][0]
        assert s["estado"] == "desfasado"
        assert s["valor"] is None and s["umbral"] is None
        assert s["fuente"] == "kraken" and s["ts_dato_utc"]  # la hora del dato se dice siempre

    def test_limite_declarado(self, db):
        assert LIMITE_SENALES == 50
        for i in range(3):
            _senal(db, TENANT, i / 60)  # ts distinto: crypto_signals es unica por (tenant, simbolo, tipo, ts)
        out = senales_panel(db, TENANT, NOW, limite=2)
        assert out["devueltas"] == 2 and out["limite"] == 2

    def test_aislamiento_tenant(self, db):
        _senal(db, 999, 0)
        assert senales_panel(db, TENANT, NOW)["devueltas"] == 0


class TestRutas:
    def _con_tenant(self, db, tid):
        db.info["tenant_id"] = tid
        return db

    def test_senales_restringido_sin_cifras(self, db):
        _senal(db, 3, 0)
        out = cripto_senales(self._con_tenant(db, 3))
        assert "senales" not in out  # restricted() no devuelve cifras

    def test_senales_tenant_personal_ok(self, db):
        _senal(db, TENANT, 0)
        out = cripto_senales(self._con_tenant(db, TENANT))
        assert out["devueltas"] == 1 and out["senales"][0]["valor"] == "29"

    def test_informe_sin_datos_es_nd(self, db):
        out = cripto_informe(self._con_tenant(db, TENANT))
        assert out["pnl_total_pct"] is None and out["cerrados"] == 0

    def test_informe_restringido(self, db):
        out = cripto_informe(self._con_tenant(db, 3))
        assert "cerrados" not in out
