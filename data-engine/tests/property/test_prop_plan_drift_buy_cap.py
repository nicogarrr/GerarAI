"""Propiedad (#6776): las compras sugeridas del plan nunca superan la caja.

El bug: AAPL a 0 % con objetivo 100 % sugeria comprar por el valor TOTAL de
la cartera (24.695 EUR) con 10.306 EUR de caja. El fix acota cada compra a
la caja que queda tras las anteriores (la clase «Caja»/«Cash» no la consume).
Esta propiedad barre combinaciones arbitrarias de posiciones, caja (incluida
negativa) y objetivos por ticker, y exige:

1. La suma de las compras sugeridas no supera la caja disponible (mas un
   epsilon de redondeo de un centimo por sugerencia).
2. Ninguna compra sugerida sale con importe <= 0 (sin caja no hay compra).
3. Toda compra cabe en su hueco bruto (el tope solo recorta, nunca infla).

Mutante que la rompe: quitar el `min(amount, max(spendable_cash, ...))` de
InvestmentPlanService.drift_analysis viola 1 y 3 con casi cualquier ejemplo.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance
from app.services.investment_plan_service import InvestmentPlanService
from tests.test_investment_plan_service import _plan
from tests.test_plan_drift_edges import _position

TICKERS = ["AAPL", "MSFT", "NVDA", "GOOG", "AMZN", "TSLA", "META", "JPM"]

money = st.decimals(min_value=Decimal("1"), max_value=Decimal("200000"), places=2)
cash_strategy = st.decimals(min_value=Decimal("-5000"), max_value=Decimal("300000"), places=2)
target_strategy = st.fixed_dictionaries(
    {
        "kind": st.just("ticker"),
        "label": st.sampled_from(TICKERS),
        "target_pct": st.integers(min_value=5, max_value=100),
        "band_pct": st.integers(min_value=0, max_value=10),
    }
)


def _fresh_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = "tenant-test"
    return session


@given(
    positions=st.lists(st.tuples(st.sampled_from(TICKERS), money), min_size=1, max_size=4, unique_by=lambda p: p[0]),
    cash=cash_strategy,
    targets=st.lists(target_strategy, min_size=1, max_size=4, unique_by=lambda t: t["label"]),
)
def test_suggested_buys_never_exceed_cash(positions, cash, targets):
    with _fresh_session() as db:
        service = InvestmentPlanService()
        _plan(service, db, target_allocations=targets)
        for ticker, value in positions:
            _position(db, ticker, value)
        db.add(CashBalance(currency="EUR", balance=cash, as_of=date(2026, 9, 20)))
        db.commit()

        drift = service.drift_analysis(db)

    buys = [s for s in drift["suggestions"] if s["direction"] == "buy"]
    gaps = {g["label"]: g["gap_base"] for g in drift["underweight_gaps"]}

    if drift["status"] == "ok":
        total_buy = sum(Decimal(str(s["amount_base"])) for s in buys)
        available = max(cash, Decimal("0"))
        epsilon = Decimal("0.01") * len(buys)
        assert total_buy <= available + epsilon, (
            f"compras {total_buy} > caja {available} (cash={cash}, targets={targets})"
        )
        for suggestion in buys:
            assert suggestion["amount_base"] > 0, "compra de importe cero o negativo"
            gap = gaps.get(suggestion["label"])
            if gap is not None:
                assert Decimal(str(suggestion["amount_base"])) <= Decimal(str(gap)) + Decimal("0.01"), (
                    "el tope de caja infla la compra por encima de su hueco bruto"
                )
    else:
        # Cartera vacia o FX incompleto: nada que comprar.
        assert buys == []
