"""Catalysts trazables en ThesisService y selección no obsoleta en bulk_approve_theses.py."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Document, Position, Tenant, ThesisVersion, WatchItem
from app.models.entities import Base, DividendRecord, EarningsDate
from app.services.thesis_service import ThesisService

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bulk_approve_theses.py"


@pytest.fixture
def bulk_module():
    spec = importlib.util.spec_from_file_location("bulk_approve_catalysts_test", SCRIPT)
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


def _fresh_db() -> tuple[Session, int, Company, Company]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    t1 = Tenant(external_id="t1", name="Main")
    db.add(t1)
    db.flush()
    db.info["tenant_id"] = t1.id
    held = Company(
        ticker="HELD",
        name="Held Robotics Inc",
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Robotics",
        company_type="mature",
        valuation_model="dcf",
        ir_url="https://ir.heldrobotics.example/investors",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    stale_co = Company(
        ticker="STALE",
        name="Stale Co",
        exchange="NYSE",
        currency="USD",
        sector="Tech",
        industry="Software",
        company_type="mature",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add_all([held, stale_co])
    db.flush()
    return db, t1.id, held, stale_co


def test_thesis_service_catalysts_uses_real_earnings_dividend_and_official(explicit_scope_only):
    db, tenant_id, held, stale_co = _fresh_db()
    try:
        today = date.today()
        db.add_all(
            [
                # Pasada -> se ignora
                EarningsDate(
                    ticker="HELD",
                    event_date=today - timedelta(days=30),
                    source="yahoo",
                    source_label="Yahoo",
                ),
                # Futura real -> entra
                EarningsDate(
                    ticker="HELD",
                    event_date=today + timedelta(days=20),
                    session="AMC",
                    fiscal_label="Q4 2026",
                    source="yahoo",
                    source_label="Yahoo",
                ),
                DividendRecord(
                    tenant_id=tenant_id,
                    company_id=held.id,
                    ex_date=today + timedelta(days=35),
                    amount=Decimal("0.45"),
                    currency="USD",
                    source="yfinance",
                ),
                Document(
                    tenant_id=tenant_id,
                    company_id=held.id,
                    title="Held Robotics signs US$200 million launch agreement",
                    source_type="press_release",
                    source_url="https://ir.heldrobotics.example/news/launch-agreement",
                    published_at=datetime.now(UTC) - timedelta(days=5),
                    metadata_={"official": "ir"},
                ),
            ]
        )
        from app.models import DocumentChunk

        db.flush()
        doc = db.query(Document).filter_by(company_id=held.id).one()
        db.add(
            DocumentChunk(
                tenant_id=tenant_id,
                document_id=doc.id,
                chunk_index=0,
                text="Held Robotics Inc signed a definitive commercial agreement worth US$200 million.",
            )
        )
        db.commit()

        svc = ThesisService()
        cats = svc._catalysts({}, db=db, company=held)
        sources = {c["source"] for c in cats}
        assert "earnings_calendar" in sources
        assert "dividend_calendar" in sources
        assert "official_catalyst" in sources
        assert len(cats) <= 5

        # Empresa sin ningún evento ni documento -> lista vacía (nunca inventa fechas)
        assert svc._catalysts({}, db=db, company=stale_co) == []
    finally:
        db.close()


def test_catalysts_infer_sec_filing_cadence_only_when_no_real_date(explicit_scope_only):
    db, tenant_id, _held, stale_co = _fresh_db()
    try:
        today = date.today()
        now = datetime.now(UTC)
        for days in (270, 180, 90):
            db.add(
                Document(
                    tenant_id=tenant_id,
                    company_id=stale_co.id,
                    title=f"10-Q presentado ante la SEC el {(today - timedelta(days=days)).isoformat()}",
                    source_type="SEC",
                    source_url="https://www.sec.gov/Archives/example",
                    published_at=now - timedelta(days=days),
                    metadata_={},
                )
            )
        db.commit()
        cats = ThesisService()._catalysts({}, db=db, company=stale_co)
        assert len(cats) == 1
        assert cats[0]["source"] == "sec_filing_cadence"
        assert cats[0]["estimated"] is True
        assert date.fromisoformat(cats[0]["date"]) > today
    finally:
        db.close()


def test_catalysts_infer_from_public_sec_docs_of_another_tenant(explicit_scope_only):
    db, _tenant_id, _held, stale_co = _fresh_db()
    try:
        other = Tenant(external_id="t2", name="Other")
        db.add(other)
        db.flush()
        original_tenant = db.info.get("tenant_id")
        db.info["tenant_id"] = other.id
        today = date.today()
        for days in (270, 180, 90):
            db.add(
                Document(
                    tenant_id=other.id,
                    company_id=stale_co.id,
                    title=f"10-Q presentado ante la SEC el {(today - timedelta(days=days)).isoformat()}",
                    source_type="SEC",
                    source_url="https://www.sec.gov/Archives/example",
                    published_at=datetime.now(UTC) - timedelta(days=days),
                    metadata_={},
                )
            )
        db.commit()
        db.info["tenant_id"] = original_tenant
        cats = ThesisService()._catalysts({}, db=db, company=stale_co)
        assert cats[0]["source"] == "sec_filing_cadence"
    finally:
        db.close()


def test_catalysts_use_announced_ir_date_without_inventing(explicit_scope_only):
    db, tenant_id, _held, stale_co = _fresh_db()
    try:
        event = date.today() + timedelta(days=30)
        db.add(
            Document(
                tenant_id=tenant_id,
                company_id=stale_co.id,
                title=f"Stale Co to Announce Results on {event.strftime('%B %d, %Y')}",
                source_type="IR",
                source_url="https://ir.stale.example/results",
                published_at=datetime.now(UTC),
                metadata_={},
            )
        )
        db.commit()
        cats = ThesisService()._catalysts({}, db=db, company=stale_co)
        assert cats[0]["source"] == "ir_announcement"
        assert cats[0]["date"] == event.isoformat()
        assert not cats[0].get("estimated")
    finally:
        db.close()


def test_filing_cadence_uses_quarterly_window_not_annual_gap():
    assert ThesisService._filing_cadence_next(
        [date(2026, 2, 26), date(2026, 11, 5)], date(2026, 12, 2)
    ) == date(2027, 2, 3)


def test_cadence_next_never_returns_past_or_single_date():
    assert ThesisService._cadence_next([date(2026, 1, 1)], date(2026, 12, 2)) is None
    assert ThesisService._cadence_next(
        [date(2026, 1, 1), date(2026, 4, 1), date(2026, 7, 1)], date(2026, 12, 2)
    ) > date(2026, 12, 2)


def test_bulk_approve_skips_stale_final_prioritizes_holdings_and_backfills_catalysts(
    bulk_module, monkeypatch, capsys, explicit_scope_only
):
    db, tenant_id, held, stale_co = _fresh_db()
    try:
        today = date.today()
        other = Company(
            ticker="AAA",
            name="Alpha Other",
            exchange="NASDAQ",
            currency="USD",
            sector="Tech",
            industry="Software",
            company_type="mature",
            valuation_model="dcf",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
        db.add(other)
        db.flush()
        db.add(
            Position(
                tenant_id=tenant_id,
                company_id=held.id,
                quantity=Decimal("10"),
                average_cost=Decimal("50"),
                currency="USD",
            )
        )
        db.add(WatchItem(tenant_id=tenant_id, company="AAA", symbol="AAA"))
        # HELD tiene v1 final y es su última versión -> elegible
        # STALE tuvo v1 final pero luego v2 draft -> NO debe proponerse ni fallar como stale
        # AAA tiene v1 final -> elegible pero HELD en Position va primero o igual de relevante
        db.add_all(
            [
                ThesisVersion(
                    tenant_id=tenant_id,
                    company_id=other.id,
                    version=1,
                    status="final",
                    thesis_markdown="# A",
                    executive_summary="A",
                    margin_of_safety=Decimal("0.25"),
                ),
                ThesisVersion(
                    tenant_id=tenant_id,
                    company_id=held.id,
                    version=1,
                    status="final",
                    thesis_markdown="# H",
                    executive_summary="H",
                    margin_of_safety=Decimal("0.30"),
                ),
                ThesisVersion(
                    tenant_id=tenant_id,
                    company_id=stale_co.id,
                    version=1,
                    status="final",
                    thesis_markdown="# S1",
                    executive_summary="S1",
                    margin_of_safety=Decimal("0.20"),
                ),
                ThesisVersion(
                    tenant_id=tenant_id,
                    company_id=stale_co.id,
                    version=2,
                    status="draft",
                    thesis_markdown="# S2",
                    executive_summary="S2",
                ),
                EarningsDate(
                    ticker="HELD",
                    event_date=today + timedelta(days=14),
                    source="yahoo",
                    source_label="Yahoo",
                ),
            ]
        )
        db.commit()

        approved_ids: list[int] = []
        monkeypatch.setattr(
            bulk_module,
            "apply_approval_decision",
            lambda _db, tid, _dec, *, via: approved_ids.append(tid),
        )
        monkeypatch.setattr(bulk_module, "SessionLocal", lambda: db)
        # Evitar db.close() sobre la sesión compartida del test
        monkeypatch.setattr(db, "close", lambda: None)

        monkeypatch.setattr(
            sys,
            "argv",
            [
                "bulk_approve_theses.py",
                "--tenant",
                str(tenant_id),
                "--prioritize-holdings",
                "--backfill-catalysts",
            ],
        )
        bulk_module.main()
        dry = json.loads(capsys.readouterr().out)
        assert [i["ticker"] for i in dry["items"]] == ["AAA", "HELD"]
        assert [s["ticker"] for s in dry["skipped_newer_version"]] == ["STALE"]
        assert dry["catalysts_backfill"]["candidates"] == 1
        assert approved_ids == []

        # Con --confirm persiste catalizadores reales para HELD
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "bulk_approve_theses.py",
                "--tenant",
                str(tenant_id),
                "--prioritize-holdings",
                "--backfill-catalysts",
                "--confirm",
            ],
        )
        bulk_module.main()
        applied = json.loads(capsys.readouterr().out)
        assert applied["approved"] == ["AAA", "HELD"]
        assert applied["catalysts_backfill"]["updated"] == ["HELD"]
        held_tv = db.query(ThesisVersion).filter_by(company_id=held.id, version=1).one()
        assert held_tv.catalysts and held_tv.catalysts[0]["source"] == "earnings_calendar"
    finally:
        db.bind.dispose()


def test_bulk_approve_dry_run_reports_guard_failures_without_writing(
    bulk_module, monkeypatch, capsys, explicit_scope_only
):
    db, tenant_id, held, stale_co = _fresh_db()
    try:
        db.add_all(
            [
                ThesisVersion(
                    tenant_id=tenant_id, company_id=held.id, version=1, status="final",
                    thesis_markdown="# H", executive_summary="H", margin_of_safety=Decimal("0.30"),
                ),
                ThesisVersion(
                    tenant_id=tenant_id, company_id=stale_co.id, version=1, status="final",
                    thesis_markdown="# S", executive_summary="S", margin_of_safety=Decimal("0.20"),
                    valuation_basis={"inferred_inputs_used": ["wacc"]},
                ),
            ]
        )
        db.commit()
        monkeypatch.setattr(bulk_module, "SessionLocal", lambda: db)
        monkeypatch.setattr(db, "close", lambda: None)
        monkeypatch.setattr(sys, "argv", ["bulk_approve_theses.py", "--tenant", str(tenant_id)])
        bulk_module.main()
        out = json.loads(capsys.readouterr().out)
        assert out["dry_run"] is True and out["candidates"] == 2
        gc = out["guard_check"]
        assert gc["would_approve"] == ["HELD"] and gc["would_approve_count"] == 1
        assert [f["ticker"] for f in gc["would_fail"]] == ["STALE"]
        assert "inputs inferidos" in gc["would_fail"][0]["reason"]
        # Solo lectura: ninguna tesis cambio de estado.
        assert {t.status for t in db.query(ThesisVersion).all()} == {"final"}
    finally:
        db.bind.dispose()
