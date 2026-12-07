"""EV-5011: la ruta encola recompute_management_alignment con tenant_id Y user_id."""
import pytest

from app.api.routes import companies
from app.core.database import SessionLocal, init_db
from app.seed import seed
from app.services import management_alignment
from app.workers import dramatiq_app


@pytest.fixture
def db():
    init_db()
    seed()
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _pending(monkeypatch, sent):
    monkeypatch.setattr(management_alignment, "read_alignment", lambda db, company: {"status": "pendiente", "reason": "x."})
    monkeypatch.setattr(dramatiq_app, "coalesced_send", lambda actor, **kw: sent.append(kw))


def test_encola_con_tenant_y_user(db, monkeypatch):
    sent = []
    _pending(monkeypatch, sent)
    db.info["tenant_id"], db.info["user_id"] = 7, "u-1"
    data = companies.company_management_alignment("MSFT", db)
    assert len(sent) == 1
    assert sent[0]["tenant_id"] == 7 and sent[0]["user_id"] == "u-1" and isinstance(sent[0]["company_id"], int)
    assert data["reason"] == "x."


@pytest.mark.parametrize("info", [{"tenant_id": 7}, {"user_id": "u-1"}, {"tenant_id": 7, "user_id": ""}])
def test_sin_tenant_o_user_no_encola_y_avisa(db, monkeypatch, info):
    sent = []
    _pending(monkeypatch, sent)
    db.info.pop("tenant_id", None), db.info.pop("user_id", None)
    db.info.update(info)
    data = companies.company_management_alignment("MSFT", db)
    assert sent == []
    assert "No se ha podido encolar" in data["reason"]
