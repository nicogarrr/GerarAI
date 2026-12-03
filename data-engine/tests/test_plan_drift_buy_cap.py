"""Las compras sugeridas no superan la caja disponible (AAPL 24.695 EUR con 10.306 de caja)."""
from datetime import date
from decimal import Decimal

from app.models.entities import CashBalance
from app.services.investment_plan_service import InvestmentPlanService
from tests.test_investment_plan_service import _plan
from tests.test_plan_drift_edges import _position, db  # noqa: F401


def _cash(db, amount):
    db.add(CashBalance(currency="EUR", balance=Decimal(amount), as_of=date(2026, 9, 20)))


def test_buy_is_capped_by_cash(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "AAPL", "target_pct": 100, "band_pct": 5}])
    _position(db, "MSFT", "900")
    _cash(db, "100")
    db.commit()
    (suggestion,) = service.drift_analysis(db)["suggestions"]
    # Sin tope seria 100 % de 1000 = 1000; la caja es 100.
    assert suggestion["direction"] == "buy"
    assert suggestion["amount_base"] == 100.0


def test_cash_is_shared_across_buys_and_no_zero_buy(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "ticker", "label": "AAPL", "target_pct": 50, "band_pct": 5},
        {"kind": "ticker", "label": "NVDA", "target_pct": 40, "band_pct": 5},
    ])
    _position(db, "MSFT", "900")
    _cash(db, "100")
    db.commit()
    amounts = [s["amount_base"] for s in service.drift_analysis(db)["suggestions"]]
    assert amounts == [100.0]  # sin caja restante no se sugiere una compra de 0


def test_buy_below_cash_is_not_changed(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "AAPL", "target_pct": 10, "band_pct": 2}])
    _position(db, "MSFT", "800")
    _cash(db, "200")
    db.commit()
    (suggestion,) = service.drift_analysis(db)["suggestions"]
    assert suggestion["amount_base"] == 100.0  # 10 % de 1000, dentro de la caja
