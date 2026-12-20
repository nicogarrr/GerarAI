"""Enlaces publicos de tesis: token portador, revocacion y payload sin datos privados."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    FundamentalModelVersion,
    Tenant,
    ThesisShareLink,
    ThesisVersion,
)
from app.models.entities import Base
from app.services import thesis_share_service as service

TICKER = "SHRT"


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        tenant = Tenant(external_id="share-tenant", name="Share")
        setup.add(tenant)
        setup.flush()
        company = Company(
            ticker=TICKER,
            name="Share Co",
            exchange="NASDAQ",
            currency="USD",
            sector="Tech",
            industry="Software",
            company_type="stock",
            valuation_model="dcf",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
        setup.add(company)
        setup.commit()
        tenant_id, company_id = tenant.id, company.id
    db = Session(engine)
    db.info["tenant_id"] = tenant_id
    yield db, tenant_id, company_id
    db.close()
    engine.dispose()


def _thesis(db: Session, company_id: int, *, version: int = 1, status: str = "published") -> ThesisVersion:
    thesis = ThesisVersion(
        company_id=company_id,
        version=version,
        status=status,
        thesis_markdown="# Tesis\n\nTexto público.",
        executive_summary="Resumen público.",
        rating="buy",
        current_price=100,
        expected_value=150,
        margin_of_safety=0.33,
        hypothesis="Hipótesis pública.",
        catalysts=[{"label": "Resultados", "date": "2027-02-01"}],
        invalidation_criteria=["Margen bajo 20 %"],
    )
    db.add(thesis)
    db.commit()
    db.refresh(thesis)
    return thesis


def _publishable_model(db: Session, tenant_id: int, company_id: int) -> None:
    db.add(
        FundamentalModelVersion(
            tenant_id=tenant_id,
            company_id=company_id,
            version=1,
            engine_version="test",
            algorithm_version="test",
            framework_key="dcf",
            horizon_years=5,
            status="ready",
            publishable=True,
            input_fingerprint="a" * 64,
            forecast_fingerprint="b" * 64,
            market_snapshot_fingerprint="c" * 64,
            valuation_snapshot_fingerprint="d" * 64,
            scenario_probabilities={},
            model_snapshot={},
        )
    )
    db.commit()


def test_public_payload_has_only_the_published_thesis(world):
    db, tenant_id, company_id = world
    _publishable_model(db, tenant_id, company_id)
    thesis = _thesis(db, company_id)

    token, _link = service.create_link(db, thesis)
    payload = service.public_payload(db, token)

    assert payload is not None
    assert payload["company"] == {"name": "Share Co", "ticker": TICKER, "currency": "USD"}
    assert payload["expected_value"] == 150.0
    assert payload["thesis_markdown"].startswith("# Tesis")
    assert payload["catalysts"] == [{"label": "Resultados", "date": "2027-02-01"}]
    # Nunca se exponen identificadores internos del tenant ni de la empresa.
    assert "tenant_id" not in payload
    assert "company_id" not in payload
    assert "id" not in payload


def test_invalid_tokens_and_revocation_fail_closed(world):
    db, tenant_id, company_id = world
    _publishable_model(db, tenant_id, company_id)
    thesis = _thesis(db, company_id)
    token, link = service.create_link(db, thesis)

    assert service.public_payload(db, "gts_inexistente") is None
    assert service.public_payload(db, "no-es-un-token") is None
    assert service.public_payload(db, "../" + token) is None

    assert service.revoke_for_company(db, company_id) == 1
    assert service.public_payload(db, token) is None
    db.refresh(link)
    assert link.revoked_at is not None


def test_creating_a_new_link_revokes_the_previous_one(world):
    db, tenant_id, company_id = world
    _publishable_model(db, tenant_id, company_id)
    thesis = _thesis(db, company_id)
    first, _ = service.create_link(db, thesis)
    second, _ = service.create_link(db, thesis)

    assert service.public_payload(db, first) is None
    assert service.public_payload(db, second) is not None
    rows = db.scalars(select(ThesisShareLink)).all()
    assert len(rows) == 2
    assert sum(row.revoked_at is not None for row in rows) == 1


def test_only_published_theses_can_be_shared(world):
    db, _tenant_id, company_id = world
    thesis = _thesis(db, company_id, status="final")
    with pytest.raises(ValueError):
        service.create_link(db, thesis)


def test_non_publishable_model_hides_an_existing_link(world):
    db, tenant_id, company_id = world
    _publishable_model(db, tenant_id, company_id)
    thesis = _thesis(db, company_id)
    token, _ = service.create_link(db, thesis)
    model = db.scalar(select(FundamentalModelVersion))
    assert model is not None
    model.publishable = False
    db.commit()

    assert service.public_payload(db, token) is None


def test_last_used_is_recorded(world):
    db, tenant_id, company_id = world
    _publishable_model(db, tenant_id, company_id)
    thesis = _thesis(db, company_id)
    token, link = service.create_link(db, thesis)
    assert link.last_used_at is None

    assert service.public_payload(db, token) is not None
    db.refresh(link)
    assert link.last_used_at is not None


@pytest.mark.parametrize(
    ("listing", "price_currency", "shown"),
    [("USD", "EUR", False), ("USD", "usd", True), ("GBP", "GBp", False), ("GBP", "GBP", True)],
)
def test_public_summary_never_labels_an_incompatible_price_as_listing_currency(world, listing, price_currency, shown):
    db, tenant_id, company_id = world
    db.get(Company, company_id).currency = listing
    _publishable_model(db, tenant_id, company_id)
    thesis = _thesis(db, company_id)
    thesis.valuation_basis = {"price_currency": price_currency, "price_as_of": "2026-12-18"}
    db.commit()

    token, _ = service.create_link(db, thesis)
    payload = service.public_payload(db, token)

    assert payload is not None
    assert payload["company"]["currency"] == listing
    assert payload["expected_value"] == 150
    assert payload["current_price"] == (100 if shown else None)
    assert payload["margin_of_safety"] == (0.33 if shown else None)
    assert float(thesis.current_price) == 100
    assert float(thesis.margin_of_safety) == 0.33
