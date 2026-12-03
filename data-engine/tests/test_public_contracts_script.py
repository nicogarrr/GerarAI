"""El script de enriquecimiento solo toca la ultima published/final y respeta el dry-run."""

from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base
from app.services import public_contracts_service as pc
from app.services.public_contracts_service import PublicContract

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "enrich_contract_catalysts.py"
TODAY = date(2026, 12, 2)


@pytest.fixture
def script_module():
    spec = importlib.util.spec_from_file_location("enrich_contract_catalysts_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def env():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    tenant = Tenant(id=2, external_id="t2", name="Main")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = 2
    company = Company(
        ticker="ACME",
        name="Acme Robotics Inc",
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Robotics",
        company_type="mature",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    published = ThesisVersion(
        tenant_id=2,
        company_id=company.id,
        version=1,
        status="published",
        thesis_markdown="# Tesis",
        executive_summary="Resumen",
        catalysts=[{"label": "Resultados", "source": "earnings_calendar", "date": "2027-01-01"}],
    )
    final = ThesisVersion(
        tenant_id=2,
        company_id=company.id,
        version=2,
        status="final",
        thesis_markdown="# Tesis final",
        executive_summary="Resumen final",
    )
    draft = ThesisVersion(
        tenant_id=2,
        company_id=company.id,
        version=3,
        status="draft",
        thesis_markdown="# Borrador",
        executive_summary="Borrador",
    )
    db.add_all([published, final, draft])
    db.commit()
    yield db, company, published, final, draft
    db.close()
    engine.dispose()


def _event(days: int, external_id: str = "A-1") -> PublicContract:
    return PublicContract(
        source="usaspending",
        external_id=external_id,
        matched_name="ACME ROBOTICS INC.",
        counterparty="Department of Defense",
        title="Robotica de defensa",
        event_date=TODAY + timedelta(days=days),
        event_kind="contract_end",
        url=f"https://www.usaspending.gov/award/{external_id}",
        match_basis="exact",
    )


def _fetcher(*_args):
    return [_event(30)]


def test_confirmed_run_updates_only_latest_published_and_final(env, script_module):
    db, company, published, final, draft = env
    report = script_module.run(
        db,
        tenant_id=2,
        source="usaspending",
        confirm=True,
        today=TODAY,
        fetcher=_fetcher,
    )

    assert report["dry_run"] is False
    assert {row["status"] for row in report["updated"]} == {"published", "final"}
    assert len(report["updated"]) == 2
    assert db.get(ThesisVersion, published.id).catalysts[-1]["public_contract_id"] == "usaspending:A-1"
    assert db.get(ThesisVersion, final.id).catalysts[-1]["public_contract_id"] == "usaspending:A-1"
    assert db.get(ThesisVersion, draft.id).catalysts in (None, [])


def test_dry_run_reports_but_does_not_write(env, script_module):
    db, company, published, final, _draft = env
    report = script_module.run(
        db,
        tenant_id=2,
        source="usaspending",
        confirm=False,
        today=TODAY,
        fetcher=_fetcher,
    )

    assert report["dry_run"] is True
    assert len(report["updated"]) == 2
    assert db.get(ThesisVersion, published.id).catalysts == [
        {"label": "Resultados", "source": "earnings_calendar", "date": "2027-01-01"}
    ]
    assert db.get(ThesisVersion, final.id).catalysts in (None, [])


def test_dry_run_releases_the_read_transaction_between_companies(env, script_module):
    """Un barrido de 210 empresas no puede quedarse en una transacción abierta.

    Con idle_in_transaction_session_timeout, la conexión se cerraba a mitad de
    la pasada. El dry-run debe soltar la transacción de lectura por empresa.
    """
    db, _company, _published, _final, _draft = env
    script_module.run(
        db, tenant_id=2, source="usaspending", confirm=False, today=TODAY, fetcher=_fetcher
    )
    assert db.in_transaction() is False


def test_second_confirmed_run_is_idempotent(env, script_module):
    db, _company, _published, _final, _draft = env
    first = script_module.run(
        db, tenant_id=2, source="usaspending", confirm=True, today=TODAY, fetcher=_fetcher
    )
    second = script_module.run(
        db, tenant_id=2, source="usaspending", confirm=True, today=TODAY, fetcher=_fetcher
    )

    assert len(first["updated"]) == 2
    assert second["updated"] == []
    assert len(second["unchanged"]) == 2


def test_past_or_ambiguous_events_are_not_written(env, script_module):
    db, _company, published, final, _draft = env

    def fetcher(*_args):
        return [_event(-5, "A-OLD")]

    report = script_module.run(
        db, tenant_id=2, source="usaspending", confirm=True, today=TODAY, fetcher=fetcher
    )

    assert report["updated"] == []
    assert db.get(ThesisVersion, published.id).catalysts == [
        {"label": "Resultados", "source": "earnings_calendar", "date": "2027-01-01"}
    ]
    assert db.get(ThesisVersion, final.id).catalysts in (None, [])


def test_ted_is_disabled_without_the_explicit_flag(env, script_module, monkeypatch):
    db, _company, _published, _final, _draft = env
    monkeypatch.delenv(pc.TED_ENABLED_ENV, raising=False)
    report = script_module.run(
        db,
        tenant_id=2,
        source="ted",
        confirm=True,
        today=TODAY,
        fetcher=lambda *_args: pytest.fail("TED no debe consultarse apagado"),
    )

    assert report["disabled"]
    assert report["companies"] == 0
    assert report["updated"] == []


def test_http_failure_is_reported_and_writes_nothing(env, script_module):
    db, _company, published, final, _draft = env

    def fetcher(*_args):
        raise script_module.PublicContractsError("usaspending: HTTP 503")

    report = script_module.run(
        db, tenant_id=2, source="usaspending", confirm=True, today=TODAY, fetcher=fetcher
    )

    assert report["errors"] == [{"ticker": "ACME", "error": "usaspending: HTTP 503"}]
    assert report["updated"] == []
    assert db.get(ThesisVersion, published.id).catalysts == [
        {"label": "Resultados", "source": "earnings_calendar", "date": "2027-01-01"}
    ]
    assert db.get(ThesisVersion, final.id).catalysts in (None, [])
