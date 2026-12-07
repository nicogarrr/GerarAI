"""Borrar la cuenta tambien borra los follows AJENOS que apuntan al tenant borrado.

thesis_investor_follows guarda (followed_tenant_id, followed_user_id) del autor
seguido. delete_account purgaba solo por tenant_id (los follows propios) y dejaba
en otros tenants el user_id del usuario borrado (RGPD).
"""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

import app.services.privacy_service as ps
from app.models import Tenant
from app.models.entities import Base, ThesisInvestorFollow
from app.services.privacy_service import DELETE_CONFIRMATION, PrivacyService


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _follows(engine):
    with Session(engine) as s:
        return s.execute(
            text(
                "SELECT tenant_id, user_id, followed_tenant_id, followed_user_id FROM thesis_investor_follows ORDER BY id"
            )
        ).all()


@pytest.fixture
def stubbed(engine, monkeypatch):
    monkeypatch.setattr(ps, "engine", engine)
    monkeypatch.setattr(ps, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(ps.DocumentStore, "delete", lambda self, uri: True)
    monkeypatch.setattr(ps.DocumentStore, "delete_tenant_prefix", lambda self, tid: 0)
    monkeypatch.setattr(ps.RAGIndex, "delete_tenant_points", lambda self, tid: 0)
    monkeypatch.setattr(ps.PrivacyService, "_delete_knowledge_vectors", staticmethod(lambda tid: 0))
    monkeypatch.setattr(ps, "purge_llm_response_cache", lambda **kw: 0)


def test_delete_account_removes_follows_pointing_at_the_deleted_tenant(engine, stubbed):
    with Session(engine) as s:
        a, b, c = (Tenant(external_id=f"t{i}", name=f"t{i}") for i in (1, 2, 3))
        s.add_all([a, b, c])
        s.flush()
        ids = (a.id, b.id, c.id)
        for t, u, ft, fu in [
            (ids[1], "fb", ids[0], "ua"),  # b sigue a a (a se borra): debe irse
            (ids[0], "ua", ids[2], "uc"),  # a sigue a c: propio de a, se va por tenant_id
            (ids[1], "fb", ids[2], "uc"),  # b sigue a c: debe quedarse
        ]:
            s.add(ThesisInvestorFollow(tenant_id=t, user_id=u, followed_tenant_id=ft, followed_user_id=fu))
        s.commit()
        s.info["tenant_id"], s.info["user_id"] = ids[0], "ua"
        out = PrivacyService().delete_account(s, confirmation=DELETE_CONFIRMATION)
    assert _follows(engine) == [(ids[1], "fb", ids[2], "uc")]
    # El informe cuenta la fila propia (a->c) y la ajena (b->a).
    assert out["tables"]["thesis_investor_follows"] == 2


def test_delete_account_without_incoming_follows_leaves_no_follow_entry(engine, stubbed):
    with Session(engine) as s:
        a, c = Tenant(external_id="t1", name="t1"), Tenant(external_id="t3", name="t3")
        s.add_all([a, c])
        s.flush()
        s.info["tenant_id"], s.info["user_id"] = a.id, "ua"
        out = PrivacyService().delete_account(s, confirmation=DELETE_CONFIRMATION)
    assert "thesis_investor_follows" not in out["tables"]
