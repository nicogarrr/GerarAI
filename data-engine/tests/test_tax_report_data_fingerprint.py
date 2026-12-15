"""El informe fiscal persistido deja de presentarse como actual si cambian sus datos.

Un GET nunca recalcula ni borra el informe: devuelve lo guardado con
``persisted=True``, pero si la huella de transacciones/caja/dividendos ya no
coincide marca ``versioning.stale`` y ``regenerate_recommended``. Regenerar
guarda la huella nueva y limpia el aviso.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Base,
    CashBalance,
    Company,
    FxConversion,
    FXRate,
    Portfolio,
    TaxReport,
    Transaction,
)
from app.services.tax_report_service import TaxReportService
from app.services.tax_report_versioning import (
    MARKER_DATA_FINGERPRINT,
    REASON_DATA_CHANGED,
    report_versioning,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        session.add(Portfolio(name="Main", base_currency="EUR", is_default=True))
        session.commit()
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="AAPL",
        name="AAPL",
        exchange="NASDAQ",
        currency="EUR",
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


def _buy(db: Session, company: Company, price: Decimal = Decimal("100")) -> Transaction:
    row = Transaction(
        company_id=company.id,
        trade_date=date(2025, 3, 10),
        action="buy",
        quantity=Decimal("10"),
        price=price,
        fees=Decimal("0"),
        currency="EUR",
    )
    db.add(row)
    db.commit()
    return row


def _report(db: Session) -> dict:
    return TaxReportService().regenerate_report(db, 2025)


def _stored(db: Session) -> TaxReport:
    report = db.scalar(select(TaxReport).where(TaxReport.fiscal_year == 2025))
    assert report is not None
    return report


def _stale_marker(data: dict) -> dict:
    assert data["persisted"] is True
    assert data["versioning"]["stale"] is True
    assert data["versioning"]["regenerate_recommended"] is True
    assert data["versioning"]["data_changed"] is True
    marker = [
        item
        for item in data["versioning"]["outdated"]
        if item["marker"] == MARKER_DATA_FINGERPRINT
    ]
    assert marker and marker[0]["reason"] == REASON_DATA_CHANGED
    return marker[0]


def test_informe_recien_regenerado_esta_al_dia(db):
    company = _company(db)
    _buy(db, company)
    _report(db)

    data = TaxReportService().get_report(db, 2025)
    assert data["persisted"] is True
    assert data["versioning"]["stale"] is False
    assert data["versioning"]["regenerate_recommended"] is False
    assert data["versioning"]["data_changed"] is False
    assert data["versioning"]["outdated"] == []
    assert _stored(db).data_fingerprint["digest"]


def test_anadir_dividendo_marca_stale_sin_borrar_el_informe(db):
    company = _company(db)
    _buy(db, company)
    _report(db)
    report_id = _stored(db).id
    fingerprint_before = _stored(db).data_fingerprint
    generated_at = _stored(db).generated_at

    db.add(
        Transaction(
            company_id=company.id,
            trade_date=date(2025, 6, 1),
            action="dividend",
            quantity=Decimal("1"),
            price=Decimal("50"),
            fees=Decimal("0"),
            currency="EUR",
        )
    )
    db.commit()

    data = TaxReportService().get_report(db, 2025)
    marker = _stale_marker(data)
    assert marker["stored"] == fingerprint_before["digest"]
    assert marker["current"] != marker["stored"]
    # El GET no borra ni reescribe el informe guardado.
    stored = db.get(TaxReport, report_id)
    assert stored is not None
    assert stored.data_fingerprint == fingerprint_before
    assert stored.generated_at == generated_at

    fresh = _report(db)
    assert fresh["versioning"]["stale"] is False
    assert TaxReportService().get_report(db, 2025)["versioning"]["stale"] is False


def test_editar_una_operacion_marca_stale(db):
    company = _company(db)
    buy = _buy(db, company)
    _report(db)

    buy.price = Decimal("120")
    db.commit()

    _stale_marker(TaxReportService().get_report(db, 2025))


def test_borrar_una_operacion_marca_stale(db):
    company = _company(db)
    buy = _buy(db, company)
    _report(db)

    db.delete(buy)
    db.commit()

    _stale_marker(TaxReportService().get_report(db, 2025))


def test_anadir_caja_marca_stale(db):
    company = _company(db)
    _buy(db, company)
    _report(db)

    db.add(CashBalance(currency="EUR", balance=Decimal("1000"), as_of=date(2025, 1, 1)))
    db.commit()

    _stale_marker(TaxReportService().get_report(db, 2025))


def test_informe_sin_huella_es_stale_nunca_vigente(db):
    company = _company(db)
    _buy(db, company)
    _report(db)
    stored = _stored(db)
    stored.data_fingerprint = None
    db.commit()

    marker = _stale_marker(TaxReportService().get_report(db, 2025))
    assert marker["stored"] is None


def test_versioning_puro_no_cambia_sin_huellas():
    result = report_versioning({"securities_fx_criterion": "dgt_native_gain_sale_date_v1"}, persisted=True)
    assert result == {
        "persisted": True,
        "stale": False,
        "regenerate_recommended": False,
        "outdated": [],
    }

    changed = report_versioning(
        {"securities_fx_criterion": "dgt_native_gain_sale_date_v1"},
        persisted=True,
        stored_fingerprint={"version": 1, "digest": "old"},
        current_fingerprint={"version": 1, "digest": "new"},
    )
    assert changed["stale"] is True
    assert changed["data_changed"] is True
    assert changed["outdated"][-1]["reason"] == REASON_DATA_CHANGED


def test_backfill_de_tipos_bce_marca_stale(db):
    """Informe generado antes del backfill BCE: al llegar los tipos, stale."""
    company = _company(db)
    _buy(db, company)
    _report(db)
    assert TaxReportService().get_report(db, 2025)["versioning"]["stale"] is False

    db.add(
        FXRate(
            base_currency="EUR",
            quote_currency="USD",
            rate=Decimal("0.85"),
            rate_date=date(2025, 3, 10),
            source="ecb",
        )
    )
    db.commit()
    _stale_marker(TaxReportService().get_report(db, 2025))


def test_conversion_de_divisa_marca_stale(db):
    company = _company(db)
    _buy(db, company)
    _report(db)

    db.add(
        FxConversion(
            trade_date=date(2025, 4, 1),
            disposed_currency="EUR",
            disposed_amount=Decimal("850"),
            acquired_currency="USD",
            acquired_amount=Decimal("1000"),
            external_id="fx-1",
        )
    )
    db.commit()
    _stale_marker(TaxReportService().get_report(db, 2025))
