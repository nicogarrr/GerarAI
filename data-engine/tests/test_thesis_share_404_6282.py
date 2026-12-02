"""#6282: token desconocido, revocado, tenant suspendido o tesis no publicada dan 404 (no 500)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.core.database as database
from app.core.rate_limit import enforce_public_ip_rate_limit
from app.core.ui_errors import _MESSAGES, ui_error
from app.models import Company, FundamentalModelVersion, Tenant, ThesisVersion
from app.models.entities import Base
from app.services import thesis_share_service as service
from main import app


def test_thesis_share_not_found_message_exists_in_both_languages():
    messages = _MESSAGES["thesis_share_not_found"]
    assert messages["es"] and messages["en"]
    error = ui_error(404, "thesis_share_not_found")
    assert error.status_code == 404
    assert error.detail == messages["es"]


@pytest.fixture
def world(monkeypatch):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        tenant = Tenant(external_id="t1", name="t1")
        setup.add(tenant)
        company = Company(
            ticker="NF4", name="Nf Co", exchange="NASDAQ", currency="USD", sector="Tech",
            industry="Software", company_type="stock", valuation_model="dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        )
        setup.add(company)
        setup.commit()
        tenant_id, company_id = tenant.id, company.id
    db = Session(engine)
    db.info["tenant_id"] = tenant_id
    db.add(FundamentalModelVersion(
        tenant_id=tenant_id, company_id=company_id, version=1, engine_version="t",
        algorithm_version="t", framework_key="dcf", horizon_years=5, status="ready",
        publishable=True, input_fingerprint="a" * 64, forecast_fingerprint="b" * 64,
        market_snapshot_fingerprint="c" * 64, valuation_snapshot_fingerprint="d" * 64,
        scenario_probabilities={}, model_snapshot={},
    ))
    thesis = ThesisVersion(
        company_id=company_id, version=1, status="published", thesis_markdown="# Tesis",
        executive_summary="r", rating="buy", current_price=100, expected_value=150,
        margin_of_safety=0.3, hypothesis="h", catalysts=[], invalidation_criteria=[],
    )
    db.add(thesis)
    db.commit()
    token, link = service.create_link(db, thesis)
    monkeypatch.setattr(database, "SessionLocal", lambda: Session(engine))

    async def allowed():
        return None

    app.dependency_overrides[enforce_public_ip_rate_limit] = allowed
    yield TestClient(app, raise_server_exceptions=False), db, token, link, thesis, tenant_id
    app.dependency_overrides.pop(enforce_public_ip_rate_limit, None)
    db.close()
    engine.dispose()


def _get(client, token):
    return client.get(f"/api/thesis/share/{token}")


def test_valid_token_answers_200(world):
    client, _db, token, *_ = world
    response = _get(client, token)
    assert response.status_code == 200
    assert response.json()["company"]["ticker"] == "NF4"


def test_unknown_and_malformed_tokens_answer_404(world):
    client, *_ = world
    unknown = _get(client, "gts_unknown")
    assert unknown.status_code == 404
    assert unknown.json()["detail"] == _MESSAGES["thesis_share_not_found"]["es"]
    assert _get(client, "no-es-un-token").status_code == 404


def test_revoked_token_answers_404(world):
    client, db, token, link, *_ = world
    link.revoked_at = datetime.now(UTC)
    db.commit()
    assert _get(client, token).status_code == 404


def test_suspended_tenant_answers_404(world):
    client, db, token, _link, _thesis, tenant_id = world
    db.get(Tenant, tenant_id).status = "suspended"
    db.commit()
    assert _get(client, token).status_code == 404


def test_unpublished_thesis_answers_404(world):
    client, db, token, _link, thesis, _t = world
    thesis.status = "draft"
    db.commit()
    assert _get(client, token).status_code == 404


def test_404_body_is_identical_for_every_failure(world):
    client, db, token, link, *_ = world
    unknown = _get(client, "gts_unknown")
    link.revoked_at = datetime.now(UTC)
    db.commit()
    revoked = _get(client, token)
    assert unknown.status_code == revoked.status_code == 404
    assert unknown.json() == revoked.json()
