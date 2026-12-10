"""PR 8 alertas in-app cripto: copy es-ES con datos reales, dedup por fingerprint."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.cripto_signal import CriptoSignal
from app.models.entities import AlertDelivery, ResearchAlert
from app.services.cripto_alertas_service import emitir_alertas, fingerprint_de

TS = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
TENANT = 2


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[CriptoSignal.__table__, ResearchAlert.__table__, AlertDelivery.__table__])
    with Session(engine) as session:
        yield session


def _senal(db, tipo, valor, umbral, ts_dato=TS):
    s = CriptoSignal(
        tenant_id=TENANT, simbolo="BTC", tipo=tipo, valor=Decimal(valor),
        umbral=Decimal(umbral), fuente="kraken", ts_dato_utc=ts_dato.replace(tzinfo=None),
        leido_utc=TS.replace(tzinfo=None),
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


class TestCopy:
    def test_sobreventa_literal(self, db):
        s = _senal(db, "rsi_sobreventa", "29.9950", "30")
        creados, _ = emitir_alertas(db, TENANT, [s], TS)
        assert len(creados) == 1
        a = db.execute(select(ResearchAlert)).scalars().one()
        assert a.alert_type == "cripto_senal" and a.severity == "medium"
        assert a.title == "BTC: RSI en sobreventa"
        assert a.message == (
            "RSI(14) 29,995 por debajo del umbral 30. Fuente: kraken; "
            "dato de las 14:00 UTC del 10-12-2026, leido a las 14:00 UTC. "
            "Dato OFICIAL de la fuente, no una estimacion."
        )
        assert a.channels == ["in_app"]
        assert a.metadata_["signal_id"] == s.id and a.metadata_["valor"] == str(s.valor)

    def test_cuerpo_por_tipo(self, db):
        casos = [
            ("rsi_sobrecompra", "71", "70", "RSI(14) 71 por encima del umbral 70."),
            ("volumen_anomalo", "2.5", "2", "Volumen relativo 2,5x sobre el umbral 2x de la media semanal."),
            ("funding_extremo", "-0.12", "0.1", "Tasa de funding -0,12 % con |umbral| 0,1 %."),
            ("oi_salto", "11.5", "10", "Cambio de interes abierto 24 h: 11,5 % con |umbral| 10 %."),
        ]
        for i, (tipo, valor, umbral, esperado) in enumerate(casos):
            s = _senal(db, tipo, valor, umbral, ts_dato=TS.replace(hour=15) + __import__("datetime").timedelta(minutes=i))
            creados, _ = emitir_alertas(db, TENANT, [s], TS)
            a = db.execute(select(ResearchAlert).where(ResearchAlert.id == creados[0])).scalars().one()
            assert a.message.startswith(esperado), (tipo, a.message)


class TestDedup:
    def test_fingerprint_unico_por_ocurrencia(self, db):
        s = _senal(db, "rsi_sobreventa", "29", "30")
        assert fingerprint_de(s) == "cripto-senal:BTC:rsi_sobreventa:2026-12-10T14:00:00"

    def test_reemitir_no_duplica(self, db):
        s = _senal(db, "rsi_sobreventa", "29", "30")
        c1, e1 = emitir_alertas(db, TENANT, [s], TS)
        c2, e2 = emitir_alertas(db, TENANT, [s], TS)
        assert (len(c1), e1, len(c2), e2) == (1, 0, 0, 1)
        assert db.execute(select(func.count()).select_from(ResearchAlert)).scalar_one() == 1

    def test_dos_ocurrencias_distintas_dan_dos_alertas(self, db):
        s1 = _senal(db, "rsi_sobreventa", "29", "30")
        s2 = _senal(db, "rsi_sobreventa", "28", "30", ts_dato=TS.replace(hour=16))
        creados, _ = emitir_alertas(db, TENANT, [s1, s2], TS)
        assert len(creados) == 2
