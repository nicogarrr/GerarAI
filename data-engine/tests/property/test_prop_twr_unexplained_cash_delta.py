"""Propiedad (#6779): delta de caja sin operacion en la ventana bloquea la TWR.

El bug: un deposito real nunca capturado como Transaction (+624,08 EUR,
origen ibkr_flex) se publico como +14,61 % de P&L. Regla: si entre dos fotos
la caja de CUALQUIER fuente cambia mas de medio centimo sin NINGUNA operacion
en la ventana, el retorno no se publica (daily_return/cumulative_twr None y
metadata.unexplained_cash_delta=True). Sin cap de magnitud.

Propiedad: para cualquier par (caja anterior, caja actual) con 2 decimales y
sin operaciones en la ventana:

- |delta| > 0.005  ->  retorno bloqueado y bandera puesta.
- |delta| <= 0.005 ->  no hay bandera y el retorno se calcula.

Mutante que la rompe: quitar `and not unexplained_cash_delta` de la guarda de
portfolio_snapshot_service.capture: los deltas grandes vuelven a publicarse
como P&L y cae el primer assert.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from hypothesis import example, given
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance
from app.services.portfolio_snapshot_service import PortfolioSnapshotService

DAY1 = date(2026, 12, 3)  # jueves
DAY2 = date(2026, 12, 4)  # viernes: a un dia habil, sin obsolescencia de caja

balance = st.decimals(min_value=Decimal("-50000"), max_value=Decimal("50000"), places=2)


# Bordes del umbral 0,005 forzados: con saldos de 2 decimales el delta mas
# pequeno posible es 0,01 y el muestreo uniforme casi nunca lo genera, asi
# que un mutante con el umbral corrido (0.005 -> 0.05) sobrevivia por suerte
# de muestreo (auditor 6). Estos ejemplos lo matan siempre.
@example(previous=Decimal("0"), current=Decimal("0.01"))
@example(previous=Decimal("0"), current=Decimal("0.00"))
@example(previous=Decimal("1000"), current=Decimal("1000.01"))
@example(previous=Decimal("1000"), current=Decimal("999.99"))
@given(previous=balance, current=balance)
def test_unexplained_cash_delta_blocks_twr_iff_above_half_cent(previous, current):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.info["tenant_id"] = "tenant-test"
        cash = CashBalance(currency="EUR", balance=previous, as_of=DAY1, source="ibkr_flex")
        db.add(cash)
        db.commit()
        PortfolioSnapshotService().capture(db, as_of=DAY1)

        cash.balance = current
        cash.as_of = DAY2
        db.commit()
        snapshot = PortfolioSnapshotService().capture(db, as_of=DAY2)

        delta = abs(current - previous)
        if delta > Decimal("0.005"):
            assert snapshot.daily_return is None, (
                f"delta {delta} sin operaciones publicado como P&L: {snapshot.daily_return}"
            )
            assert snapshot.cumulative_twr is None
            assert snapshot.metadata_["unexplained_cash_delta"] is True
            assert "EUR" in snapshot.metadata_["unexplained_cash_delta_currencies"]
        else:
            assert snapshot.metadata_["unexplained_cash_delta"] is False
            if previous > 0:
                # Con patrimonio anterior positivo y el resto de guardas en
                # verde (cobertura 1, sin flujos ambiguos), el retorno sale.
                assert snapshot.daily_return is not None
