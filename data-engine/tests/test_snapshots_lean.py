"""GET /api/companies/snapshots/lean: clasificar sin pagar counts/health/cambios."""

from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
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
