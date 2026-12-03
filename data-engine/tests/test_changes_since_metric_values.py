"""«Qué ha cambiado» (idea Jera Value): valor anterior → nuevo por métrica en changes-since,
derivado de los hechos ya guardados (sin migraciones)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FinancialFact
from app.services.company_changes_service import changes_since

SINCE = datetime(2026, 10, 1, tzinfo=UTC)


def _fact(db, company, metric, value, period, when, source="sec_xbrl"):
    db.add(FinancialFact(company_id=company.id, metric=metric, value=Decimal(value), unit="USD", period=period,
                         source_type=source, created_at=when, updated_at=when))


def test_changes_since_lists_old_and_new_value_per_metric():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = Company(ticker="CHG", name="Change Co", exchange="NASDAQ", currency="USD", sector="T", industry="T",
                          company_type="stock", valuation_model="dcf", special_sources=[], special_risks=[], factor_tags=[])
        db.add(company)
        db.flush()
        before, after = datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 10, 15, tzinfo=UTC)
        _fact(db, company, "revenue", "100", "FY2025", before)
        _fact(db, company, "revenue", "104", "FY2025", after)  # revisión del mismo periodo
        _fact(db, company, "fcf", "20", "Q2 2026", before)
        _fact(db, company, "fcf", "26", "Q3 2026", after)  # periodo nuevo
        _fact(db, company, "eps", "1.5", "Q3 2026", after)  # sin dato previo
        db.commit()
        out = changes_since(db, company.id, SINCE)
    by_metric = {c["metric"]: c for c in out["cambios_metricas"]}
    assert by_metric["revenue"]["anterior"]["valor"] == 100.0 and by_metric["revenue"]["nuevo"]["valor"] == 104.0
    assert by_metric["fcf"]["anterior"]["periodo"] == "Q2 2026" and by_metric["fcf"]["nuevo"]["periodo"] == "Q3 2026"
    assert by_metric["eps"]["anterior"] is None
    assert all(c["fuente"] == "sec_xbrl" for c in out["cambios_metricas"])


def _db_with_company():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = Company(ticker="GOOGL", name="Alphabet", exchange="NASDAQ", currency="USD", sector="T", industry="T",
                      company_type="stock", valuation_model="dcf", special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.flush()
    return db, company


def test_changes_since_never_compares_across_a_decade():
    """Un relleno historico guardado despues (FY2013) no puede ser el 'anterior' de FY2023."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "capex", "-7358", "FY2013", datetime(2026, 9, 20, tzinfo=UTC))  # relleno, el mas reciente guardado
        _fact(db, company, "capex", "32250", "FY2023", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE)
    change = {c["metric"]: c for c in out["cambios_metricas"]}["capex"]
    assert change["nuevo"]["periodo"] == "FY2023"
    assert change["anterior"] is None  # dato nuevo, no un salto de 10 anios


def test_changes_since_compares_with_the_adjacent_period_and_declares_both():
    db, company = _db_with_company()
    with db:
        _fact(db, company, "capex", "-7358", "FY2013", datetime(2026, 9, 25, tzinfo=UTC))
        _fact(db, company, "capex", "30000", "FY2022", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "capex", "32250", "FY2023", datetime(2026, 10, 15, tzinfo=UTC))
        _fact(db, company, "fcf", "10", "Q1 2025", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "fcf", "12", "Q4 2024", datetime(2026, 9, 2, tzinfo=UTC))
        _fact(db, company, "fcf", "15", "Q2 2025", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE)
    by = {c["metric"]: c for c in out["cambios_metricas"]}
    assert (by["capex"]["anterior"]["periodo"], by["capex"]["nuevo"]["periodo"]) == ("FY2022", "FY2023")
    # trimestral: el trimestre inmediatamente previo, aunque se guardara antes que otro mas lejano
    assert (by["fcf"]["anterior"]["periodo"], by["fcf"]["nuevo"]["periodo"]) == ("Q1 2025", "Q2 2025")


def test_changes_since_does_not_mix_annual_and_quarterly_or_unknown_periods():
    db, company = _db_with_company()
    with db:
        _fact(db, company, "revenue", "400", "FY2025", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "revenue", "110", "Q1 2026", datetime(2026, 10, 15, tzinfo=UTC))
        _fact(db, company, "eps", "1", "TTM", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "eps", "2", "FY2026", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE)
    by = {c["metric"]: c for c in out["cambios_metricas"]}
    assert by["revenue"]["anterior"] is None
    assert by["eps"]["anterior"] is None
