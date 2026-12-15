"""Un tipo de cambio caducado no se usa para el coste base ni para el informe.

Caso real de la auditoría: ``fx_rates`` solo tenía un tipo de 2024 y la compra
era de 2026. ``PortfolioFXService`` devolvía el último tipo guardado aunque
tuviera dos años, así que el coste base salía convertido con un tipo que no era
el de la operación. La ventana máxima es la misma del informe fiscal (7 días:
fines de semana y festivos TARGET). Si hay hueco, se intenta la descarga oficial
del BCE; si no responde o no publica, el coste queda None (N/D), nunca inventado.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FXRate, Portfolio
from app.services import portfolio_ledger_service as ledger_mod
from app.services.connectors.ecb_history import backfill_ecb_rates_sync
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService
from app.services.portfolio_ledger_service import PortfolioLedgerService
from app.services.tax_report_service import TaxReportService

CSV_2026 = (
    "KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n"
    "EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-03-02,1.0500,A\n"
)


@pytest.fixture
def db():
    ledger_mod._ECB_BACKFILL_TRIED.clear()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        session.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
        session.commit()
        yield session
    ledger_mod._ECB_BACKFILL_TRIED.clear()


def _company(db: Session, ticker: str = "AAPL") -> Company:
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        sector="S",
        industry="I",
        company_type="holding",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _old_rate(db: Session) -> None:
    db.add(
        FXRate(
            base_currency="EUR",
            quote_currency="USD",
            rate_date=date(2024, 1, 2),
            rate=Decimal("0.85"),
            source="ECB",
        )
    )
    db.commit()


def _ecb_backfill(calls):
    def fetch(codes, start, end):
        calls.append({"currencies": set(codes), "start": start, "end": end})
        return CSV_2026

    def backfill(db, currencies, start, end):
        return backfill_ecb_rates_sync(
            db, currencies=currencies, start=start, end=end, fetcher=fetch
        )

    return backfill


def _buy_2026(service: PortfolioLedgerService, db: Session):
    service.create_transaction(
        db,
        ticker="AAPL",
        action="buy",
        quantity=Decimal("10"),
        price=Decimal("200"),
        trade_date=date(2026, 3, 2),
        fees=Decimal("0"),
        currency="USD",
    )
    db.commit()
    from app.models import Position

    return db.scalar(select(Position))


def test_tipo_de_2024_no_se_usa_para_compra_de_2026(db):
    _old_rate(db)
    _company(db)
    position = _buy_2026(PortfolioLedgerService(), db)

    assert position.cost_basis_base is None
    assert position.unrealized_pnl_base is None
    assert position.market_value_base is None
    assert position.fx_rate is None
    # El contrato point-in-time sin ventana sigue disponible para lecturas
    # históricas que lo pidan explícitamente.
    assert PortfolioFXService().rate(
        db, quote_currency="USD", base_currency="EUR", as_of=date(2026, 3, 2)
    ) == Decimal("0.85")
    assert PortfolioFXService().rate(
        db,
        quote_currency="USD",
        base_currency="EUR",
        as_of=date(2026, 3, 2),
        max_age_days=MAX_FX_AGE_DAYS,
    ) is None


def test_tipo_caducado_dispara_backfill_bce_y_el_coste_sale_del_tipo_oficial(db):
    _old_rate(db)
    _company(db)
    calls = []
    position = _buy_2026(PortfolioLedgerService(fx_backfill=_ecb_backfill(calls)), db)

    # La serie se pide desde antes de la operación (2026-03-02) hasta hoy:
    # el tipo guardado es de 2024 y no cubre la ventana de la compra.
    assert calls and calls[0]["currencies"] == {"USD"}
    assert calls[0]["start"] <= date(2026, 3, 2)
    assert calls[0]["end"] >= date(2026, 3, 2)
    assert position.cost_basis_base is not None
    assert position.cost_basis_base.quantize(Decimal("0.01")) == Decimal("1904.76")
    found = PortfolioFXService().rate_with_provenance(
        db, quote_currency="USD", base_currency="EUR", as_of=date(2026, 3, 2)
    )
    assert found is not None
    assert found["rate_date"] == date(2026, 3, 2)
    assert found["source"] == "ECB"


def test_si_el_bce_no_responde_el_coste_sigue_siendo_no_disponible(db):
    _old_rate(db)
    _company(db)

    def boom(db, currencies, start, end):
        raise RuntimeError("BCE caido")

    position = _buy_2026(PortfolioLedgerService(fx_backfill=boom), db)
    assert position.cost_basis_base is None
    assert position.fx_rate is None


def test_el_informe_fiscal_tambien_intenta_backfill_y_marca_missing_sin_el(db):
    _old_rate(db)
    company = _company(db)
    from app.models.entities import Transaction

    db.add(
        Transaction(
            company_id=company.id,
            trade_date=date(2026, 3, 2),
            action="dividend",
            quantity=Decimal("1"),
            price=Decimal("100"),
            fees=Decimal("0"),
            currency="USD",
        )
    )
    db.commit()

    stale = TaxReportService().compute_report(db, 2026, include_filing=False)
    assert stale["dividends"][0]["missing_fx"] is True
    assert stale["dividends"][0]["dividends_base"] is None

    calls = []
    fresh = TaxReportService(fx_backfill=_ecb_backfill(calls)).compute_report(
        db, 2026, include_filing=False
    )
    assert calls and calls[0]["currencies"] == {"USD"}
    assert fresh["dividends"][0]["missing_fx"] is False
    assert fresh["dividends"][0]["dividends_base"] == pytest.approx(95.24)
    stored = db.scalar(select(FXRate).where(FXRate.rate_date == date(2026, 3, 2)))
    assert stored is not None and stored.source == "ECB"


def test_rates_for_con_ventana_no_convierte_la_valoracion_actual_con_un_tipo_viejo(db):
    """Foto/XIRR piden rates_for con MAX_FX_AGE_DAYS: el lote tampoco
    puede resucitar el último tipo guardado (cartera a ≈1,176 con el
    EUR/USD BCE en 1,0754, auditoría 2026-12-15). Sin ventana, el
    contrato point-in-time histórico sigue intacto."""
    _old_rate(db)
    fx = PortfolioFXService()
    assert fx.rates_for(
        db,
        quote_currencies={"USD"},
        base_currency="EUR",
        as_of=date(2026, 3, 2),
        max_age_days=MAX_FX_AGE_DAYS,
    ) == {"USD": None}
    assert fx.rates_for(
        db, quote_currencies={"USD"}, base_currency="EUR", as_of=date(2026, 3, 2)
    ) == {"USD": Decimal("0.85")}
    # Dentro de la ventana (7 días) sí convierte.
    assert fx.rates_for(
        db,
        quote_currencies={"USD"},
        base_currency="EUR",
        as_of=date(2024, 1, 9),
        max_age_days=MAX_FX_AGE_DAYS,
    ) == {"USD": Decimal("0.85")}
