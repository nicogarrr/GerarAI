"""Synthetic workspace fixtures for the opt-in Cerebro view read contract."""

import asyncio
from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.llm.adapters import DisabledProvider
from app.models import CashBalance, Company, FinancialFact, Tenant
from app.schemas.api import ChatPageContext
from app.services import brain_view_context as views
from app.services.chat_service import ChatService
from tests.auth_helpers import auth_settings, csrf_client, signed_request


def portfolio_page(tab="riesgo", *, years=None):
    paths = {"resumen": "/portfolio", "riesgo": "/risk", "inteligencia": "/portfolio/intelligence"}
    filters = {} if years is None else {"years": years}
    return {"path": paths[tab], "label": "Fixture", "view": {"kind": "portfolio", "tab": tab, **filters}}


def question(page):
    return {"question": "¿Qué hay en esta página?", "page": page}


@pytest.fixture
def signed_chat(monkeypatch):
    init_db()
    secret = "fixture-brain-view-signing-secret-32"
    monkeypatch.setattr(
        auth_module, "get_settings", lambda: auth_settings(strict=True, secret=secret, app_env="local")
    )
    client = csrf_client(main.app)
    suffix = uuid4().hex[:8]
    names = [f"view-{suffix}-{i}" for i in (1, 2)]
    with SessionLocal() as db:
        tenants = [Tenant(external_id=name) for name in names]
        db.add_all(tenants)
        db.flush()
        for tenant, balance in zip(tenants, (1234, 6789), strict=True):
            db.info["tenant_id"] = tenant.id
            db.add(CashBalance(currency="EUR", balance=balance, as_of=date(2026, 12, 9)))
            db.flush()
        db.commit()

    def chat(index, page, *, text=None):
        return signed_request(
            client,
            secret,
            names[index],
            f"fixture-user-{index}",
            "POST",
            "/api/chat",
            json_body=question(page) if text is None else {**question(page), "question": text},
        )

    return client, chat, names


def test_view_read_follows_signed_workspace_not_the_descriptor(signed_chat):
    client, chat, _ = signed_chat
    page = portfolio_page()
    assert client.post("/api/chat", json=question(page)).status_code == 401
    first, second = chat(0, page), chat(1, page)
    assert (first.status_code, second.status_code) == (200, 200)
    a, b = first.json(), second.json()
    assert "1,234.00 EUR" in a["answer"] and "6,789.00 EUR" not in a["answer"]
    assert "6,789.00 EUR" in b["answer"] and "1,234.00 EUR" not in b["answer"]
    assert a["context"]["view_used"] is True
    assert a["sources"][0]["as_of"] == "2026-12-09"
    assert a["sources"][0]["url"] == "/risk"


@pytest.mark.parametrize(
    "extra", [{"years": "3"}, {"years": 0}, {"years": 21}, {"tenant_id": 1}, {"rows": []}]
)
def test_view_filter_is_typed_and_bounded(extra):
    data = portfolio_page("inteligencia")
    data["view"].update(extra)
    with pytest.raises(ValidationError):
        ChatPageContext.model_validate(data)


def test_route_must_match_the_portfolio_descriptor(signed_chat, monkeypatch):
    _, chat, _ = signed_chat
    monkeypatch.setattr(views, "_portfolio_summary", lambda *args, **kwargs: pytest.fail("unexpected reader"))
    page = {**portfolio_page(), "path": "/settings"}
    body = chat(0, page).json()
    assert body["context"]["view_used"] is False
    assert body["sources"] == []


def test_intelligence_reuses_the_validated_horizon(signed_chat, monkeypatch):
    _, chat, _ = signed_chat

    def build(_, db, *, years):
        assert type(db.info["tenant_id"]) is int
        assert years == 8
        return {
            "as_of": date(2026, 12, 9),
            "coverage": {"positions": 1},
            "performance": {"twr": 0.10, "xirr": None, "twr_is_exact": False},
            "risk": {"max_drawdown": None},
        }

    monkeypatch.setattr(views.PortfolioIntelligenceService, "build", build)
    response = chat(0, portfolio_page("inteligencia", years=8)).json()
    assert response["context"]["view_used"] is True
    assert response["sources"][0]["url"] == "/portfolio/intelligence?years=8"
    assert "estimada" in response["answer"]
    assert "XIRR" not in response["answer"]


@pytest.mark.parametrize("path_kind", ["match", "different", "reserved"])
def test_company_view_uses_the_route_ticker_and_no_other_company(signed_chat, path_kind):
    _, chat, _ = signed_chat
    ticker = f"V{uuid4().hex[:7]}".upper()
    with SessionLocal() as db:
        db.add(
            Company(
                ticker=ticker,
                name="Verified Fixture",
                exchange="XETRA",
                currency="EUR",
                company_type="holding",
                valuation_model="unassigned",
            )
        )
        db.commit()
    path_ticker = {"match": ticker, "different": "OTHER", "reserved": "moat-ranking"}[path_kind]
    body = chat(
        0,
        {"path": f"/research/{path_ticker}", "ticker": ticker, "view": {"kind": "company", "tab": "resumen"}},
    ).json()
    assert body["context"]["view_used"] is (path_kind == "match")
    if path_kind == "match":
        assert "Verified Fixture" in body["answer"]
        assert body["sources"][0]["url"] == f"/research/{ticker}"
    else:
        assert "Verified Fixture" not in body["answer"]
        assert body["sources"] == []


def test_view_without_signed_context_does_not_read(monkeypatch):
    monkeypatch.setattr(views, "_portfolio_summary", lambda *args, **kwargs: pytest.fail("unexpected reader"))
    with SessionLocal() as db:
        db.info["tenant_id"] = 1
        response = asyncio.run(
            ChatService(DisabledProvider()).answer(
                db,
                "¿Qué hay en esta página?",
                "portfolio",
                None,
                page=ChatPageContext.model_validate(portfolio_page()),
            )
        )
        assert response.insufficient_data and not response.sources
        assert not list(db.scalars(select(Tenant).where(Tenant.external_id == "unexpected")))


def test_missing_fx_does_not_render_empty_book_as_zero(signed_chat):
    _, chat, names = signed_chat
    with SessionLocal() as db:
        db.info["tenant_id"] = db.scalar(select(Tenant.id).where(Tenant.external_id == names[0]))
        eur = db.scalar(select(CashBalance).where(CashBalance.currency == "EUR"))
        eur.currency = "USD"
        db.commit()
    body = chat(0, portfolio_page()).json()
    assert body["context"]["view_used"] is False
    assert body["insufficient_data"] and not body["sources"]
    assert "0.00 EUR" not in body["answer"]


def test_detail_requests_and_legacy_requests_do_not_consume_view(signed_chat, monkeypatch):
    _, chat, _ = signed_chat
    monkeypatch.setattr(views, "_portfolio_summary", lambda *args, **kwargs: pytest.fail("unexpected reader"))
    page = portfolio_page()
    response = chat(0, page, text="¿Cuántas acciones de EXAMPLE tengo en esta página?")
    assert response.status_code == 200
    assert "view_used" not in response.json()["context"]
    page.pop("view")
    response = chat(0, page, text="¿Qué página estoy viendo?")
    assert response.status_code == 200
    assert response.json()["llm_trace"]["path"] == "page_identity"


@pytest.mark.parametrize("text", ["¿Qué veo en esta pestaña?", "Resúmeme esta vista", "What's on this tab?"])
def test_generic_active_view_asks_are_supported(text):
    assert views.asks_about_view(text)


def test_company_financial_view_retains_normal_tenant_reader(signed_chat):
    _, chat, names = signed_chat
    ticker = f"V{uuid4().hex[:7]}".upper()
    with SessionLocal() as db:
        company = Company(
            ticker=ticker,
            name="Financial Fixture",
            exchange="XETRA",
            currency="EUR",
            company_type="holding",
            valuation_model="unassigned",
        )
        db.add(company)
        db.flush()
        for index, name in enumerate(names):
            db.info["tenant_id"] = db.scalar(select(Tenant.id).where(Tenant.external_id == name))
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric=f"fixture_metric_{index}",
                    value=120 + index,
                    unit="EUR",
                    period="FY2025",
                    fiscal_year=2025,
                    source_type="manual",
                    filed=date(2026, 4, 5),
                )
            )
            db.flush()
        db.commit()
    page = {"path": f"/research/{ticker}", "ticker": ticker, "view": {"kind": "company", "tab": "finanzas"}}
    for index in (0, 1):
        response = chat(index, page, text="¿Qué veo en esta pestaña?")
        assert response.status_code == 200
        body = response.json()
        assert body["context"]["view_used"] is True
        assert f"fixture_metric_{index}" in body["answer"]
        assert f"fixture_metric_{1 - index}" not in body["answer"]
        assert "2026-04-05" in body["answer"]
        assert body["sources"][0]["url"] == f"/research/{ticker}?view=finanzas"
