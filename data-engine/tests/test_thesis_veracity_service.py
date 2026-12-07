"""B1 (Tracking Alpha, 7-dic-2026): agregado «0 datos inventados publicados».

Cuenta solo la ultima version PUBLICADA de cada empresa con su ultima
auditoria; una publicada sin auditoria se cuenta aparte, nunca como limpia.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import sources as sources_module
from app.core.database import get_db
from app.models.entities import Base, Company, SourceAudit, Tenant, ThesisVersion
from app.services.thesis_veracity_service import published_veracity_summary


def _db_with_rows():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.add(Tenant(id=2, external_id="t2"))
    companies = {}
    for ticker in ("AAA", "BBB", "CCC", "DDD", "EEE"):
        company = Company(
            ticker=ticker,
            name=ticker,
            exchange="NASDAQ",
            currency="USD",
            company_type="holding",
            valuation_model="unassigned",
        )
        db.add(company)
        db.flush()
        companies[ticker] = company

    def version(ticker, n, status):
        thesis = ThesisVersion(
            tenant_id=1,
            company_id=companies[ticker].id,
            version=n,
            status=status,
            thesis_markdown="x",
            executive_summary="x",
        )
        db.add(thesis)
        db.flush()
        return thesis

    # AAA: v1 publicada con 1 unsupported; v2 publicada limpia (cuenta la v2).
    old = version("AAA", 1, "published")
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=old.id,
            passed=False,
            source_coverage_score=50,
            unsupported_claims=["claim viejo"],
            weak_claims=[],
            data_conflicts=[],
            required_fixes=[],
        )
    )
    new = version("AAA", 2, "published")
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=new.id,
            passed=True,
            source_coverage_score=80,
            unsupported_claims=[],
            weak_claims=["w1", "w2"],
            data_conflicts=[],
            required_fixes=[],
        )
    )
    # BBB: publicada SIN auditoria -> unaudited, nunca cuenta como limpia.
    version("BBB", 1, "published")
    # CCC: solo borrador -> fuera del agregado.
    version("CCC", 1, "draft")
    # DDD: publicada con unsupported y auditoria vieja + nueva (cuenta la nueva).
    ddd = version("DDD", 1, "published")
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=ddd.id,
            passed=True,
            source_coverage_score=10,
            unsupported_claims=["viejo1", "viejo2"],
            weak_claims=[],
            data_conflicts=[],
            required_fixes=[],
        )
    )
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=ddd.id,
            passed=False,
            source_coverage_score=61,
            unsupported_claims=["u1"],
            weak_claims=["w3"],
            data_conflicts=[],
            required_fixes=[],
        )
    )
    # EEE: publicada auditada con unsupported (cobertura 40 para media no trivial).
    eee = version("EEE", 1, "published")
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=eee.id,
            passed=False,
            source_coverage_score=40,
            unsupported_claims=["x"],
            weak_claims=[],
            data_conflicts=[],
            required_fixes=[],
        )
    )
    # Tenant 2: publicada con auditoria sucia; NUNCA puede contaminar al tenant 1.
    t2 = ThesisVersion(
        tenant_id=2,
        company_id=companies["AAA"].id,
        version=9,
        status="published",
        thesis_markdown="x",
        executive_summary="x",
    )
    db.add(t2)
    db.flush()
    db.add(
        SourceAudit(
            tenant_id=2,
            thesis_version_id=t2.id,
            passed=False,
            source_coverage_score=5,
            unsupported_claims=["a1", "a2", "a3", "a4", "a5"],
            weak_claims=["z"],
            data_conflicts=[],
            required_fixes=[],
        )
    )
    db.commit()
    return engine, db


def test_summary_counts_latest_published_with_latest_audit():
    engine, db = _db_with_rows()
    db.info["tenant_id"] = 1
    summary = published_veracity_summary(db)
    assert summary["published_theses"] == 4  # AAA, BBB, DDD, EEE (CCC es borrador)
    assert summary["audited_theses"] == 3  # AAA, DDD, EEE
    assert summary["unaudited_theses"] == 1  # BBB
    assert summary["theses_zero_unsupported"] == 1  # solo AAA v2
    assert summary["unsupported_claims_total"] == 2  # DDD (u1) + EEE (x); la vieja de DDD no
    assert summary["weak_claims_total"] == 3  # w1, w2, w3
    assert summary["coverage_mean"] == 60.3  # (80 + 61 + 40) / 3 = 60.33...
    assert "+00:00" in summary["as_of"]  # timestamp con tz, no naive
    engine.dispose()


def test_summary_empty_when_nothing_published():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.commit()
    db.info["tenant_id"] = 1
    summary = published_veracity_summary(db)
    assert summary == {
        "published_theses": 0,
        "audited_theses": 0,
        "unaudited_theses": 0,
        "theses_zero_unsupported": 0,
        "unsupported_claims_total": 0,
        "weak_claims_total": 0,
        "coverage_mean": None,
        "as_of": summary["as_of"],
    }
    assert "+00:00" in summary["as_of"]
    engine.dispose()


def test_summary_coverage_none_when_no_audit():
    """Publicadas sin auditoria: la media de cobertura es None, no una division
    por cero ni un cero inventado."""
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    company = Company(
        ticker="ZZZ",
        name="ZZZ",
        exchange="NASDAQ",
        currency="USD",
        company_type="holding",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    db.add(
        ThesisVersion(
            tenant_id=1,
            company_id=company.id,
            version=1,
            status="published",
            thesis_markdown="x",
            executive_summary="x",
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    summary = published_veracity_summary(db)
    assert summary["published_theses"] == 1
    assert summary["audited_theses"] == 0
    assert summary["coverage_mean"] is None
    engine.dispose()


def test_veracity_summary_route():
    engine, db = _db_with_rows()
    db.info["tenant_id"] = 1
    app = FastAPI()
    app.include_router(sources_module.router, prefix="/api/sources")
    app.dependency_overrides[get_db] = lambda: db
    payload = TestClient(app).get("/api/sources/veracity-summary").json()
    assert payload["published_theses"] == 4
    assert payload["theses_zero_unsupported"] == 1
    assert payload["unaudited_theses"] == 1
    engine.dispose()


def test_summary_fails_closed_without_tenant_in_production(monkeypatch):
    """Sin contexto de tenant y con produccion activa, el agregado levanta en
    vez de mezclar tenants (medido sin el filtro: unsupported 7 vs 2,
    coverage 35,3 vs 60,3 - el agregado mezclado era mentira)."""
    from types import SimpleNamespace

    monkeypatch.setattr(
        "app.core.tenancy.get_settings",
        lambda: SimpleNamespace(research_auth_required=False, is_production=True),
    )
    engine, db = _db_with_rows()
    assert "tenant_id" not in db.info
    with pytest.raises(RuntimeError, match="Tenant context is required"):
        published_veracity_summary(db)
    engine.dispose()


def test_summary_audit_tiebreak_uses_highest_id_on_same_created_at():
    """Dos auditorias con EL MISMO created_at para la ultima publicada: gana
    la de id mayor (desempate determinista desc(created_at), desc(id))."""
    from datetime import UTC, datetime

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    company = Company(
        ticker="AAA",
        name="AAA",
        exchange="NASDAQ",
        currency="USD",
        company_type="holding",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        tenant_id=1,
        company_id=company.id,
        version=1,
        status="published",
        thesis_markdown="x",
        executive_summary="x",
    )
    db.add(thesis)
    db.flush()
    stamp = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=thesis.id,
            passed=True,
            source_coverage_score=50,
            unsupported_claims=["vieja"],
            weak_claims=[],
            data_conflicts=[],
            required_fixes=[],
            created_at=stamp,
        )
    )
    db.add(
        SourceAudit(
            tenant_id=1,
            thesis_version_id=thesis.id,
            passed=True,
            source_coverage_score=90,
            unsupported_claims=[],
            weak_claims=[],
            data_conflicts=[],
            required_fixes=[],
            created_at=stamp,
        )
    )
    db.commit()
    db.info["tenant_id"] = 1
    summary = published_veracity_summary(db)
    assert summary["theses_zero_unsupported"] == 1  # gana la de id mayor (limpia)
    assert summary["unsupported_claims_total"] == 0
    assert summary["coverage_mean"] == 90.0
    engine.dispose()
