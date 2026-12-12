"""#6307 (solo tests): reglas del fallback compartido de tesis y modelos del valor justo canónico."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models import Company, FundamentalModelVersion, Tenant, ThesisVersion, ValuationModel
from app.models.entities import Base
from app.services import fair_value_service as fvs

NOW = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as s:
        s.add_all(
            [
                Tenant(id=1, external_id="t1", name="Donante", status="active", metadata_={}),
                Tenant(id=2, external_id="t2", name="Lector", status="active", metadata_={}),
                Company(id=1, ticker="AAA", name="A", exchange="NYSE", currency="USD",
                        company_type="mature", valuation_model="dcf"),
                Company(id=2, ticker="BBB", name="B", exchange="NYSE", currency="USD",
                        company_type="mature", valuation_model="dcf"),
            ]
        )
        s.commit()
        yield s
    engine.dispose()


def _thesis(db, tenant, company, version, value, *, status="published", basis=None):
    db.add(
        ThesisVersion(
            tenant_id=tenant, company_id=company, version=version, status=status, rating="buy",
            executive_summary="s", thesis_markdown="# t", expected_value=Decimal(str(value)),
            valuation_basis=basis, created_at=NOW, updated_at=NOW,
        )
    )
    db.commit()


def _model(db, tenant, company, version, *, publishable):
    db.add(
        FundamentalModelVersion(
            tenant_id=tenant, company_id=company, version=version, engine_version="e",
            algorithm_version="a", framework_key="dcf", horizon_years=5, status="final",
            publishable=publishable, input_fingerprint=f"i{tenant}{version}",
            forecast_fingerprint="f", market_snapshot_fingerprint="m",
            valuation_snapshot_fingerprint="v", created_at=NOW,
        )
    )
    db.commit()


INFERRED = {"inferred_inputs_used": ["net_debt"]}


def test_shared_thesis_with_inferred_inputs_is_not_shared(db):
    _thesis(db, 1, 1, 1, 100, basis=INFERRED)
    db.info["tenant_id"] = 2
    published, draft_only = fvs.published_theses_with_shared_fallback(db, [1])
    assert published == {}
    assert draft_only == set()


def test_shared_thesis_without_inferred_inputs_is_shared(db):
    _thesis(db, 1, 1, 1, 100, basis={"inferred_inputs_used": []})
    db.info["tenant_id"] = 2
    published, _ = fvs.published_theses_with_shared_fallback(db, [1])
    assert float(published[1].expected_value) == 100.0
    assert published[1].tenant_id == 1


def test_newer_inferred_shared_thesis_is_skipped_for_an_older_clean_one(db):
    _thesis(db, 1, 1, 1, 100)
    _thesis(db, 1, 1, 2, 200, basis=INFERRED)
    db.info["tenant_id"] = 2
    published, _ = fvs.published_theses_with_shared_fallback(db, [1])
    assert float(published[1].expected_value) == 100.0


def test_donor_itself_still_sees_its_own_inferred_thesis(db):
    _thesis(db, 1, 1, 1, 100, basis=INFERRED)
    db.info["tenant_id"] = 1
    published, _ = fvs.published_theses_with_shared_fallback(db, [1])
    assert float(published[1].expected_value) == 100.0


def test_newest_shared_version_wins_over_older_ones(db):
    _thesis(db, 1, 1, 1, 100)
    _thesis(db, 1, 1, 2, 200)
    _thesis(db, 1, 1, 3, 300)
    db.info["tenant_id"] = 2
    published, _ = fvs.published_theses_with_shared_fallback(db, [1])
    assert published[1].version == 3
    assert float(published[1].expected_value) == 300.0


def test_own_published_thesis_beats_shared_one(db):
    _thesis(db, 2, 1, 1, 50)
    _thesis(db, 1, 1, 7, 999)
    db.info["tenant_id"] = 2
    published, draft_only = fvs.published_theses_with_shared_fallback(db, [1, 2])
    assert published[1].tenant_id == 2
    assert float(published[1].expected_value) == 50.0
    assert draft_only == set()


def test_own_published_beats_shared_per_company_independently(db):
    _thesis(db, 2, 1, 1, 50)
    _thesis(db, 1, 1, 7, 999)
    _thesis(db, 1, 2, 1, 222)
    db.info["tenant_id"] = 2
    published, _ = fvs.published_theses_with_shared_fallback(db, [1, 2])
    assert (published[1].tenant_id, float(published[1].expected_value)) == (2, 50.0)
    assert (published[2].tenant_id, float(published[2].expected_value)) == (1, 222.0)


def test_own_draft_only_is_replaced_by_shared_published(db):
    _thesis(db, 2, 1, 1, 60, status="draft")
    _thesis(db, 1, 1, 1, 100)
    db.info["tenant_id"] = 2
    published, draft_only = fvs.published_theses_with_shared_fallback(db, [1])
    assert published[1].tenant_id == 1
    assert draft_only == set()


def test_donor_draft_is_never_shared(db):
    _thesis(db, 1, 1, 1, 100, status="draft")
    db.info["tenant_id"] = 2
    published, draft_only = fvs.published_theses_with_shared_fallback(db, [1])
    assert published == {}
    assert draft_only == set()


def test_unscoped_session_does_not_use_the_shared_fallback(db):
    _thesis(db, 1, 1, 1, 100)
    published, _ = fvs.published_theses_with_shared_fallback(db, [1])
    assert 1 in published  # sin tenant ve todo; no entra en la rama compartida
    assert fvs.publishable_models_with_shared_fallback(db, []) == {}


# --- modelos ---------------------------------------------------------------------------------------


def test_non_publishable_donor_model_is_not_shared(db):
    _model(db, 1, 1, 1, publishable=False)
    db.info["tenant_id"] = 2
    assert fvs.publishable_models_with_shared_fallback(db, [1]) == {}


def test_publishable_donor_model_is_shared(db):
    _model(db, 1, 1, 1, publishable=True)
    db.info["tenant_id"] = 2
    models = fvs.publishable_models_with_shared_fallback(db, [1])
    assert models[1].tenant_id == 1


def test_newer_non_publishable_donor_version_does_not_hide_older_publishable(db):
    _model(db, 1, 1, 1, publishable=True)
    _model(db, 1, 1, 2, publishable=False)
    db.info["tenant_id"] = 2
    models = fvs.publishable_models_with_shared_fallback(db, [1])
    assert models[1].version == 1


def test_own_publishable_model_beats_shared_and_own_non_publishable_falls_back(db):
    _model(db, 2, 1, 1, publishable=True)
    _model(db, 1, 1, 9, publishable=True)
    _model(db, 2, 2, 5, publishable=False)
    _model(db, 1, 2, 3, publishable=True)
    db.info["tenant_id"] = 2
    models = fvs.publishable_models_with_shared_fallback(db, [1, 2])
    assert (models[1].tenant_id, models[1].version) == (2, 1)
    assert (models[2].tenant_id, models[2].version) == (1, 3)


def test_thesis_candidates_latest_per_tenant_with_many_versions(db):
    """A22 rendimiento: la ventana por (empresa, tenant) conserva la
    eleccion: propia mas reciente manda; sin propia, la compartida de
    mayor version entre tenants."""
    for version in range(1, 6):
        _thesis(db, 1, 1, version, 100 + version)
        _thesis(db, 2, 1, version, 200 + version)
    _model(db, 2, 1, 1, publishable=True)  # puerta de publicacion de la propia
    db.info["tenant_id"] = 2
    candidates = fvs.thesis_candidates(db, [1])
    assert candidates[1].value == 205.0
    assert candidates[1].thesis_version == 5
    # Sin tesis propia para BBB: gana la compartida de mayor version.
    db.info.pop("tenant_id", None)
    for version in range(1, 4):
        _thesis(db, 1, 2, version, 300 + version)
    db.info["tenant_id"] = 2
    candidates = fvs.thesis_candidates(db, [2])
    assert candidates[2].value == 303.0


def test_shared_final_valuation_models_latest_per_company(db):
    """A22 rendimiento: solo el ultimo final por empresa, entre tenants."""
    for version in range(1, 5):
        db.add(ValuationModel(tenant_id=1, company_id=1, model_type="standard_dcf",
                              version=version, status="final", calculation_trace={},
                              created_at=NOW))
    db.add(ValuationModel(tenant_id=2, company_id=1, model_type="standard_dcf",
                          version=1, status="draft", calculation_trace={},
                          created_at=NOW))
    db.commit()
    db.info["tenant_id"] = 2
    models = fvs.shared_final_valuation_models(db, [1])
    assert models[1].version == 4
    assert models[1].tenant_id == 1
