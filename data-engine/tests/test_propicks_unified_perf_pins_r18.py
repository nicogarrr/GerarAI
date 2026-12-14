"""Fiabilidad r18: /propicks/unified no hidrata entidades ni redescubre ids.

- quality_for_companies/_fcf_pairs: financial_facts FCF son ~396.000 filas
  en produccion; la entidad completa se hidrataba para 200 empresas.
- latest_public_signals con company_ids: el GROUP BY de descubrimiento
  redescubria los ids que el llamador ya habia acotado.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Company, ProPicksRadarSnapshot, Tenant
from app.services.propicks_radar_quality import quality_for_companies
from app.services.propicks_radar_store import FORMULA_VERSION, latest_public_signals
from tests.test_propicks_radar_quality import AS_OF, _company, _seed_clear_inputs


def _db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(engine)()
    session.add(Tenant(id=1, external_id="t"))
    session.commit()
    return engine, session


def _capture(engine, fn):
    statements: list[str] = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", _record)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", _record)
    return result, statements


def test_quality_never_hydrates_full_financial_facts():
    engine, db = _db()
    _company(db, 1)
    _seed_clear_inputs(db, 1)
    db.expunge_all()
    verdicts, statements = _capture(
        engine, lambda: quality_for_companies(db, [1], as_of=AS_OF))
    assert verdicts[1]["passed"] is True
    fact_selects = [s for s in statements if "financial_facts" in s]
    assert fact_selects
    for statement in fact_selects:
        assert "accession_number" not in statement
        assert "confidence" not in statement


def test_latest_public_signals_with_ids_skips_discovery_group_by():
    engine, db = _db()
    db.add(Company(id=7, ticker="Q7", name="Quality 7", exchange="NASDAQ",
                   currency="USD", sector="Technology", industry="Test",
                   company_type="large_cap", valuation_model="dcf"))
    db.add(ProPicksRadarSnapshot(
        company_id=7, scan_date=date(2026, 10, 30), formula_version=FORMULA_VERSION,
        evaluated_at=datetime(2026, 10, 30, 22, tzinfo=UTC),
        status="ok", payload={"status": "ok", "formula_version": FORMULA_VERSION,
                              "price_date": "2026-10-29",
                              "current": {"level": 1, "close": 80, "signal_date": "2026-10-29"}}))
    db.commit()
    db.expunge_all()
    signals, statements = _capture(
        engine, lambda: latest_public_signals(db, as_of=AS_OF, company_ids={7}))
    assert [s["company_id"] for s in signals] == [7]
    assert signals[0]["payload"]["status"] == "ok"
    assert not any("GROUP BY" in s.upper() for s in statements)
