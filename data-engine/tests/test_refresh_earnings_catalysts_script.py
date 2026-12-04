"""scripts/refresh_earnings_catalysts.py y refresco con lista de empresas.

Se prueba que el catalizador inferido se sustituye por la fecha real, que los
catalizadores ajenos (contratos) se conservan y que el refresco del calendario
acepta una lista de Company publicadas, no solo cartera/watchlist.
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, EarningsDate, Tenant, ThesisVersion
from app.models.entities import Base
from app.services import earnings_dates_service

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "refresh_earnings_catalysts.py"
TODAY = date(2026, 12, 3)


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("refresh_earnings_catalysts_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def explicit_scope_only():
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        yield
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)


@pytest.fixture
def world(script, explicit_scope_only):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        setup.add(Tenant(id=2, external_id="t2", name="t2"))
        company = Company(
            ticker="TEST",
            name="Test Corp",
            exchange="NYSE",
            currency="USD",
            sector="T",
            industry="T",
            company_type="stock",
            valuation_model="dcf",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
        setup.add(company)
        setup.flush()
        setup.add(
            ThesisVersion(
                tenant_id=2,
                company_id=company.id,
                version=1,
                status="published",
                rating="attractive",
                thesis_markdown="# t",
                executive_summary="s",
                catalysts=[
                    {
                        "label": "Próximo informe periódico (estimado)",
                        "date": "2027-01-27",
                        "source": "sec_filing_cadence",
                        "estimated": True,
                    },
                    {
                        "label": "Fin de contrato público (posible renovación)",
                        "date": "2027-03-31",
                        "source": "usaspending",
                    },
                ],
            )
        )
        setup.commit()
        company_id = company.id
    yield script, engine, company_id
    engine.dispose()


def test_replaces_inferred_with_real_and_keeps_contracts(world):
    script, engine, company_id = world
    with Session(engine) as db:
        company = db.get(Company, company_id)
        db.add(
            EarningsDate(
                ticker="TEST",
                event_date=date(2027, 1, 15),
                confirmed=True,
                source="yahoo",
                source_label="Yahoo Finance (calendarEvents)",
            )
        )
        db.commit()
        updated = script.update_catalysts(db, tenant_id=2, companies=[company], today=TODAY)
        db.commit()
        thesis = db.scalar(select(ThesisVersion).where(ThesisVersion.company_id == company_id))
    assert len(updated) == 1
    catalysts = thesis.catalysts
    assert any(item["source"] == "usaspending" for item in catalysts)
    assert not any(item["source"] == "sec_filing_cadence" for item in catalysts)
    real = next(item for item in catalysts if item["source"] == "earnings_calendar")
    assert real["date"] == "2027-01-15"
    assert real["confirmed"] is True


def test_without_future_date_leaves_thesis_unchanged(world):
    script, engine, company_id = world
    with Session(engine) as db:
        company = db.get(Company, company_id)
        thesis = db.scalar(select(ThesisVersion).where(ThesisVersion.company_id == company_id))
        before = list(thesis.catalysts)
        updated = script.update_catalysts(db, tenant_id=2, companies=[company], today=TODAY)
    assert updated == []
    assert thesis.catalysts == before


def test_unconfirmed_date_sets_estimated_flag(script):
    row = SimpleNamespace(
        event_date=date(2027, 2, 24),
        confirmed=False,
        source="yahoo",
        source_label="Yahoo Finance (calendarEvents)",
        session=None,
        fiscal_label=None,
    )
    item = script._real_catalyst(row)
    assert item["label"] == "Próximos resultados (estimado)"
    assert item["estimated"] is True
    row.confirmed = True
    assert "estimated" not in script._real_catalyst(row)


def test_refresh_accepts_published_companies_and_writes_calendar(world, monkeypatch):
    script, engine, company_id = world
    monkeypatch.setattr(earnings_dates_service, "yahoo_symbol", lambda company: "TEST")
    monkeypatch.setattr(earnings_dates_service, "_us_listed", lambda company: False)

    def yahoo(_symbols):
        return {
            "TEST": {
                "date": date(2027, 1, 15),
                "confirmed": True,
                "source": "yahoo",
                "label": "Yahoo Finance (calendarEvents)",
            }
        }

    with Session(engine) as db:
        db.info["tenant_id"] = 2
        company = db.get(Company, company_id)
        result = earnings_dates_service.refresh_earnings_dates(
            db,
            today=TODAY,
            yahoo_fetcher=yahoo,
            nasdaq_fetcher=lambda _tickers, _today: {},
            companies=[company],
        )
        db.commit()
        row = db.scalar(select(EarningsDate).where(EarningsDate.ticker == "TEST"))
    assert result["written"] == 1
    assert row is not None and row.event_date == date(2027, 1, 15)


def _add_earnings(engine, event_date, confirmed=True, ticker="TEST"):
    with Session(engine) as db:
        db.add(
            EarningsDate(
                ticker=ticker,
                event_date=event_date,
                confirmed=confirmed,
                source="yahoo",
                source_label="Yahoo Finance (calendarEvents)",
            )
        )
        db.commit()


def _run(script, engine, company_id, tenant_id=2):
    with Session(engine) as db:
        company = db.get(Company, company_id)
        updated = script.update_catalysts(db, tenant_id=tenant_id, companies=[company], today=TODAY)
        db.commit()
        return updated


def _catalysts(engine, company_id, tenant_id=2):
    with Session(engine) as db:
        thesis = db.scalar(
            select(ThesisVersion).where(
                ThesisVersion.company_id == company_id, ThesisVersion.tenant_id == tenant_id
            )
        )
        return list(thesis.catalysts)


@pytest.mark.parametrize(
    ("confirmed", "label"),
    [
        (True, "Próximos resultados"),
        (False, "Próximos resultados (estimado)"),
        (None, "Próximos resultados (estimado)"),
    ],
)
def test_label_says_estimated_unless_date_is_confirmed(world, confirmed, label):
    script, engine, company_id = world
    _add_earnings(engine, date(2027, 1, 15), confirmed=confirmed)
    _run(script, engine, company_id)
    real = next(i for i in _catalysts(engine, company_id) if i["source"] == "earnings_calendar")
    assert real["label"] == label


def test_past_earnings_date_is_never_written_as_upcoming(world):
    script, engine, company_id = world
    before = _catalysts(engine, company_id)
    _add_earnings(engine, date(2026, 12, 2))  # ayer
    assert _run(script, engine, company_id) == []
    assert _catalysts(engine, company_id) == before


def test_future_date_wins_over_a_past_one_and_today_counts(world):
    script, engine, company_id = world
    _add_earnings(engine, date(2026, 11, 1))
    _add_earnings(engine, TODAY)
    _add_earnings(engine, date(2027, 2, 1))
    _run(script, engine, company_id)
    real = next(i for i in _catalysts(engine, company_id) if i["source"] == "earnings_calendar")
    assert real["date"] == TODAY.isoformat()


def test_other_tenant_thesis_is_not_touched(world):
    script, engine, company_id = world
    other = [
        {
            "label": "Próximo informe periódico (estimado)",
            "date": "2027-01-27",
            "source": "sec_filing_cadence",
        }
    ]
    with Session(engine) as db:
        db.add(Tenant(id=3, external_id="t3", name="t3"))
        db.add(
            ThesisVersion(
                tenant_id=3,
                company_id=company_id,
                version=1,
                status="published",
                rating="attractive",
                thesis_markdown="# t",
                executive_summary="s",
                catalysts=other,
            )
        )
        db.commit()
    _add_earnings(engine, date(2027, 1, 15))
    updated = _run(script, engine, company_id, tenant_id=2)
    assert len(updated) == 1
    assert _catalysts(engine, company_id, tenant_id=3) == other


def test_inferred_label_without_source_is_replaced_but_unrelated_label_is_kept(world):
    script, engine, company_id = world
    with Session(engine) as db:
        thesis = db.scalar(select(ThesisVersion).where(ThesisVersion.company_id == company_id))
        thesis.catalysts = [
            {"label": "Próximo informe periódico (estimado)", "date": "2027-01-27"},
            {"label": "Próximos resultados (estimado)", "date": "2027-01-28"},
            {"label": "Próximo informe del cliente", "date": "2027-01-29"},
        ]
        db.commit()
    _add_earnings(engine, date(2027, 1, 15))
    _run(script, engine, company_id)
    labels = [i["label"] for i in _catalysts(engine, company_id)]
    assert "Próximo informe periódico (estimado)" not in labels
    assert labels.count("Próximo informe del cliente") == 1
    assert sum(label.startswith("Próximos resultados") for label in labels) == 1


def test_second_run_is_a_noop(world):
    script, engine, company_id = world
    _add_earnings(engine, date(2027, 1, 15))
    assert len(_run(script, engine, company_id)) == 1
    after_first = _catalysts(engine, company_id)
    assert _run(script, engine, company_id) == []
    assert _catalysts(engine, company_id) == after_first


def test_estimated_calendar_item_is_replaced_once_the_date_is_confirmed(world):
    script, engine, company_id = world
    _add_earnings(engine, date(2027, 1, 15), confirmed=False)
    _run(script, engine, company_id)
    assert [i["label"] for i in _catalysts(engine, company_id) if i["source"] == "earnings_calendar"] == [
        "Próximos resultados (estimado)"
    ]
    with Session(engine) as db:
        row = db.scalar(select(EarningsDate).where(EarningsDate.ticker == "TEST"))
        row.confirmed = True
        db.commit()
    _run(script, engine, company_id)
    calendar = [i for i in _catalysts(engine, company_id) if i["source"] == "earnings_calendar"]
    assert [i["label"] for i in calendar] == ["Próximos resultados"]
    assert calendar[0]["confirmed"] is True


def test_catalyst_from_filing_facts_cadence_is_inferred_by_source_alone(script):
    # Sin depender del prefijo de la etiqueta: la fuente basta para sustituirlo por la fecha real.
    assert script._is_inferred({"source": "financial_facts_filing_cadence", "label": "otra etiqueta"}) is True
    assert script._is_inferred({"source": "usaspending", "label": "otra etiqueta"}) is False
