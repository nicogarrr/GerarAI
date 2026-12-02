"""Script de enriquecimiento: tenant 2, solo tesis sanitarias, sin cartera/watchlist.

Se carga el script con importlib (no es un paquete) y se inyecta un colector
falso: ningún test sale a la red.
"""

from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, Position, Tenant, ThesisVersion, WatchItem
from app.models.entities import Base
from app.services import clinical_catalysts_service as cc

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "enrich_clinical_catalysts.py"
TODAY = date(2026, 6, 15)


@pytest.fixture
def script_module():
    spec = importlib.util.spec_from_file_location("enrich_clinical_catalysts_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _company(ticker: str, name: str, sector: str, industry: str) -> Company:
    return Company(
        ticker=ticker,
        name=name,
        exchange="NASDAQ",
        currency="USD",
        sector=sector,
        industry=industry,
        company_type="operating",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )


def _thesis(tenant_id: int, company_id: int, version: int, status: str, catalysts=None) -> ThesisVersion:
    return ThesisVersion(
        tenant_id=tenant_id,
        company_id=company_id,
        version=version,
        status=status,
        thesis_markdown="# Tesis",
        executive_summary="Resumen",
        catalysts=catalysts or [],
    )


def _world() -> tuple[Any, dict[str, int]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        t1 = Tenant(external_id="t1", name="otro")
        t2 = Tenant(external_id="t2", name="principal")
        setup.add_all([t1, t2])
        setup.flush()

        health = _company("BIO", "Acme Bio Inc.", "Healthcare", "Biotechnology")
        other = _company("SOFT", "Soft Co", "Technology", "Software")
        setup.add_all([health, other])
        setup.flush()

        published = _thesis(
            t2.id,
            health.id,
            2,
            "published",
            [{"source": "earnings_calendar", "label": "Próximos resultados", "date": "2026-07-01"}],
        )
        final = _thesis(t2.id, health.id, 3, "final", [])
        other_tenant = _thesis(
            t1.id,
            health.id,
            1,
            "published",
            [{"source": "clinicaltrials_gov", "external_id": "NCT_OTRO_TENANT", "date": "2027-01-01"}],
        )
        non_health = _thesis(t2.id, other.id, 1, "published", [])
        setup.add_all([published, final, other_tenant, non_health])

        position = Position(tenant_id=t2.id, company_id=health.id, quantity=Decimal("10"))
        watch = WatchItem(tenant_id=t2.id, symbol="BIO", company="Acme Bio Inc.")
        setup.add_all([position, watch])
        setup.commit()

        ids = {
            "t1": int(t1.id),
            "t2": int(t2.id),
            "health": int(health.id),
            "other": int(other.id),
            "position": int(position.id),
            "watch": int(watch.id),
        }
    return engine, ids


def _fake_collector(*_args, **_kwargs) -> dict:
    return {
        "as_of": TODAY.isoformat(),
        "future_catalysts": [
            {
                "source": cc.SOURCE_CLINICALTRIALS,
                "external_id": "NCT12345678",
                "kind": "clinical_trial_primary_completion",
                "label": "Fin primario de ensayo clínico fase 3: Acme",
                "date": (TODAY + timedelta(days=200)).isoformat(),
                "estimated": True,
                "future": True,
                "past": False,
            }
        ],
        "past_events": [
            {
                "source": cc.SOURCE_OPENFDA,
                "external_id": "NDA020776:ORIG:1",
                "label": "Aprobación FDA: DAYPRO",
                "date": (TODAY - timedelta(days=20)).isoformat(),
                "past": True,
                "future": False,
            }
        ],
        "sources": {
            cc.SOURCE_CLINICALTRIALS: "ok",
            cc.SOURCE_OPENFDA: "ok",
            cc.SOURCE_SEC_8K: "skipped",
        },
        "errors": [],
    }


def test_confirm_updates_only_tenant2_healthcare_theses_and_leaves_portfolio(script_module):
    engine, ids = _world()
    try:
        session = Session(engine, expire_on_commit=False)
        session.info["tenant_id"] = ids["t2"]
        result = script_module.run(
            session,
            tenant_id=ids["t2"],
            confirm=True,
            today=TODAY,
            collector=_fake_collector,
        )
        session.close()

        assert result["dry_run"] is False
        assert [row["ticker"] for row in result["companies"]] == ["BIO"]

        verify = Session(engine, expire_on_commit=False)
        try:
            verify.info["tenant_id"] = ids["t2"]
            health_theses = verify.scalars(
                select(ThesisVersion)
                .where(ThesisVersion.company_id == ids["health"])
                .order_by(ThesisVersion.version)
            ).all()
            assert len(health_theses) == 2
            for thesis in health_theses:
                sources = [item["source"] for item in thesis.catalysts]
                assert "clinicaltrials_gov" in sources
                assert "earnings_calendar" in sources or thesis.status == "final"
                assert all(item.get("past") is not True for item in thesis.catalysts)

            non_health = verify.scalar(
                select(ThesisVersion).where(ThesisVersion.company_id == ids["other"])
            )
            assert non_health.catalysts == []

            position = verify.get(Position, ids["position"])
            watch = verify.get(WatchItem, ids["watch"])
            assert position.quantity == Decimal("10")
            assert watch.symbol == "BIO"
        finally:
            verify.close()

        other_tenant = Session(engine, expire_on_commit=False)
        try:
            other_tenant.info["tenant_id"] = ids["t1"]
            thesis = other_tenant.scalar(
                select(ThesisVersion).where(ThesisVersion.tenant_id == ids["t1"])
            )
            assert thesis.catalysts[0]["external_id"] == "NCT_OTRO_TENANT"
        finally:
            other_tenant.close()
    finally:
        engine.dispose()


def test_dry_run_does_not_write(script_module):
    engine, ids = _world()
    try:
        session = Session(engine, expire_on_commit=False)
        session.info["tenant_id"] = ids["t2"]
        before = session.scalar(
            select(ThesisVersion).where(
                ThesisVersion.company_id == ids["health"],
                ThesisVersion.status == "published",
            )
        ).catalysts
        result = script_module.run(
            session,
            tenant_id=ids["t2"],
            confirm=False,
            today=TODAY,
            collector=_fake_collector,
        )
        session.close()

        assert result["dry_run"] is True
        verify = Session(engine, expire_on_commit=False)
        try:
            verify.info["tenant_id"] = ids["t2"]
            after = verify.scalar(
                select(ThesisVersion).where(
                    ThesisVersion.company_id == ids["health"],
                    ThesisVersion.status == "published",
                )
            ).catalysts
        finally:
            verify.close()
        assert after == before
    finally:
        engine.dispose()


def test_clinical_source_error_keeps_existing_trials(script_module):
    engine, ids = _world()
    try:
        session = Session(engine, expire_on_commit=False)
        session.info["tenant_id"] = ids["t2"]
        # Deja un ensayo clínico previo en la tesis final.
        thesis = session.scalar(
            select(ThesisVersion).where(
                ThesisVersion.company_id == ids["health"],
                ThesisVersion.status == "final",
            )
        )
        thesis.catalysts = [
            {
                "source": cc.SOURCE_CLINICALTRIALS,
                "external_id": "NCT_EXISTENTE",
                "date": "2027-01-01",
                "label": "Ensayo ya guardado",
            }
        ]
        session.commit()

        def failing_collector(*_args, **_kwargs) -> dict:
            return {
                "future_catalysts": [],
                "past_events": [],
                "sources": {
                    cc.SOURCE_CLINICALTRIALS: "error",
                    cc.SOURCE_OPENFDA: "ok",
                    cc.SOURCE_SEC_8K: "skipped",
                },
                "errors": [{"source": cc.SOURCE_CLINICALTRIALS, "error": "timeout"}],
            }

        script_module.run(
            session,
            tenant_id=ids["t2"],
            confirm=True,
            today=TODAY,
            collector=failing_collector,
        )
        session.close()

        verify = Session(engine, expire_on_commit=False)
        try:
            verify.info["tenant_id"] = ids["t2"]
            after = verify.scalar(
                select(ThesisVersion).where(
                    ThesisVersion.company_id == ids["health"],
                    ThesisVersion.status == "final",
                )
            ).catalysts
        finally:
            verify.close()
        assert [item["external_id"] for item in after] == ["NCT_EXISTENTE"]
    finally:
        engine.dispose()


def test_dry_run_never_mutates_thesis_objects_in_session(script_module):
    # El mutante que escribe sin --confirm no llega a la base porque el commit
    # sigue protegido; la escritura en memoria ya es un incumplimiento del
    # contrato dry-run y aqui queda fijado.
    engine, ids = _world()
    try:
        session = Session(engine, expire_on_commit=False)
        session.info["tenant_id"] = ids["t2"]
        theses = session.scalars(
            select(ThesisVersion).where(ThesisVersion.company_id == ids["health"])
        ).all()
        before = {thesis.id: list(thesis.catalysts) for thesis in theses}
        script_module.run(
            session,
            tenant_id=ids["t2"],
            confirm=False,
            today=TODAY,
            collector=_fake_collector,
        )
        for thesis in theses:
            assert thesis.catalysts == before[thesis.id]
        session.close()
    finally:
        engine.dispose()


def test_dry_run_never_commits(script_module, monkeypatch):
    engine, ids = _world()
    try:
        session = Session(engine, expire_on_commit=False)
        session.info["tenant_id"] = ids["t2"]
        calls = []
        original_commit = session.commit

        def spy_commit():
            calls.append(1)
            return original_commit()

        monkeypatch.setattr(session, "commit", spy_commit)
        script_module.run(
            session,
            tenant_id=ids["t2"],
            confirm=False,
            today=TODAY,
            collector=_fake_collector,
        )
        assert calls == []
        session.close()
    finally:
        engine.dispose()


def test_foreign_tenant_thesis_is_never_latest_even_with_a_higher_version(script_module):
    # Sin el filtro explicito de tenant, la tesis publicada de otro tenant con
    # version mas alta ganaria el «ultimo por empresa y estado». El listener
    # global se quita para probar el filtro del script, no el del ORM.
    from sqlalchemy import event

    from app.core.database import _scope_tenant_queries

    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        engine, ids = _world()
        try:
            setup = Session(engine)
            foreign_newer = _thesis(
                ids["t1"],
                ids["health"],
                9,
                "published",
                [{"source": "earnings_calendar", "label": "Otro tenant", "date": "2026-07-01"}],
            )
            setup.add(foreign_newer)
            setup.commit()
            foreign_id = foreign_newer.id
            setup.close()

            session = Session(engine, expire_on_commit=False)
            result = script_module.run(
                session,
                tenant_id=ids["t2"],
                confirm=True,
                today=TODAY,
                collector=_fake_collector,
            )
            session.close()

            thesis_ids = {
                row["thesis_id"] for company in result["companies"] for row in company["theses"]
            }
            assert foreign_id not in thesis_ids

            verify = Session(engine, expire_on_commit=False)
            try:
                foreign = verify.get(ThesisVersion, foreign_id)
                assert [item["source"] for item in foreign.catalysts] == ["earnings_calendar"]
            finally:
                verify.close()
        finally:
            engine.dispose()
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)
