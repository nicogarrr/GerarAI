"""Las compras sugeridas no superan la caja disponible (AAPL 24.695 EUR con 10.306 de caja)."""
from datetime import date
from decimal import Decimal

from app.models.entities import CashBalance, Position
from app.services.investment_plan_service import InvestmentPlanService
from tests.test_investment_plan_service import _plan
from tests.test_plan_drift_edges import _company, _position, db  # noqa: F401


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


def test_caja_clase_no_consume_caja_y_no_se_acota(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "asset_class", "label": "Cash", "target_pct": 50, "band_pct": 5},
        {"kind": "ticker", "label": "AAPL", "target_pct": 40, "band_pct": 5},
    ])
    _position(db, "MSFT", "600")
    _cash(db, "400")
    db.commit()
    by = {s["label"]: s["amount_base"] for s in service.drift_analysis(db)["suggestions"]}
    # Caja 400/1000 = 40 % vs 50 %: hueco 100, sin tope. AAPL 40 % de 1000 = 400, caja intacta.
    assert by["Cash"] == 100.0
    assert by["AAPL"] == 400.0


def test_clase_caja_en_espanol_tambien_exenta_y_otra_asset_class_se_acota(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[
        {"kind": "asset_class", "label": "Caja", "target_pct": 50, "band_pct": 5},
        {"kind": "asset_class", "label": "Bonos", "target_pct": 40, "band_pct": 5},
    ])
    _position(db, "MSFT", "600")
    _cash(db, "400")
    db.commit()
    by = {s["label"]: s["amount_base"] for s in service.drift_analysis(db)["suggestions"]}
    assert by["Caja"] == 100.0
    assert by["Bonos"] == 400.0  # cabe en la caja (400), la clase Caja no la consumio


def test_un_ticker_llamado_cash_no_es_la_clase_caja(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "Cash", "target_pct": 100, "band_pct": 5}])
    _position(db, "MSFT", "900")
    _cash(db, "100")
    db.commit()
    (suggestion,) = service.drift_analysis(db)["suggestions"]
    assert suggestion["amount_base"] == 100.0  # kind=ticker: se acota


def test_caja_negativa_no_sugiere_compras(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "AAPL", "target_pct": 50, "band_pct": 5}])
    _position(db, "MSFT", "1000")
    _cash(db, "-200")
    db.commit()
    drift = service.drift_analysis(db)
    assert drift["suggestions"] == []
    assert drift["underweight_gaps"][0]["label"] == "AAPL"  # el hueco bruto sigue disponible


def test_hueco_bruto_sin_tope_aunque_la_compra_acotada_sea_cero(db):  # noqa: F811
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "AAPL", "target_pct": 100, "band_pct": 5}])
    _position(db, "MSFT", "1000")
    db.commit()  # sin caja
    drift = service.drift_analysis(db)
    assert drift["suggestions"] == []
    assert drift["underweight_gaps"] == [{"kind": "ticker", "label": "AAPL", "gap_base": 1000.0}]


def test_empty_portfolio_publishes_neither_suggestions_nor_gaps(db):  # noqa: F811
    """Cartera vacia: el hueco bruto tambien se vacia (el chat pintaria $0.00)."""
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "AAPL", "target_pct": 100, "band_pct": 5}])
    db.commit()
    drift = service.drift_analysis(db)
    assert drift["status"] == "empty_portfolio"
    assert drift["suggestions"] == []
    assert drift["underweight_gaps"] == []


def test_missing_fx_publishes_no_raw_gap(db):  # noqa: F811
    """Con FX incompleto no se publica hueco bruto (pina el vaciado de missing_fx)."""
    service = InvestmentPlanService()
    _plan(service, db, target_allocations=[{"kind": "ticker", "label": "MSFT", "target_pct": 100, "band_pct": 5}])
    company = _company("MSFT")
    db.add(company)
    db.flush()
    db.add(Position(company_id=company.id, quantity=Decimal("10"), market_price=Decimal("100"),
                    currency="USD", market_value_base=None, as_of=date(2026, 9, 20)))
    db.commit()
    drift = service.drift_analysis(db)
    assert drift["status"] == "incomplete_fx"
    assert drift["suggestions"] == []
    assert drift["underweight_gaps"] == []
