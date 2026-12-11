"""scripts/missing_theses_report.py: lista exacta de posiciones sin tesis.

Se prueba con SQLite y dobles simples, como
tests/test_blocked_theses_report_script.py. El objetivo es que la lista no se
invente: los conteos salen de `tenant_coverage` y cada empresa sin tesis
declara su ultima version (o que no tiene ninguna) y su causa.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import _scope_tenant_queries
from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base, Position, WatchItem

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    # mutmut exige importar el script por su ruta de paquete (scripts.missing_theses_report)
    sys.path.insert(0, str(ROOT))

from scripts import missing_theses_report  # noqa: E402


@pytest.fixture
def script():
    return missing_theses_report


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
        setup.add(Tenant(id=3, external_id="t3", name="t3"))
        companies = {}
        for ticker in ("PUB", "NONE", "DRAFT", "WATCH", "BOTH", "OTHER", "ZERO"):
            company = Company(
                ticker=ticker,
                name=f"{ticker} Inc",
                exchange="NASDAQ",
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
            companies[ticker] = company.id
        # Cartera del tenant 2: PUB, NONE, DRAFT, BOTH, OTHER y ZERO.
        for ticker, quantity in (
            ("PUB", 10),
            ("NONE", 5),
            ("DRAFT", 8),
            ("BOTH", 3),
            ("OTHER", 2),
            ("ZERO", 0),
        ):
            setup.add(Position(tenant_id=2, company_id=companies[ticker], quantity=quantity))
        # Watchlist del tenant 2: WATCH (solo watchlist) y BOTH (en ambas).
        # GHOST no tiene fila en companies: no es una empresa y se ignora.
        setup.add(WatchItem(tenant_id=2, symbol="WATCH"))
        setup.add(WatchItem(tenant_id=2, symbol="both"))
        setup.add(WatchItem(tenant_id=2, symbol="GHOST"))
        setup.commit()
        ids = dict(companies)
    yield script, engine, ids
    engine.dispose()


def _add_thesis(engine, ids, ticker, version, status, rating, basis, tenant_id=2):
    with Session(engine) as db:
        db.add(
            ThesisVersion(
                tenant_id=tenant_id,
                company_id=ids[ticker],
                version=version,
                status=status,
                rating=rating,
                thesis_markdown="# t",
                executive_summary="s",
                valuation_basis=basis,
            )
        )
        db.commit()


def _report(world):
    script, engine, _ids = world
    with Session(engine) as db:
        return script.build_report(db, tenant_id=2)


def test_counts_cover_only_published_and_missing_lists_the_rest(world):
    _add_thesis(world[1], world[2], "PUB", 1, "published", "attractive", {})
    _add_thesis(world[1], world[2], "DRAFT", 1, "draft", "blocked", {})
    _add_thesis(world[1], world[2], "BOTH", 1, "draft", "blocked", {})
    _add_thesis(world[1], world[2], "OTHER", 1, "published", "attractive", {}, tenant_id=3)
    report = _report(world)
    # En cartera o watchlist: PUB, NONE, DRAFT, WATCH, BOTH, OTHER = 6.
    # ZERO tiene quantity 0 y GHOST no es una empresa: no cuentan.
    assert report["coverage"]["holdings_total"] == 6
    assert report["coverage"]["holdings_with_published_thesis"] == 1
    assert report["coverage"]["coverage_pct"] == pytest.approx(16.7)
    assert report["total_missing"] == 5
    assert report["filtered_missing"] == 5
    assert report["covered_tickers"] == ["PUB"]
    assert {item["ticker"] for item in report["items"]} == {
        "NONE",
        "DRAFT",
        "WATCH",
        "BOTH",
        "OTHER",
    }


def test_company_in_both_counts_once_and_watchlist_counts(world):
    _add_thesis(world[1], world[2], "PUB", 1, "published", "attractive", {})
    report = _report(world)
    assert report["coverage"]["holdings_total"] == 6
    by_ticker = {item["ticker"]: item for item in report["items"]}
    assert by_ticker["BOTH"]["source"] == "cartera+watchlist"
    assert by_ticker["WATCH"]["source"] == "watchlist"
    assert by_ticker["NONE"]["source"] == "cartera"


def test_no_thesis_declares_no_versions_and_points_to_generation(world):
    report = _report(world)
    item = next(row for row in report["items"] if row["ticker"] == "NONE")
    assert item["thesis_id"] is None
    assert item["version"] is None
    assert item["status"] is None
    assert item["causes"] == ["sin tesis generada (sin versiones en el tenant)"]
    assert any("/api/thesis/generate" in action for action in item["actions"])
    # Las 6 elegibles carecen de tesis: NONE, PUB, DRAFT, WATCH, BOTH, OTHER.
    assert report["total_missing"] == 6
    assert report["by_status"]["sin_tesis"] == 6


def test_draft_cause_comes_from_valuation_basis_not_invented(world):
    _add_thesis(
        world[1],
        world[2],
        "DRAFT",
        1,
        "insufficient_data",
        "insufficient_data",
        {"insufficient_signature": {"missing_inputs": ["tangible_book_value"]}},
    )
    report = _report(world)
    item = next(row for row in report["items"] if row["ticker"] == "DRAFT")
    assert item["status"] == "insufficient_data"
    assert "falta tangible_book_value" in item["causes"]
    assert any("derivar book/tangible book" in action for action in item["actions"])


def test_old_published_still_covers_when_latest_is_draft(world):
    # Una v1 publicada y una v2 en draft: la empresa SIGUE cubierta, porque
    # la cobertura cuenta «existe una published en el tenant» (README 3.1),
    # igual que `tenant_coverage`. La v2 es trabajo en curso, no un hueco.
    _add_thesis(world[1], world[2], "NONE", 1, "published", "attractive", {})
    _add_thesis(world[1], world[2], "NONE", 2, "draft", "blocked", {})
    report = _report(world)
    assert report["coverage"]["holdings_with_published_thesis"] == 1
    assert report["covered_tickers"] == ["NONE"]
    assert "NONE" not in {item["ticker"] for item in report["items"]}


def test_other_tenant_thesis_does_not_cover(world):
    _add_thesis(world[1], world[2], "OTHER", 1, "published", "attractive", {}, tenant_id=3)
    report = _report(world)
    assert report["coverage"]["holdings_with_published_thesis"] == 0
    assert "OTHER" in {item["ticker"] for item in report["items"]}


def test_tickers_and_limit_filters(world):
    _add_thesis(world[1], world[2], "PUB", 1, "published", "attractive", {})
    script, engine, _ids = world
    with Session(engine) as db:
        filtered = script.build_report(db, tenant_id=2, tickers={"NONE", "DRAFT"})
        assert {item["ticker"] for item in filtered["items"]} == {"NONE", "DRAFT"}
        # El filtro acota el subtotal y las filas, nunca el hueco global.
        assert filtered["filtered_missing"] == 2
        assert filtered["total_missing"] == 5
        limited = script.build_report(db, tenant_id=2, limit=2)
        assert len(limited["items"]) == 2
        # El limite trunca las filas mostradas; los totales no cambian.
        assert limited["total_missing"] == 5
        assert limited["filtered_missing"] == 5

def test_final_pending_thesis_points_to_approval_not_regeneration(world):
    # Una tesis final ya paso la evaluacion: falta solo revisarla y
    # aprobarla. Pedir revisar el trace o regenerar seria un paso equivocado.
    _add_thesis(world[1], world[2], "DRAFT", 1, "final", "attractive", {})
    report = _report(world)
    item = next(row for row in report["items"] if row["ticker"] == "DRAFT")
    assert item["status"] == "final"
    assert item["causes"] == ["tesis final pendiente de revisión y aprobación manual"]
    assert any("approve" in action for action in item["actions"])
    # La aprobacion es manual y condicionada, nunca automatica.
    assert any("manual" in action for action in item["actions"])
    assert not any("trace" in action.lower() for action in item["actions"])
    # 5 sin tesis (NONE, PUB, WATCH, BOTH, OTHER) + 1 final pendiente (DRAFT).
    assert report["total_missing"] == 6
    assert report["by_cause"] == {
        "tesis final pendiente de revisión y aprobación manual": 1,
        "sin tesis generada (sin versiones en el tenant)": 5,
    }
