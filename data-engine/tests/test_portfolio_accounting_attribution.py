"""Atribución contable de cartera: identidad y desconocido ≠ 0.

La identidad que se protege: selección + entrada/salida + divisa +
dividendos + comisiones + impuestos = P&L total del ledger, incluidas
posiciones cerradas en el periodo y con las aportaciones externas fuera
del resultado.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice, Position, Transaction
from app.models.entities import Base
from app.services.portfolio_accounting_attribution import (
    LedgerEvent,
    PositionLedger,
    accounting_attribution,
)
from app.services.portfolio_intelligence_service import PortfolioIntelligenceService

CUTOFF = date(2026, 1, 1)


# --- Atribución contable pura ------------------------------------------------


def _usd_position(**overrides) -> PositionLedger:
    """Compra 10 @100 USD antes del corte (FX 0,9), vende 4 @130 en el
    periodo (FX 0,95), quedan 6 valoradas a 150 (FX final 1,0). Dividendo
    20 USD, retención 3 USD, comisión de venta 2 USD, todo FX 0,95."""
    base = dict(
        ticker="ACME",
        currency="USD",
        start_quantity=10.0,
        end_quantity=6.0,
        start_price_native=110.0,  # cierre sin ajustar anterior al corte
        end_value_native=900.0,
        end_value_base=900.0,
        fx_start=0.9,
        fx_end=1.0,
        events=[
            LedgerEvent(date(2025, 6, 1), "buy", quantity=10, price=100, fx_rate=0.9),
            LedgerEvent(date(2026, 3, 1), "sell", quantity=4, price=130, fees=2, fx_rate=0.95),
            LedgerEvent(date(2026, 4, 1), "dividend", cash_amount=20, fx_rate=0.95),
            LedgerEvent(date(2026, 4, 1), "withholding", withholding_cost=3, fx_rate=0.95),
        ],
    )
    base.update(overrides)
    return PositionLedger(**base)


def test_accounting_identity_sums_to_ledger_pnl():
    result = accounting_attribution(
        [_usd_position()],
        cutoff=CUTOFF,
        period_end=date(2026, 12, 31),
        base_currency="EUR",
        external_net_flow_base=500.0,
    )
    components = result["components"]
    # Total independiente: 900 − 110×10×0,9 + 4×130×0,95 + 20×0,95 − 3×0,95 − 2×0,95
    expected_total = 900 - 990 + 494 + 19 - 2.85 - 1.9
    assert result["total_pnl"] == pytest.approx(expected_total)
    assert sum(components.values()) == pytest.approx(expected_total)
    # Selección: no realizado nativo (900−600) − (1100−1000) = 200, a FX final 1,0.
    assert components["selection"] == pytest.approx(200.0)
    # Entrada/salida: realizado 4×(130−100)=120 nativo, a FX de venta 0,95.
    assert components["entry_exit"] == pytest.approx(114.0)
    assert components["dividends"] == pytest.approx(19.0)
    assert components["taxes"] == pytest.approx(-2.85)
    assert components["fees"] == pytest.approx(-1.9)
    # Divisa: P&L de precio en base (900−990+494=404) − 200 − 114 = 90.
    assert components["fx"] == pytest.approx(90.0)
    assert result["external_net_flow"] == 500.0
    assert result["incomplete_components"] == []


def test_accounting_unknown_is_none_not_zero():
    # Sin precio inicial: selección/divisa/total desconocidos; los
    # dividendos registrados sí se conocen y no se contaminan.
    result = accounting_attribution(
        [_usd_position(start_price_native=None)],
        cutoff=CUTOFF,
        period_end=date(2026, 12, 31),
        base_currency="EUR",
        external_net_flow_base=None,
    )
    assert result["components"]["selection"] is None
    assert result["components"]["fx"] is None
    assert result["total_pnl"] is None
    assert result["components"]["dividends"] == pytest.approx(19.0)
    assert result["coverage"]["reasons"]["missing_start_price"] == 1
    assert result["external_net_flow"] is None


def test_accounting_incomplete_ledger_and_unclassified_cash():
    incomplete = accounting_attribution(
        [_usd_position(ledger_complete=False, incomplete_reason="incomplete_ledger")],
        cutoff=CUTOFF,
        period_end=date(2026, 12, 31),
        base_currency="EUR",
        external_net_flow_base=0.0,
    )
    assert all(value is None for value in incomplete["components"].values())
    assert incomplete["total_pnl"] is None

    position = _usd_position()
    position.events.append(LedgerEvent(date(2026, 5, 1), "cash_misc", cash_amount=-50, fx_rate=0.95))
    unclassified = accounting_attribution(
        [position],
        cutoff=CUTOFF,
        period_end=date(2026, 12, 31),
        base_currency="EUR",
        external_net_flow_base=0.0,
    )
    assert unclassified["total_pnl"] is None
    assert unclassified["coverage"]["reasons"]["unclassified_cash"] == 1


def test_accounting_closed_position_and_zero_recorded_dividends():
    # Posición comprada y vendida dentro del periodo, sin dividendos en un
    # ledger completo: dividendos 0 REGISTRADO (hecho del ledger).
    position = PositionLedger(
        ticker="CERRADA",
        currency="EUR",
        start_quantity=0.0,
        end_quantity=0.0,
        start_price_native=None,
        end_value_native=None,
        end_value_base=None,
        fx_start=None,
        fx_end=1.0,
        events=[
            LedgerEvent(date(2026, 2, 1), "buy", quantity=5, price=10, fees=1, fx_rate=1.0),
            LedgerEvent(date(2026, 6, 1), "sell", quantity=5, price=14, fees=1, fx_rate=1.0),
        ],
    )
    result = accounting_attribution(
        [position],
        cutoff=CUTOFF,
        period_end=date(2026, 12, 31),
        base_currency="EUR",
        external_net_flow_base=0.0,
    )
    assert result["components"]["entry_exit"] == pytest.approx(20.0)
    assert result["components"]["selection"] == pytest.approx(0.0)
    assert result["components"]["fx"] == pytest.approx(0.0)
    assert result["components"]["dividends"] == 0.0
    assert result["components"]["fees"] == pytest.approx(-2.0)
    assert result["total_pnl"] == pytest.approx(18.0)


# --- Adaptador con DB --------------------------------------------------------


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_accounting_adapter_includes_closed_positions_and_external_flows(db):
    company = Company(
        ticker="CERR",
        name="Cerrada",
        exchange="BME",
        currency="EUR",
        sector="Tech",
        industry="I",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    db.add_all(
        [
            Transaction(
                company_id=company.id,
                trade_date=date(2026, 2, 1),
                action="buy",
                quantity=Decimal("5"),
                price=Decimal("10"),
                fees=Decimal("1"),
                currency="EUR",
            ),
            Transaction(
                company_id=company.id,
                trade_date=date(2026, 6, 1),
                action="sell",
                quantity=Decimal("5"),
                price=Decimal("14"),
                fees=Decimal("1"),
                currency="EUR",
            ),
            Transaction(
                company_id=None,
                trade_date=date(2026, 1, 15),
                action="deposit",
                quantity=Decimal("1"),
                price=Decimal("1000"),
                currency="EUR",
            ),
        ]
    )
    db.commit()
    result = PortfolioIntelligenceService()._accounting_attribution(db, [], CUTOFF, "EUR")
    assert result["total_pnl"] == pytest.approx(18.0)
    assert result["components"]["entry_exit"] == pytest.approx(20.0)
    assert result["external_net_flow"] == pytest.approx(1000.0)
    assert result["positions"][0]["ticker"] == "CERR"


def test_accounting_adapter_open_position_uses_unadjusted_start_close(db):
    company = Company(
        ticker="ABI",
        name="Abierta",
        exchange="BME",
        currency="EUR",
        sector="Tech",
        industry="I",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    position = Position(
        company_id=company.id,
        quantity=Decimal("10"),
        currency="EUR",
        base_currency="EUR",
        market_value_native=Decimal("1500"),
        market_value_base=Decimal("1500"),
    )
    db.add(position)
    db.add(
        Transaction(
            company_id=company.id,
            trade_date=date(2025, 6, 1),
            action="buy",
            quantity=Decimal("10"),
            price=Decimal("100"),
            currency="EUR",
        )
    )
    # Cierre sin ajustar 110; el ajustado (90) ya descuenta dividendos.
    db.add(
        MarketPrice(
            company_id=company.id,
            date=date(2025, 12, 31),
            close=Decimal("110"),
            adj_close=Decimal("90"),
            source="test",
        )
    )
    db.commit()
    result = PortfolioIntelligenceService()._accounting_attribution(db, [(position, company)], CUTOFF, "EUR")
    # Selección: (1500−1000) − (1100−1000) = 400; total = 1500−1100 = 400.
    assert result["components"]["selection"] == pytest.approx(400.0)
    assert result["total_pnl"] == pytest.approx(400.0)
