"""GET /api/companies/snapshots/lean: clasificar sin pagar counts/health/cambios."""

from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.api.routes import companies as routes
from app.models.entities import (
    Base,
    Claim,
    Company,
    Document,
    FinancialFact,
    FundamentalModelVersion,
    ThesisChange,
    ThesisVersion,
    ValuationModel,
)
from app.schemas.api import CompanySnapshotLeanOut
from app.services.company_snapshot_service import CompanySnapshotService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str, *, full: bool = True) -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Co", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    if full:
        db.add(Document(company_id=company.id, title="10-K", source_type="sec"))
        db.add(FinancialFact(company_id=company.id, metric="revenue", value=Decimal("100"), period="FY2025"))
        db.add(Claim(company_id=company.id, statement="crece", status="verified"))
        db.add(ThesisVersion(company_id=company.id, version=1, status="published",
                             thesis_markdown="# T", executive_summary="r", rating="attractive"))
        db.add(FundamentalModelVersion(
            company_id=company.id, version=1, engine_version="e1", algorithm_version="a1",
            framework_key="growth", horizon_years=5, status="ok",
            input_fingerprint=f"f{company.id}", forecast_fingerprint=f"ff{company.id}",
            market_snapshot_fingerprint=f"mf{company.id}", valuation_snapshot_fingerprint=f"vf{company.id}",
        ))
        db.add(ValuationModel(company_id=company.id, model_type="dcf", version=1, status="final"))
        db.add(ThesisChange(company_id=company.id, summary="cambio"))
        db.commit()
    return company


def test_lean_equals_full_for_classification_fields(db):
    companies = [_company(db, "AAA"), _company(db, "BBB"), _company(db, "CCC", full=False)]
    service = CompanySnapshotService()
    full = service.build_many(db, companies)
    lean = service.build_lean_many(db, companies)
    assert set(lean) == set(full) == {c.id for c in companies}
    for cid, item in lean.items():
        assert set(item) == {"latest_thesis", "valuation_summary", "model_summary"}
        assert item["latest_thesis"] == full[cid].latest_thesis
        assert item["valuation_summary"] == full[cid].valuation_summary
        assert item["model_summary"] == full[cid].model_summary


def test_lean_empty_input_returns_empty(db):
    assert CompanySnapshotService().build_lean_many(db, []) == {}


def test_lean_does_not_query_counts_or_changes(db):
    companies = [_company(db, f"T{i}") for i in range(5)]
    statements: list[str] = []
    event.listen(db.get_bind(), "before_cursor_execute",
                 lambda conn, cur, st, p, ctx, many: statements.append(st.lower()))
    CompanySnapshotService().build_lean_many(db, companies)
    joined = "\n".join(statements)
    for table in ("claims", "research_reviews", "calculated_metrics", "thesis_changes"):
        assert f"from {table}" not in joined, table
    assert "count(" not in joined
    statements.clear()
    CompanySnapshotService().build_many(db, companies)
    assert "count(" in "\n".join(statements)


def test_route_lean_response_has_no_counts_health_or_changes(db):
    _company(db, "AAA")
    out = routes.company_snapshots_lean_batch(tickers="aaa,ZZZ,AAA", db=db)
    assert out.missing == ["ZZZ"]
    payload = out.model_dump(mode="json")
    snap = payload["snapshots"]["AAA"]
    assert set(snap) == {"latest_thesis", "valuation_summary", "model_summary"}
    assert snap["latest_thesis"]["status"] == "published"
    assert "counts" not in snap and "research_health" not in snap and "recent_changes" not in snap


def test_route_lean_limits_and_releases_slot(db):
    too_many = ",".join(f"T{i}" for i in range(routes.MAX_SNAPSHOT_BATCH_TICKERS + 1))
    with pytest.raises(HTTPException) as err:
        routes.company_snapshots_lean_batch(tickers=too_many, db=db)
    assert err.value.status_code == 400
    assert routes._snapshots_inflight == 0
    routes.company_snapshots_lean_batch(tickers="AAA", db=db)
    assert routes._snapshots_inflight == 0


def test_route_lean_503_when_busy(db, monkeypatch):
    monkeypatch.setattr(routes, "_snapshots_try_enter", lambda: False)
    with pytest.raises(HTTPException) as err:
        routes.company_snapshots_lean_batch(tickers="AAA", db=db)
    assert err.value.status_code == 503
    assert err.value.headers["Retry-After"] == str(routes.SNAPSHOTS_RETRY_AFTER_SECONDS)


def test_route_lean_releases_slot_on_error(db, monkeypatch):
    def boom(self, db, companies):
        raise RuntimeError("x")
    monkeypatch.setattr(CompanySnapshotService, "build_lean_many", boom)
    _company(db, "AAA")
    with pytest.raises(RuntimeError):
        routes.company_snapshots_lean_batch(tickers="AAA", db=db)
    assert routes._snapshots_inflight == 0


def test_lean_ignores_unpersisted_companies(db):
    transient = Company(
        ticker="NEW", name="New", exchange="N", currency="USD", sector="s", industry="i",
        company_type="holding", valuation_model="unassigned",
        special_sources=[], special_risks=[], factor_tags=[],
    )
    assert CompanySnapshotService().build_lean_many(db, [transient]) == {}


OTHER_TENANT = 999
MY_TENANT = 1


@pytest.fixture
def tenant_db(db):
    """Sesion con tenant entero valido (session_tenant_id ignora los no enteros,
    y entonces la valoracion compartida no se activa)."""
    db.info["tenant_id"] = MY_TENANT
    return db


def _other_tenant_rows(db: Session, company: Company, *, thesis_status: str, vm_status: str, tag: str) -> None:
    """Filas de OTRO tenant (el insert se estampa con db.info['tenant_id'])."""
    mine = db.info["tenant_id"]
    db.info["tenant_id"] = OTHER_TENANT
    db.add(ThesisVersion(company_id=company.id, version=1, status=thesis_status,
                         thesis_markdown="# T", executive_summary=f"resumen {tag}"))
    db.add(ValuationModel(company_id=company.id, model_type="dcf", version=1, status=vm_status))
    db.commit()
    db.info["tenant_id"] = mine


def other_thesis_id(db: Session, company: Company) -> int:
    return db.execute(
        select(ThesisVersion.id)
        .where(ThesisVersion.company_id == company.id, ThesisVersion.tenant_id == OTHER_TENANT)
        .execution_options(include_all_tenants=True)
    ).scalar_one()


def _f(snapshot, name: str):
    """Campo de un snapshot full (objeto) o lean (dict)."""
    return snapshot[name] if isinstance(snapshot, dict) else getattr(snapshot, name)


def _results(db: Session, companies: list[Company]) -> dict[str, tuple]:
    service = CompanySnapshotService()
    full = service.build_many(db, companies)
    lean = service.build_lean_many(db, companies)
    return {
        "full": {c.ticker: full[c.id] for c in companies},
        "lean": {c.ticker: lean[c.id] for c in companies},
    }


def test_cross_tenant_only_published_content_crosses_in_lean_and_full(tenant_db):
    db = tenant_db
    """Cruza SOLO lo marcado published (tesis) / final (valoracion), igual en
    lean y en full. Borradores y modelos no finales de otro tenant NO cruzan."""
    shared = _company(db, "SHR", full=False)
    draft_only = _company(db, "DRF", full=False)
    _other_tenant_rows(db, shared, thesis_status="published", vm_status="final", tag="publicada-ajena")
    _other_tenant_rows(db, draft_only, thesis_status="draft", vm_status="draft", tag="borrador-ajeno")
    got = _results(db, [shared, draft_only])

    for kind in ("full", "lean"):
        shr = got[kind]["SHR"]
        assert _f(shr, "latest_thesis") is not None, kind
        assert _f(shr, "latest_thesis").status == "published" and _f(shr, "latest_thesis").shared is True, kind
        assert _f(shr, "latest_thesis").id == other_thesis_id(db, shared), kind
        assert _f(shr, "valuation_summary").status == "final", kind

        drf = got[kind]["DRF"]
        assert _f(drf, "latest_thesis") is None, kind
        assert _f(drf, "valuation_summary").status == "not_generated", kind
    dumped = [CompanySnapshotLeanOut.model_validate(item).model_dump(mode="json") for item in got["lean"].values()]
    assert "borrador-ajeno" not in str(dumped)


def test_cross_tenant_non_final_valuation_and_own_published_precedence(tenant_db):
    db = tenant_db
    both = _company(db, "OWN", full=False)
    own = ThesisVersion(company_id=both.id, version=1, status="published",
                        thesis_markdown="# T", executive_summary="resumen propia")
    db.add(own)
    db.commit()
    own_id = own.id
    _other_tenant_rows(db, both, thesis_status="published", vm_status="ok", tag="ajena")
    got = _results(db, [both])
    for kind in ("full", "lean"):
        snap = got[kind]["OWN"]
        assert _f(snap, "latest_thesis").id == own_id, kind
        assert _f(snap, "latest_thesis").shared is False, kind
        assert _f(snap, "valuation_summary").status == "not_generated", kind
