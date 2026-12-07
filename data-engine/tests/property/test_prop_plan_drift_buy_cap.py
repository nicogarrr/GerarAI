"""Propiedad (#6776): las compras sugeridas del plan nunca superan la caja.

El bug: AAPL a 0 % con objetivo 100 % sugeria comprar por el valor TOTAL de
la cartera (24.695 EUR) con 10.306 EUR de caja. El fix acota cada compra a
la caja que queda tras las anteriores (la clase «Caja»/«Cash» no la consume).
Esta propiedad barre combinaciones arbitrarias de posiciones, caja (incluida
negativa) y objetivos por ticker y por clase Caja, y exige:

1. La suma de las compras sugeridas (fuera de la clase Caja) no supera la
   caja disponible (mas un epsilon de redondeo de un centimo por sugerencia).
2. Ninguna compra sugerida sale con importe <= 0 (sin caja no hay compra).
3. Toda compra cabe en su hueco bruto (el tope solo recorta, nunca infla).
4. La clase Caja/Cash NO se paga con caja: su sugerencia sale por el hueco
   bruto entero (sin tope) y no descuenta caja a las demas compras.

Sin fase de shrink y sin deadline, como en #6990: con el perfil ci y shrink
el rojo de un mutante tardaba mas de 100 s (sin shrink, 3 s).

Mutante que la rompe: quitar el `min(amount, max(spendable_cash, ...))` de
InvestmentPlanService.drift_analysis viola 1 y 3 con casi cualquier ejemplo.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from hypothesis import HealthCheck, Phase, example, given, settings
from hypothesis import strategies as st
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, CashBalance
from app.services.investment_plan_service import InvestmentPlanService
from tests.test_investment_plan_service import _plan
from tests.test_plan_drift_edges import _position

TICKERS = ["AAPL", "MSFT", "NVDA", "GOOG", "AMZN", "TSLA", "META", "JPM"]
CASH_LABELS = ["Caja", "Cash", "caja", "cash"]

# Sin fase de shrink: un rojo falla en segundos en vez de minimizar el ejemplo.
_NO_SHRINK = [Phase.explicit, Phase.reuse, Phase.generate]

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
cash_target_strategy = st.fixed_dictionaries(
    {
        "kind": st.just("asset_class"),
        "label": st.sampled_from(CASH_LABELS),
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


def _is_cash_target(target: dict) -> bool:
    return target.get("kind") == "asset_class" and str(target.get("label", "")).strip().lower() in {
        "cash",
        "caja",
    }


# Ejemplo que fija la clase Caja: el objetivo AAPL queda dentro de banda
# (nadie consume la caja) y el hueco de Caja (50 % de 10.500 ~= 4.750) supera
# con creces la caja (500). Un mutante que acote la clase Caja por la caja
# (is_cash_class roto) sugerira 500 en vez del hueco entero y cae el assert.
@example(
    positions=[("AAPL", Decimal("10000"))],
    cash=Decimal("500"),
    targets=[{"kind": "ticker", "label": "AAPL", "target_pct": 95, "band_pct": 10}],
    cash_targets=[{"kind": "asset_class", "label": "Caja", "target_pct": 50, "band_pct": 0}],
)
@example(
    positions=[("AAPL", Decimal("10000"))],
    cash=Decimal("500"),
    targets=[{"kind": "ticker", "label": "AAPL", "target_pct": 95, "band_pct": 10}],
    cash_targets=[{"kind": "asset_class", "label": "Cash", "target_pct": 50, "band_pct": 0}],
)
@settings(phases=_NO_SHRINK, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    positions=st.lists(
        st.tuples(st.sampled_from(TICKERS), money), min_size=1, max_size=4, unique_by=lambda p: p[0]
    ),
    cash=cash_strategy,
    targets=st.lists(target_strategy, min_size=1, max_size=4, unique_by=lambda t: t["label"]),
    cash_targets=st.lists(cash_target_strategy, max_size=1),
)
def test_suggested_buys_never_exceed_cash(positions, cash, targets, cash_targets):
    all_targets = targets + cash_targets
    with _fresh_session() as db:
        service = InvestmentPlanService()
        _plan(service, db, target_allocations=all_targets)
        for ticker, value in positions:
            _position(db, ticker, value)
        db.add(CashBalance(currency="EUR", balance=cash, as_of=date(2026, 9, 20)))
        db.commit()

        drift = service.drift_analysis(db)

    buys = [s for s in drift["suggestions"] if s["direction"] == "buy"]
    gaps = {(g["kind"], g["label"]): g["gap_base"] for g in drift["underweight_gaps"]}

    if drift["status"] == "ok":
        cash_buys = [
            s
            for s in buys
            if s["kind"] == "asset_class" and str(s["label"]).strip().lower() in {"cash", "caja"}
        ]
        other_buys = [s for s in buys if s not in cash_buys]

        total_buy = sum(Decimal(str(s["amount_base"])) for s in other_buys)
        available = max(cash, Decimal("0"))
        epsilon = Decimal("0.01") * len(other_buys)
        assert total_buy <= available + epsilon, (
            f"compras {total_buy} > caja {available} (cash={cash}, targets={all_targets})"
        )
        for suggestion in other_buys:
            assert suggestion["amount_base"] > 0, "compra de importe cero o negativo"
            gap = gaps.get((suggestion["kind"], suggestion["label"]))
            if gap is not None:
                assert Decimal(str(suggestion["amount_base"])) <= Decimal(str(gap)) + Decimal("0.01"), (
                    "el tope de caja infla la compra por encima de su hueco bruto"
                )
        for suggestion in cash_buys:
            # La clase Caja no se paga con caja: hueco bruto entero, sin tope,
            # aunque la caja sea insuficiente o negativa.
            gap = gaps.get((suggestion["kind"], suggestion["label"]))
            assert gap is not None
            assert abs(Decimal(str(suggestion["amount_base"])) - Decimal(str(gap))) <= Decimal("0.01"), (
                "la clase Caja/Cash salio acotada por la caja: no se paga con caja"
            )
    else:
        # Cartera vacia o FX incompleto: nada que comprar.
        assert buys == []


def test_cash_class_does_not_reduce_ticker_buy():
    """AAPL por debajo de objetivo y Caja con hueco: la compra de AAPL es
    min(hueco AAPL, caja) y la clase Caja no la reduce (ni consume caja)."""
    cash = Decimal("300")
    targets = [
        {"kind": "ticker", "label": "AAPL", "target_pct": 60, "band_pct": 0},
        {"kind": "asset_class", "label": "Caja", "target_pct": 50, "band_pct": 0},
    ]
    with _fresh_session() as db:
        service = InvestmentPlanService()
        _plan(service, db, target_allocations=targets)
        _position(db, "AAPL", Decimal("5000"))
        _position(db, "MSFT", Decimal("5000"))
        db.add(CashBalance(currency="EUR", balance=cash, as_of=date(2026, 9, 20)))
        db.commit()
        drift = service.drift_analysis(db)

    assert drift["status"] == "ok"
    gaps = {(g["kind"], g["label"]): Decimal(str(g["gap_base"])) for g in drift["underweight_gaps"]}
    buys = {
        (s["kind"], s["label"]): Decimal(str(s["amount_base"]))
        for s in drift["suggestions"]
        if s["direction"] == "buy"
    }
    aapl_gap = gaps[("ticker", "AAPL")]
    cash_gap = gaps[("asset_class", "Caja")]
    assert aapl_gap > cash, "precondicion: el hueco de AAPL supera la caja"
    assert cash_gap > 0, "precondicion: Caja tiene hueco"
    assert abs(buys[("ticker", "AAPL")] - min(aapl_gap, cash)) <= Decimal("0.01")
    assert abs(buys[("asset_class", "Caja")] - cash_gap) <= Decimal("0.01")
