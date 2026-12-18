"""P6 cierre: tesis/evidencia en foro, listas modelo, objetivos, informe."""
import importlib.util
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.company_forum import router as forum_router
from app.api.routes.shared_lists import public_router, router
from app.core import auth, database, local_date
from app.models import (
    Company,
    FinancialGoal,
    Portfolio,
    PortfolioDailySnapshot,
    Position,
    SharedList,
    Tenant,
    ThesisVersion,
    WatchItem,
)
from app.services import company_forum as forum
from app.services import privacy_service as privacy
from tests.auth_helpers import auth_settings, bound_headers

SECRET = "p6-cierre-test-secret"  # noqa: S105 - secreto de test, no real


@pytest.fixture
def sessions(monkeypatch):
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    with eng.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    database.Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(privacy, "SessionLocal", factory)
    monkeypatch.setattr(privacy, "engine", eng)
    monkeypatch.setattr(auth, "get_settings",
                        lambda: auth_settings(strict=True, secret=SECRET))
    monkeypatch.setattr(forum.community, "get_settings",
                        lambda: SimpleNamespace(global_alert_owner_user_id="owner"))
    with factory() as db:
        nvda = Company(ticker="NVDA", name="NVIDIA", exchange="NASDAQ",
                       company_type="operating", valuation_model="standard_dcf")
        msft = Company(ticker="MSFT", name="Microsoft", exchange="NASDAQ",
                       company_type="operating", valuation_model="standard_dcf")
        db.add_all([nvda, msft])
        db.flush()
        db.add_all([
            ThesisVersion(company_id=nvda.id, version=3, status="published",
                          thesis_markdown="t", executive_summary="s"),
            ThesisVersion(company_id=nvda.id, version=4, status="draft",
                          thesis_markdown="t", executive_summary="s"),
            ThesisVersion(company_id=msft.id, version=1, status="published",
                          thesis_markdown="t", executive_summary="s"),
        ])
        db.commit()
    yield factory
    eng.dispose()


@pytest.fixture
def api(sessions):
    app = FastAPI()
    app.include_router(forum_router, prefix="/api/discussion")
    app.include_router(router, prefix="/api/community")
    app.include_router(public_router, prefix="/api/community")
    with TestClient(app) as client:
        def request(path, data=None, actor="account-a", *, alias="luz_3",
                    method=None, params=None):
            method = method or ("GET" if data is None else "POST")
            body = json.dumps(data).encode() if data is not None else b""
            headers = {}
            if actor:
                headers = bound_headers(SECRET, actor, actor, method=method,
                                        path=path, body=body)
                if alias:
                    headers["X-CavaAI-Username"] = alias
                    headers["X-CavaAI-Username-Signature"] = auth.sign_username_identity(
                        SECRET, tenant_id=actor, user_id=actor,
                        timestamp=headers["X-CavaAI-Timestamp"],
                        nonce=headers["X-CavaAI-Nonce"], username=alias)
            if data is not None:
                headers["Content-Type"] = "application/json"
            return client.request(method, path, headers=headers,
                                  content=body, params=params)
        yield request


def _thesis_id(sessions, version):
    with sessions() as db:
        return db.scalar(sa.select(ThesisVersion.id).where(
            ThesisVersion.version == version))


def test_post_linked_to_published_thesis_and_evidence(api, sessions):
    published = _thesis_id(sessions, 3)
    draft = _thesis_id(sessions, 4)
    other_company = _thesis_id(sessions, 1)
    ok = api("/api/discussion/NVDA/posts", {
        "body": "La tesis v3 infravalora el margen de centros de datos.",
        "thesis_version_id": published,
        "evidence_url": "https://www.sec.gov/Archives/edgar/data/1045810/ejemplo.htm",
    })
    assert ok.status_code == 201, ok.text
    assert ok.json()["thesis_version"] == 3
    assert ok.json()["evidence_url"].startswith("https://www.sec.gov/")
    # Borrador, tesis de otra empresa y evidencia no https: 422, sin publicar.
    for payload in (
        {"body": "x", "thesis_version_id": draft},
        {"body": "x", "thesis_version_id": other_company},
        {"body": "x", "evidence_url": "http://example.com/fuente"},
        {"body": "x", "evidence_url": "https://user:pass@example.com/"},
        {"body": "x", "evidence_url": "javascript:alert(1)"},
    ):
        assert api("/api/discussion/NVDA/posts", payload).status_code == 422
    feed = api("/api/discussion/NVDA/posts", actor="account-b", alias="norte")
    assert len(feed.json()["posts"]) == 1
    assert feed.json()["posts"][0]["thesis_version"] == 3
    hub = api("/api/discussion/hub", params={"tickers": "NVDA"})
    assert hub.json()["recent"][0]["thesis_version"] == 3
    # Borrar limpia el vínculo: ni tesis ni evidencia sobreviven.
    post_id = ok.json()["id"]
    assert api(f"/api/discussion/NVDA/posts/{post_id}", method="DELETE").status_code == 200
    with sessions() as db:
        row = db.execute(sa.text(
            "SELECT thesis_version_id, evidence_url FROM company_posts")).one()
        assert row == (None, None)


def _seed_portfolio_and_watchlist(api, sessions):
    # La primera petición crea el tenant de account-a.
    api("/api/community/lists/mine")
    with sessions() as db:
        tenant = db.scalar(sa.select(Tenant).where(Tenant.external_id == "account-a"))
        nvda = db.scalar(sa.select(Company).where(Company.ticker == "NVDA"))
        msft = db.scalar(sa.select(Company).where(Company.ticker == "MSFT"))
        portfolio = Portfolio(tenant_id=tenant.id, name="Main")
        db.add(portfolio)
        db.flush()
        db.add_all([
            Position(tenant_id=tenant.id, portfolio_id=portfolio.id,
                     company_id=nvda.id, quantity=Decimal("10"),
                     market_value_base=Decimal("7500")),
            Position(tenant_id=tenant.id, portfolio_id=portfolio.id,
                     company_id=msft.id, quantity=Decimal("5"),
                     market_value_base=Decimal("2500")),
            WatchItem(tenant_id=tenant.id, symbol="NVDA", company="NVIDIA"),
            WatchItem(tenant_id=tenant.id, symbol="MSFT", company="Microsoft"),
        ])
        db.commit()
        return tenant.id


def test_model_portfolio_shares_weights_never_amounts(api, sessions):
    _seed_portfolio_and_watchlist(api, sessions)
    created = api("/api/community/lists", {
        "kind": "model", "title": "Cartera modelo IA",
        "description": "Pesos a fecha de creación", "visibility": "community"})
    assert created.status_code == 201, created.text
    payload = created.json()
    assert payload["items"] == [
        {"symbol": "NVDA", "company": "NVIDIA", "weight_pct": 75.0},
        {"symbol": "MSFT", "company": "Microsoft", "weight_pct": 25.0},
    ]
    assert "7500" not in created.text and "quantity" not in created.text
    token = payload["token"]
    # Lectura pública por token sin sesión; token inventado: mismo 404.
    public = api(f"/api/community/lists/by-token/{token}", actor=None)
    assert public.status_code == 200 and public.json()["author"] == "luz_3"
    assert "token" not in public.text or public.json()["token"] is None
    assert api("/api/community/lists/by-token/gls_inventado",
               actor=None).status_code == 404
    # Biblioteca comunitaria para miembros; copiar añade a la watchlist.
    library = api("/api/community/lists/community", actor="account-b", alias="norte")
    assert [row["title"] for row in library.json()["lists"]] == ["Cartera modelo IA"]
    copied = api(f"/api/community/lists/by-token/{token}/copy",
                 {}, actor="account-b", alias="norte")
    assert copied.json() == {"added": 2, "already": 0, "title": "Cartera modelo IA"}
    again = api(f"/api/community/lists/by-token/{token}/copy",
                {}, actor="account-b", alias="norte")
    assert again.json()["added"] == 0 and again.json()["already"] == 2
    # Revocar: el enlace muere y sale de la biblioteca.
    assert api(f"/api/community/lists/{payload['id']}/revoke", {}).status_code == 200
    assert api(f"/api/community/lists/by-token/{token}",
               actor=None).status_code == 404
    library = api("/api/community/lists/community", actor="account-b", alias="norte")
    assert library.json()["lists"] == []


def test_watchlist_list_link_only_and_empty_rejected(api, sessions):
    empty = api("/api/community/lists", {"kind": "watchlist", "title": "Vacía"})
    assert empty.status_code == 422
    _seed_portfolio_and_watchlist(api, sessions)
    created = api("/api/community/lists", {
        "kind": "watchlist", "title": "Seguidas", "visibility": "link"})
    assert created.status_code == 201
    assert all(item["weight_pct"] is None for item in created.json()["items"])
    library = api("/api/community/lists/community", actor="account-b", alias="norte")
    assert library.json()["lists"] == []  # solo enlace: no se lista


def test_goals_progress_and_monthly_report_honest(api, sessions, monkeypatch):
    monkeypatch.setattr(local_date, "_utc_now", lambda: datetime(2026, 12, 17, 23, 30, tzinfo=UTC))
    tenant_id = _seed_portfolio_and_watchlist(api, sessions)
    goal = api("/api/community/goals", {
        "title": "Entrada vivienda", "target_amount": 40000,
        "current_amount": 10000, "currency": "EUR",
        "target_date": "2028-06-01"})
    assert goal.status_code == 201, goal.text
    assert goal.json()["progress_pct"] == 25.0
    updated = api(f"/api/community/goals/{goal.json()['id']}",
                  {"current_amount": 20000}, method="PATCH")
    assert updated.json()["progress_pct"] == 50.0
    # Otro usuario no ve ni toca el objetivo.
    assert api("/api/community/goals", actor="account-b",
               alias="norte").json()["goals"] == []
    assert api(f"/api/community/goals/{goal.json()['id']}",
               {"current_amount": 1}, actor="account-b", alias="norte",
               method="PATCH").status_code == 404
    with sessions() as db:
        portfolio = db.scalar(sa.select(Portfolio).where(
            Portfolio.tenant_id == tenant_id))
        db.add_all([
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=portfolio.id,
                snapshot_date=date(2026, 11, 3), base_currency="EUR",
                positions_value_base=Decimal("9000"),
                cash_value_base=Decimal("1000"),
                total_value_base=Decimal("10000")),
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=portfolio.id,
                snapshot_date=date(2026, 11, 28), base_currency="EUR",
                positions_value_base=Decimal("10000"),
                cash_value_base=Decimal("1000"),
                total_value_base=Decimal("11000")),
        ])
        db.commit()
    report = api("/api/community/monthly-report", params={"month": "2026-11"})
    assert report.status_code == 200
    md = report.json()["markdown"]
    assert "Variación de valor" in md and "no es rentabilidad" in md
    assert "## Objetivos vigentes (consulta: 2026-12-18)" in md
    assert "No hay un histórico de objetivos por mes." in md
    assert "Entrada vivienda: 20.000,00 / 40.000,00 EUR (50,0 %)" in md
    assert "10.000,00 EUR" in md and "11.000,00 EUR" in md
    assert "+1.000,00 EUR" in md
    assert "10,000.00" not in md
    empty = api("/api/community/monthly-report", params={"month": "2026-10"})
    assert "Sin snapshots" in empty.json()["markdown"]
    assert api("/api/community/monthly-report",
               params={"month": "2026-13"}).status_code == 422


@pytest.mark.parametrize(("end_currency", "other_portfolio", "reason"), [
    ("USD", False, "distinta moneda base"),
    ("EUR", True, "carteras distintas"),
])
def test_monthly_report_does_not_subtract_incomparable_snapshots(
    api, sessions, end_currency, other_portfolio, reason,
):
    tenant_id = _seed_portfolio_and_watchlist(api, sessions)
    with sessions() as db:
        first = db.scalar(sa.select(Portfolio).where(Portfolio.tenant_id == tenant_id))
        last = first
        if other_portfolio:
            last = Portfolio(tenant_id=tenant_id, name="Secondary", is_default=False)
            db.add(last)
            db.flush()
        db.add_all([
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=first.id,
                snapshot_date=date(2026, 11, 3), base_currency="EUR",
                positions_value_base=Decimal("10000"), cash_value_base=Decimal("0"),
                total_value_base=Decimal("10000")),
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=last.id,
                snapshot_date=date(2026, 11, 28), base_currency=end_currency,
                positions_value_base=Decimal("11000"), cash_value_base=Decimal("0"),
                total_value_base=Decimal("11000")),
        ])
        db.commit()
    response = api("/api/community/monthly-report", params={"month": "2026-11"})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["snapshots"] == 2
    markdown = report["markdown"]
    assert "Valor al 2026-11-03: 10.000,00 EUR" in markdown
    assert f"Valor al 2026-11-28: 11.000,00 {end_currency}" in markdown
    assert "No se calcula la variación" in markdown and reason in markdown
    assert "+1.000,00" not in markdown


@pytest.mark.parametrize("days", [(3,), (3, 28)])
def test_monthly_report_distinguishes_one_snapshot_from_a_measured_zero(api, sessions, days):
    tenant_id = _seed_portfolio_and_watchlist(api, sessions)
    with sessions() as db:
        portfolio = db.scalar(sa.select(Portfolio).where(Portfolio.tenant_id == tenant_id))
        db.add_all([
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=portfolio.id,
                snapshot_date=date(2026, 11, day), base_currency="EUR",
                positions_value_base=Decimal("10000"), cash_value_base=Decimal("0"),
                total_value_base=Decimal("10000"))
            for day in days
        ])
        db.commit()
    response = api("/api/community/monthly-report", params={"month": "2026-11"})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["snapshots"] == len(days)
    markdown = report["markdown"]
    assert markdown.count("Valor al 2026-11-03: 10.000,00 EUR") == 1
    if len(days) == 1:
        assert "No se calcula la variación: solo hay un corte del mes." in markdown
        assert "+0,00 EUR" not in markdown
    else:
        assert "Valor al 2026-11-28: 10.000,00 EUR" in markdown
        assert "no es rentabilidad): +0,00 EUR" in markdown


@pytest.mark.parametrize(("coverage", "metadata", "label"), [
    ("0.5", {"missing_pricing": [{"cash_currency": "USD"}]}, "Valor parcial"),
    ("0.5", {}, "Valor parcial"),
    ("0", {"missing_pricing": [{"cash_currency": "USD"}]}, "Valor parcial"),
    ("1", {"positions_only": True}, "Valor de posiciones (sin caja)"),
])
def test_monthly_report_distinguishes_partial_portfolio_values(api, sessions, coverage, metadata, label):
    tenant_id = _seed_portfolio_and_watchlist(api, sessions)
    with sessions() as db:
        portfolio = db.scalar(sa.select(Portfolio).where(Portfolio.tenant_id == tenant_id))
        db.add_all([
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=portfolio.id,
                snapshot_date=date(2026, 11, 3), base_currency="EUR",
                positions_value_base=Decimal("9000"), cash_value_base=Decimal("1000"),
                total_value_base=Decimal("10000"), pricing_coverage=Decimal("1"),
                metadata_={"missing_pricing": []}),
            PortfolioDailySnapshot(
                tenant_id=tenant_id, portfolio_id=portfolio.id,
                snapshot_date=date(2026, 11, 28), base_currency="EUR",
                positions_value_base=Decimal("9000"), cash_value_base=Decimal("0"),
                total_value_base=Decimal("9000"), pricing_coverage=Decimal(coverage),
                metadata_=metadata),
        ])
        db.commit()
    response = api("/api/community/monthly-report", params={"month": "2026-11"})
    assert response.status_code == 200, response.text
    markdown = response.json()["markdown"]
    assert "-1.000,00 EUR" not in markdown
    assert "Valor al 2026-11-03: 10.000,00 EUR" in markdown
    assert f"{label} al 2026-11-28: 9.000,00 EUR" in markdown
    assert "No se calcula la variación" in markdown


def test_export_includes_lists_and_goals_without_token(api, sessions):
    _seed_portfolio_and_watchlist(api, sessions)
    api("/api/community/lists", {"kind": "model", "title": "Modelo"})
    api("/api/community/goals", {"title": "Meta", "target_amount": 1000})
    with sessions() as db:
        tenant = db.scalar(sa.select(Tenant).where(Tenant.external_id == "account-a"))
        db.info["tenant_id"] = tenant.id
        data = privacy.PrivacyService().export_account(db)
    assert data["shared_lists"][0]["title"] == "Modelo"
    assert "token_hash" not in data["shared_lists"][0]
    assert data["financial_goals"][0]["title"] == "Meta"
    assert isinstance(SharedList, type) and isinstance(FinancialGoal, type)


def test_migration_0184_additive_and_non_destructive(sessions):
    path = (Path(__file__).resolve().parents[1] / "alembic" / "versions"
            / "0184_p6_cierre.py")
    spec = importlib.util.spec_from_file_location("mig0184", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    eng = sa.create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE tenants (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE thesis_versions (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE company_posts (id INTEGER PRIMARY KEY, body VARCHAR(280))")
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()
            module.upgrade()  # idempotente sobre BD ya creada por init_db
            tables = set(sa.inspect(conn).get_table_names())
            assert {"shared_lists", "financial_goals"} <= tables
            columns = {c["name"] for c in sa.inspect(conn).get_columns("company_posts")}
            assert {"thesis_version_id", "evidence_url"} <= columns
            module.downgrade()
            assert "shared_lists" not in sa.inspect(conn).get_table_names()
    eng.dispose()


@pytest.mark.parametrize("month,start_utc,end_utc", [
    ("2026-02", "2026-01-31T23:00:00+00:00", "2026-02-28T23:00:00+00:00"),
    ("2026-07", "2026-06-30T22:00:00+00:00", "2026-07-31T22:00:00+00:00"),
    ("2026-10", "2026-09-30T22:00:00+00:00", "2026-10-31T23:00:00+00:00"),
])
def test_monthly_alerts_use_madrid_month_boundaries(month, start_utc, end_utc):
    from datetime import datetime, timedelta

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models import ResearchAlert, Tenant
    from app.models.entities import Base
    from app.services.shared_lists import monthly_report

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as db:
        db.add(Tenant(id=1, external_id="monthly-boundaries"))
        db.flush()
        db.info.update(tenant_id=1, user_id="month")
        start = datetime.fromisoformat(start_utc)
        end = datetime.fromisoformat(end_utc)
        for i, ts in enumerate((start, start + timedelta(minutes=1), end)):
            db.add(ResearchAlert(tenant_id=1, created_at=ts, alert_type="fixture",
                                 title="Prueba", message="Prueba de calendario", fingerprint=f"month-{i}"))
        db.flush()
        assert monthly_report(db, month)["alerts"] == 2
    eng.dispose()


def test_financial_goal_inputs_require_finite_amounts():
    from pydantic import ValidationError

    from app.api.routes.shared_lists import GoalIn, GoalUpdateIn

    for model, values in [
        (GoalIn, {"title": "Meta", "target_amount": float("inf")}),
        (GoalIn, {"title": "Meta", "target_amount": 1, "current_amount": float("inf")}),
        (GoalUpdateIn, {"current_amount": float("inf")}),
    ]:
        with pytest.raises(ValidationError, match="finite"):
            model.model_validate(values)
    assert GoalIn(title="Meta", target_amount=100, current_amount=0).current_amount == 0
