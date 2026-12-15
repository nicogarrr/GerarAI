"""EUR/USD coherente entre pantallas: una fuente, una conversion, unas fechas.

Caso de la auditoria 2026-12-15: la misma conversion USD->EUR salia con
tipos y fechas distintos segun la pantalla (posiciones fechaban el tipo con
la fecha del precio, la caja convertia sin ventana de frescura, el refresco
revalorizaba con el ultimo tipo guardado aunque fuera de otra temporada, el
cruce SOTP declaraba la fecha mas nueva de las patas y los flujos externos
se convertian con el tipo de la foto, no el de su fecha).

Contrato unico: tipos de ``fx_rates`` (BCE), ventana fresca de
``MAX_FX_AGE_DAYS`` sobre la fecha que se convierte, y la fecha/fuente
declaradas son las del tipo usado. Se prueba con varias empresas y divisas.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CashBalance,
    Company,
    FXRate,
    Portfolio,
    Position,
    Transaction,
)
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService, is_rate_fresh
from app.services.portfolio_snapshot_service import PortfolioSnapshotService
from app.services.risk_service import RiskService
from app.services.user_sotp_service import convert_amount

RATE_DATE = date(2026, 9, 18)
AS_OF = date(2026, 9, 21)  # lunes: el tipo del viernes sigue fresco (3 dias)

# EUR por 1 divisa, como guarda el refresco BCE.
ECB_RATES = {"USD": "0.85", "GBP": "1.17", "CHF": "1.05", "JPY": "0.0061"}
COMPANIES = [
    ("AAPL", "USD", "2000"),
    ("MSFT", "USD", "1000"),
    ("SHEL", "GBP", "1000"),
    ("NESN", "CHF", "1000"),
    ("7203", "JPY", "100000"),
]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        session.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
        session.commit()
        yield session


def _company(db: Session, ticker: str, currency: str) -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Co", exchange="NASDAQ", currency=currency,
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _ecb(db: Session, quote: str, rate: str, on: date = RATE_DATE) -> None:
    db.add(FXRate(base_currency="EUR", quote_currency=quote,
                  rate=Decimal(rate), rate_date=on, source="ECB"))
    db.commit()


def test_posiciones_y_caja_de_varias_empresas_comparten_tipo_fecha_y_fuente(db):
    for quote, rate in ECB_RATES.items():
        _ecb(db, quote, rate)
    expected_total = Decimal("0")
    for ticker, currency, native in COMPANIES:
        company = _company(db, ticker, currency)
        rate = Decimal(ECB_RATES[currency])
        value_base = Decimal(native) * rate
        expected_total += value_base
        db.add(Position(
            company_id=company.id, quantity=Decimal("10"),
            market_price=Decimal(native) / 10, currency=currency,
            market_value_native=Decimal(native), market_value_base=value_base,
            fx_rate=rate, base_currency="EUR", as_of=AS_OF,
        ))
    db.add(CashBalance(currency="USD", balance=Decimal("1000"), as_of=AS_OF))
    db.add(CashBalance(currency="CHF", balance=Decimal("500"), as_of=AS_OF))
    db.commit()
    expected_total += Decimal("1000") * Decimal(ECB_RATES["USD"])
    expected_total += Decimal("500") * Decimal(ECB_RATES["CHF"])

    result = RiskService().dashboard(db)

    assert result["status"] == "ok"
    assert result["total_value"] == pytest.approx(float(expected_total))
    by_scope_currency = {(r["scope"], r["currency"]): r for r in result["fx_rates"]}
    for currency, rate in ECB_RATES.items():
        row = by_scope_currency[("positions", currency)]
        assert row["rate"] == pytest.approx(float(rate))
        # La fecha declarada es la del tipo BCE, no la del precio (AS_OF).
        assert row["as_of"] == RATE_DATE.isoformat()
        assert row["source"] == "ECB"
    # Caja y posiciones en USD: exactamente el mismo tipo, fecha y fuente.
    for currency in ("USD", "CHF"):
        cash = by_scope_currency[("cash", currency)]
        positions = by_scope_currency[("positions", currency)]
        assert (cash["rate"], cash["as_of"], cash["source"]) == (
            positions["rate"], positions["as_of"], positions["source"]
        )


def test_tipo_caducado_no_convierte_caja_ni_se_publica_en_posiciones(db):
    _ecb(db, "USD", "0.93", on=date(2026, 8, 3))  # otra temporada
    company = _company(db, "AAPL", "USD")
    db.add(Position(
        company_id=company.id, quantity=Decimal("10"), market_price=Decimal("200"),
        currency="USD", market_value_native=Decimal("2000"),
        market_value_base=Decimal("1860"), fx_rate=Decimal("0.93"),
        base_currency="EUR", as_of=AS_OF,
    ))
    db.add(CashBalance(currency="USD", balance=Decimal("1000"), as_of=AS_OF))
    db.commit()

    result = RiskService().dashboard(db)

    assert result["status"] == "incomplete_fx"
    assert result["fx_rates"] == []
    kinds = {row["kind"] for row in result["missing_fx"]}
    assert kinds == {"position_fx_stale", "cash"}


def test_cruce_declara_la_fecha_mas_antigua_y_rechaza_caducados(db):
    _ecb(db, "CNY", "0.13", on=date(2026, 9, 15))
    _ecb(db, "USD", "0.85", on=RATE_DATE)

    converted = convert_amount(db, 1000.0, "CNY", "USD", AS_OF)
    assert converted is not None
    amount, how = converted
    assert amount == pytest.approx(1000 * 0.13 / 0.85)
    assert "2026-09-15" in how  # pata mas antigua, no la mas nueva
    assert "ECB" in how
    # Fuera de la ventana fresca no hay conversion, como en Cartera.
    assert convert_amount(db, 1000.0, "CNY", "USD", date(2026, 10, 1)) is None


def test_flujo_externo_se_convierte_con_el_tipo_de_su_fecha(db):
    portfolio = db.query(Portfolio).one()
    _ecb(db, "USD", "0.90", on=date(2026, 8, 3))
    _ecb(db, "USD", "0.85", on=RATE_DATE)
    db.add(Transaction(
        portfolio_id=portfolio.id, trade_date=date(2026, 8, 4), action="deposit",
        quantity=Decimal("1"), price=Decimal("1000"), currency="USD",
    ))
    db.commit()

    total, ambiguous = PortfolioSnapshotService()._external_flows(
        db, portfolio_id=portfolio.id, as_of=AS_OF, base_currency="EUR",
        after=date(2026, 8, 1),
    )
    assert ambiguous == []
    assert total == Decimal("900.00")  # 1000 USD al tipo de agosto, no al de septiembre


def test_frescura_rechaza_tipos_futuros_y_ventana_unica(db):
    assert is_rate_fresh(RATE_DATE, as_of=AS_OF, max_age_days=MAX_FX_AGE_DAYS)
    assert not is_rate_fresh(date(2026, 9, 22), as_of=AS_OF, max_age_days=MAX_FX_AGE_DAYS)
    assert not is_rate_fresh(date(2026, 9, 13), as_of=AS_OF, max_age_days=MAX_FX_AGE_DAYS)
    _ecb(db, "USD", "0.85")
    table = PortfolioFXService().fx_table(
        db, currencies={"USD"}, base_currency="EUR", as_of_max=AS_OF
    )
    found = PortfolioFXService.rate_from_table_with_provenance(
        table, quote_currency="USD", base_currency="EUR", as_of=AS_OF
    )
    assert found == {
        "rate": Decimal("0.8500000000"), "rate_date": RATE_DATE,
        "source": "ECB", "direction": "direct",
    }
