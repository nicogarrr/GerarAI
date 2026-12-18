"""Tesis publicadas compartidas entre tenants (#6208): solo lectura y solo `published`.

El tenant B sirve la publicada de A cuando no tiene la suya, y NUNCA un
borrador/final de A. Dos sesiones sobre la misma BBDD, una por tenant, con el
listener global de scope por tenant activo (el escape es explicito
``include_all_tenants``).
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes import thesis as thesis_route
from app.models import Company, Tenant, ThesisVersion
from app.models.entities import Base
from app.services.company_snapshot_service import CompanySnapshotService
from app.services.thesis_service import ThesisService

TICKER = "SHRD"


@pytest.fixture
def world():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with Session(engine) as setup:
        a, b = Tenant(external_id="ta", name="A"), Tenant(external_id="tb", name="B")
        setup.add_all([a, b])
        setup.add(Company(
            ticker=TICKER, name="Shared Co", exchange="NASDAQ", currency="USD", sector="T",
            industry="T", company_type="stock", valuation_model="dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        ))
        setup.commit()
        ids = (a.id, b.id)
    sessions: list[Session] = []

    def session_for(tenant_id: int) -> Session:
        session = Session(engine)
        session.info["tenant_id"] = tenant_id
        sessions.append(session)
        return session

    yield session_for, ids
    for session in sessions:
        session.close()
    engine.dispose()


def _add(session_for, tenant_id, version, status, summary):
    db = session_for(tenant_id)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    db.add(ThesisVersion(
        company_id=company.id, version=version, status=status,
        thesis_markdown=f"# {summary}", executive_summary=summary,
    ))
    db.commit()


def _latest(db):
    return thesis_route.latest_thesis(TICKER, db=db)


# --- (a) B sirve la publicada de A y nunca draft/final de A -------------------------

def test_tenant_b_gets_the_published_thesis_of_a(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "publicada de A")
    out = _latest(session_for(b))
    assert out["executive_summary"] == "publicada de A"
    assert out["status"] == "published"
    assert out["shared"] is True


@pytest.mark.parametrize("status", ["draft", "final", "insufficient_data"])
def test_tenant_b_never_gets_a_non_published_thesis_of_a(world, status):
    session_for, (a, b) = world
    _add(session_for, a, 1, status, f"{status} de A")
    with pytest.raises(HTTPException) as exc:
        _latest(session_for(b))
    assert exc.value.status_code == 404


def test_latest_shared_published_skips_newer_non_published_versions(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "v1 publicada")
    _add(session_for, a, 2, "draft", "v2 borrador de A")
    _add(session_for, a, 3, "final", "v3 final de A")
    got = ThesisService().latest_shared_published(session_for(b), TICKER)
    assert got is not None and got.executive_summary == "v1 publicada"
    assert _latest(session_for(b))["executive_summary"] == "v1 publicada"


def test_latest_shared_published_picks_the_highest_published_version(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "v1")
    _add(session_for, a, 4, "published", "v4")
    _add(session_for, b, 2, "published", "v2 de B")  # otra publicada, version menor
    got = ThesisService().latest_shared_published(session_for(b), TICKER)
    assert got.executive_summary == "v4"


def test_published_status_filter_is_needed_in_the_service(world):
    """Sin el filtro status == published, un `final` de A mas nuevo se colaria."""
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "publicada")
    _add(session_for, a, 5, "final", "final mas nuevo")
    assert ThesisService().latest_shared_published(session_for(b), TICKER).executive_summary == "publicada"


def test_snapshot_shared_layer_filters_published_in_single_and_batch(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "publicada de A")
    _add(session_for, a, 2, "draft", "borrador de A")
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    service = CompanySnapshotService()
    single = service.build(db, company).model_dump(mode="json")
    batch = service.build_many(db, [company])[company.id].model_dump(mode="json")
    for snap in (single, batch):
        assert snap["latest_thesis"]["executive_summary"] == "publicada de A"
        assert snap["latest_thesis"]["status"] == "published"
        assert snap["latest_thesis"]["shared"] is True


def test_snapshot_never_exposes_a_draft_of_another_tenant(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "draft", "borrador de A")
    _add(session_for, a, 2, "final", "final de A")
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    service = CompanySnapshotService()
    assert service._shared_published_theses(db, [company.id]) == {}
    assert service.build(db, company).latest_thesis is None
    assert service.build_many(db, [company])[company.id].latest_thesis is None
    assert service._shared_published_theses(db, []) == {}


# --- (b) shared true/false -------------------------------------------------------------

def test_own_published_thesis_is_not_marked_shared(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "de A")
    _add(session_for, b, 2, "published", "propia de B")
    out = _latest(session_for(b))
    # La propia sigue la puerta normal (sin modelo publicable se archiva el
    # texto); la compartida no se retiene. Se identifica por version.
    assert out["version"] == 2
    assert out["shared"] is False
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    snap = CompanySnapshotService().build(db, company).model_dump(mode="json")
    assert snap["latest_thesis"]["shared"] is False
    batch = CompanySnapshotService().build_many(db, [company])[company.id].model_dump(mode="json")
    assert batch["latest_thesis"]["shared"] is False


def test_latest_workspace_prefers_own_draft_to_shared_publication(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "publicada de A")
    _add(session_for, b, 2, "draft", "borrador propio de B")
    out = _latest(session_for(b))
    assert out["executive_summary"] == "borrador propio de B"
    assert (out["version"], out["status"], out["shared"]) == (2, "draft", False)


def test_shared_payload_hides_private_inputs(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "publicada de A")
    out = _latest(session_for(b))
    assert out["missing_inputs"] == [] and out["inputs_provenance"] == []


# --- (c) 404 sin publicada -------------------------------------------------------------

def test_no_thesis_at_all_is_404(world):
    session_for, (a, b) = world
    with pytest.raises(HTTPException) as exc:
        _latest(session_for(b))
    assert exc.value.status_code == 404 and exc.value.detail == "No thesis for ticker"


def test_unknown_ticker_has_no_shared_thesis(world):
    session_for, (a, b) = world
    assert ThesisService().latest_shared_published(session_for(b), "NOEXISTE") is None


# --- snapshot: respaldo cuando la propia no esta publicada y version mas alta ----------

def test_snapshot_falls_back_to_shared_when_own_latest_is_not_published(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "publicada de A")
    _add(session_for, b, 2, "draft", "borrador propio de B")
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    service = CompanySnapshotService()
    for snap in (
        service.build(db, company).model_dump(mode="json"),
        service.build_many(db, [company])[company.id].model_dump(mode="json"),
    ):
        assert snap["latest_thesis"]["status"] == "published"
        assert snap["latest_thesis"]["shared"] is True
        assert snap["latest_thesis"]["executive_summary"] == "publicada de A"


def test_snapshot_shared_layer_picks_the_highest_published_version(world):
    session_for, (a, b) = world
    _add(session_for, a, 1, "published", "v1")
    _add(session_for, a, 4, "published", "v4")
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    service = CompanySnapshotService()
    assert service._shared_published_theses(db, [company.id])[company.id].executive_summary == "v4"
    assert service.build(db, company).latest_thesis.executive_summary == "v4"


# --- la publicada propia (aunque sea anterior) gana a la compartida ---------------------

def test_own_older_published_beats_the_shared_one_in_latest(world):
    session_for, (a, b) = world
    _add(session_for, b, 1, "published", "propia antigua de B")
    _add(session_for, b, 2, "draft", "borrador reciente de B")
    _add(session_for, a, 4, "published", "publicada mas alta de A")
    out = _latest(session_for(b))
    assert out["shared"] is False
    assert out["executive_summary"] != "publicada mas alta de A"
    assert out["version"] in (1, 2)  # nunca la v4 de A


def test_own_older_published_beats_the_shared_one_in_the_snapshot(world):
    session_for, (a, b) = world
    _add(session_for, b, 1, "published", "propia antigua de B")
    _add(session_for, b, 2, "final", "final reciente de B")
    _add(session_for, a, 4, "published", "publicada mas alta de A")
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    service = CompanySnapshotService()
    for snap in (
        service.build(db, company).model_dump(mode="json"),
        service.build_many(db, [company])[company.id].model_dump(mode="json"),
    ):
        assert snap["latest_thesis"]["shared"] is False
        assert snap["latest_thesis"]["version"] == 1
        assert snap["latest_thesis"]["status"] == "published"


def test_snapshot_shared_when_tenant_has_only_draft_but_workspace_keeps_draft(world):
    session_for, (a, b) = world
    _add(session_for, b, 1, "draft", "solo borrador de B")
    _add(session_for, a, 4, "published", "de A")
    out = _latest(session_for(b))
    assert (out["version"], out["status"], out["shared"]) == (1, "draft", False)
    db = session_for(b)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    service = CompanySnapshotService()
    assert service._published_theses_by_scope(db, [company.id])[1] == {}
    assert service._published_theses_by_scope(db, []) == ({}, {})
    assert service.build(db, company).latest_thesis.shared is True


def test_session_without_tenant_never_owns_a_published_thesis(world):
    session_for, (a, _b) = world
    _add(session_for, a, 4, "published", "de A")
    db = session_for(a)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    db.info.pop("tenant_id")
    service = CompanySnapshotService()
    shared, own = service._published_theses_by_scope(db, [company.id])
    assert own == {}
    assert shared[company.id].version == 4


def test_null_tenant_rows_are_not_own_for_a_session_without_tenant(world):
    session_for, (a, _b) = world
    db = session_for(a)
    company = db.query(Company).filter(Company.ticker == TICKER).one()
    row = ThesisVersion(
        company_id=company.id, version=7, status="published",
        thesis_markdown="# legado", executive_summary="legado sin tenant",
    )
    db.add(row)
    db.commit()
    with db.get_bind().begin() as conn:
        conn.exec_driver_sql("UPDATE thesis_versions SET tenant_id = NULL")
    db.expire_all()
    db.info.pop("tenant_id")
    service = CompanySnapshotService()
    shared, own = service._published_theses_by_scope(db, [company.id])
    assert own == {}
    assert shared[company.id].version == 7
    # con tenant activo, la fila NULL tampoco es propia
    db.info["tenant_id"] = a
    assert service._published_theses_by_scope(db, [company.id])[1] == {}
