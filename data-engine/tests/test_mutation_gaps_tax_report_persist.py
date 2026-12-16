"""Supervivientes de mutacion en ``get_report`` / ``regenerate_report`` (ronda 3).

Que se reenvian las opciones del calculo, que se persiste todo el informe
(incluida la caja miscelanea y la capa de declaracion), que el GET de un
informe guardado no recalcula nada y que sin informe guardado el GET
devuelve solo el estado sin generar (BCF-10). Sin cambios de criterio fiscal.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Company, Portfolio, TaxReport, Transaction
from app.models.entities import Base
from app.services.tax_report_service import TaxReportService, _json_snapshot


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Portfolio(name="P", base_currency="EUR", is_default=True))
        session.flush()
        company = Company(ticker="AAA", name="AAA", exchange="XETRA", currency="EUR", sector="S",
                          industry="I", company_type="holding", valuation_model="unassigned",
                          special_sources=[], special_risks=[], factor_tags=[])
        session.add(company)
        session.flush()
        session.add(Transaction(portfolio_id=session.query(Portfolio).one().id, company_id=company.id,
                                trade_date=date(2026, 3, 15), action="fee", quantity=Decimal("1"),
                                price=Decimal("-3"), fees=Decimal("0"), currency="EUR",
                                external_id="fee-1", raw_payload={}))
        session.commit()
        yield session


def test_regenerate_forwards_the_fx_options(db, monkeypatch):
    service = TaxReportService()
    seen = {}
    real = service.compute_report

    def spy(db_, year, **kwargs):
        seen.update(kwargs)
        return real(db_, year, **kwargs)

    monkeypatch.setattr(service, "compute_report", spy)
    service.regenerate_report(db, 2026, fx_opening_complete=True, fx_income_by_analogy=True)
    assert seen["fx_opening_complete"] is True
    assert seen["fx_income_by_analogy"] is True


def test_regenerate_persists_the_whole_report(db):
    data = TaxReportService().regenerate_report(db, 2026)
    row = db.query(TaxReport).one()
    assert row.portfolio_id == db.query(Portfolio).one().id
    assert row.base_currency == "EUR"
    assert row.misc == data["misc"] and len(row.misc) == 1
    assert row.generated_at is not None
    assert data["persisted"] is True
    assert data["versioning"]["persisted"] is True
    assert data["generated_at"].startswith(str(row.generated_at.year))


def test_regenerate_twice_updates_the_same_row(db):
    service = TaxReportService()
    service.regenerate_report(db, 2026)
    service.regenerate_report(db, 2026)
    assert db.query(TaxReport).count() == 1


def test_get_report_on_a_saved_report_passes_tme_and_marks_it_persisted(db, monkeypatch):
    service = TaxReportService()
    service.regenerate_report(db, 2026)
    seen = {}
    real = service._build_filing

    def spy(db_, year, data, tme=None):
        seen["tme"] = tme
        return real(db_, year, data, tme=tme)

    monkeypatch.setattr(service, "_build_filing", spy)
    data = service.get_report(db, 2026, tme=Decimal("1.5"))
    assert seen["tme"] == Decimal("1.5")
    assert data["persisted"] is True
    assert data["versioning"]["persisted"] is True
    assert data["misc"] and data["misc"][0]["type"] == "fee"
    assert data["generated_at"] is not None


def test_get_report_without_a_saved_report_returns_state_without_computing(db, monkeypatch):
    # BCF-10: el GET no recalcula el ejercicio ni los anteriores; sin
    # informe guardado devuelve el estado y ninguna cifra.
    service = TaxReportService()

    def boom(*a, **k):
        raise AssertionError("un GET no debe calcular el informe fiscal")

    monkeypatch.setattr(service, "compute_report", boom)
    monkeypatch.setattr(service, "_build_filing", boom)
    data = service.get_report(db, 2026)
    assert data["persisted"] is False
    assert data["state"] == "not_generated"
    assert data["generated_at"] is None
    assert data["summary"] is None
    assert data["filing"]["available"] is False
    assert data["filing"]["needs_regeneration"] is True
    assert data["versioning"]["persisted"] is False
    assert data["versioning"]["regenerate_recommended"] is True
    assert db.query(TaxReport).count() == 0


def test_get_report_on_a_saved_report_does_not_recompute(db, monkeypatch):
    # BCF-10: la capa de declaracion se persiste al regenerar; el GET
    # posterior la lee sin recalcular ejercicios anteriores.
    service = TaxReportService()
    generated = service.regenerate_report(db, 2026)
    row = db.query(TaxReport).one()
    assert "_filing_snapshot" in row.summary

    def boom(*a, **k):
        raise AssertionError("un GET no debe recalcular la fiscalidad")

    monkeypatch.setattr(service, "compute_report", boom)
    monkeypatch.setattr(service, "_build_filing", boom)
    data = service.get_report(db, 2026)
    assert data["persisted"] is True
    assert data["state"] == "generated"
    assert data["generated_at"] == generated["generated_at"]
    assert data["filing"] == _json_snapshot(generated["filing"])
    assert "_filing_snapshot" not in data["summary"]
    assert data["summary"] == generated["summary"]


def test_get_report_legacy_saved_report_without_filing_snapshot_asks_regenerate(db, monkeypatch):
    # Informe guardado antes de persistir la capa: el GET no la recalcula;
    # la declara no disponible y marca el informe desactualizado.
    service = TaxReportService()
    service.regenerate_report(db, 2026)
    row = db.query(TaxReport).one()
    row.summary = {k: v for k, v in row.summary.items() if k != "_filing_snapshot"}
    db.commit()

    def boom(*a, **k):
        raise AssertionError("un GET no debe recalcular la fiscalidad")

    monkeypatch.setattr(service, "compute_report", boom)
    monkeypatch.setattr(service, "_build_filing", boom)
    data = service.get_report(db, 2026)
    assert data["persisted"] is True
    assert data["filing"]["available"] is False
    assert data["filing"]["needs_regeneration"] is True
    assert data["versioning"]["stale"] is True
    assert data["versioning"]["regenerate_recommended"] is True
