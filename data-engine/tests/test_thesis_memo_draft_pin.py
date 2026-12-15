"""Pin a read-only draft export without changing legacy memo selection."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import thesis
from app.models.entities import Base, Company, Tenant, ThesisVersion


@pytest.fixture
def memo(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    renders = []
    with Session(engine) as db:
        local = Tenant(external_id="local", name="Local", status="active", metadata_={})
        foreign = Tenant(external_id="foreign", name="Foreign", status="active", metadata_={})
        company = Company(ticker="FIXTURE", name="Fixture", exchange="NASDAQ", currency="USD",
                          company_type="mature", valuation_model="dcf")
        db.add_all([local, foreign, company])
        db.flush()
        tenant_id = local.id
        for version, status, tenant in [(1, "draft", local), (2, "draft", local), (3, "published", local),
                                        (1, "draft", foreign), (4, "draft", foreign)]:
            db.add(ThesisVersion(tenant_id=tenant.id, company_id=company.id, version=version,
                                 status=status, thesis_markdown="# test", executive_summary=tenant.external_id,
                                 rating="watch"))
        db.commit()

    def render(actual_db, actual_company, selected, **kwargs):
        assert actual_company.ticker == "FIXTURE" and actual_db.info["tenant_id"] == tenant_id
        renders.append((selected.version, selected.executive_summary, kwargs["draft"], kwargs["pdf_metadata"]))
        return f"Memo fixture v{selected.version}"

    def session():
        with Session(engine) as db:
            db.info["tenant_id"] = tenant_id
            yield db

    monkeypatch.setattr(thesis.ThesisService, "data_freshness", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(thesis, "build_memo_markdown", render)
    monkeypatch.setattr("app.core.i18n.generation_language", lambda _: "es")
    app = FastAPI()
    app.include_router(thesis.router)
    app.dependency_overrides[thesis.get_db] = session
    with TestClient(app) as client:
        yield client, renders
    engine.dispose()


def test_draft_pdf_uses_the_explicit_older_owned_version_and_attests_it(memo):
    client, renders = memo
    result = client.get("/FIXTURE/memo.md?draft=1&pdf=1&draft_version=1")
    assert result.status_code == 200
    assert result.text == "Memo fixture v1"
    assert result.headers["x-thesis-draft-version"] == "1"
    assert renders == [(1, "local", True, True)]


@pytest.mark.parametrize("query,status", [
    ("draft=1&draft_version=3", 409), ("draft=1&draft_version=4", 404),
    ("draft_version=1", 400), ("draft=1&published=1&draft_version=1", 400),
])
def test_draft_pin_never_substitutes_other_content(memo, query, status):
    client, renders = memo
    result = client.get(f"/FIXTURE/memo.md?{query}")
    assert result.status_code == status
    assert not renders


def test_unpinned_draft_retains_legacy_selection(memo):
    client, renders = memo
    result = client.get("/FIXTURE/memo.md?draft=1&pdf=1")
    assert result.status_code == 200
    assert result.text == "Memo fixture v3"
    assert renders == [(3, "local", True, True)]
