"""Ramas de thesis_approval_service no cubiertas por los tests de flujo.

Cada test fija un comportamiento observable (texto del mensaje, filtrado de
updates, guardas del gate, errores que no deben filtrar el token ni romper).
"""

from types import SimpleNamespace
from unittest import mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, ThesisVersion
from app.services import thesis_approval_service as ap


@pytest.fixture(autouse=True)
def _no_knowledge_sync():
    with mock.patch("app.services.thesis_knowledge_sync.sync_thesis_knowledge", return_value={"state": "x"}):
        yield


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _thesis(db, status="final", version=1, ticker="POOL"):
    company = db.query(Company).filter_by(ticker=ticker).one_or_none()
    if company is None:
        company = Company(
            ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD", sector="s", industry="i",
            company_type="holding", valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
        )
        db.add(company)
        db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=version, status=status,
        thesis_markdown="# Tesis\n\nIngresos reportados con margen estable y caja positiva.",
        executive_summary="Resumen con contenido real suficiente para decidir.",
        rating="watch",
    )
    db.add(thesis)
    db.commit()
    return thesis


# --- texto del mensaje ------------------------------------------------------

def test_approval_text_without_summary_has_no_blank_summary_block():
    text = ap.build_approval_text("pool", 3, "final")
    assert text.splitlines()[0] == "Nueva tesis POOL v3 pendiente de aprobación"
    assert text.splitlines()[1] == "Estado actual: final"
    assert text.count("\n\n") == 1  # solo el hueco antes de la linea de botones


def test_approval_text_strips_summary_and_respects_the_telegram_limit():
    text = ap.build_approval_text("POOL", 1, "final", "  resumen corto  ")
    assert "\n\nresumen corto\n\n" in text
    long_text = ap.build_approval_text("POOL", 1, "final", "x" * 10_000)
    assert len(long_text) <= ap.TELEGRAM_TEXT_LIMIT - 6


# --- filtrado de updates ----------------------------------------------------

def test_iter_callback_decisions_ignores_everything_that_is_not_a_valid_callback():
    assert ap.iter_callback_decisions("no-json") == []
    assert ap.iter_callback_decisions({"result": "x"}) == []
    good = {"update_id": 5, "callback_query": {"id": "q1", "data": f"thesis:approve:{7}"}}
    payload = {"result": [
        "basura",
        {"update_id": 1},
        {"update_id": 2, "callback_query": "no-dict"},
        {"update_id": 3, "callback_query": {"id": "q", "data": "otra:cosa:1"}},
        {"update_id": "x", "callback_query": {"id": "q", "data": "thesis:approve:1"}},
        good,
    ]}
    assert ap.iter_callback_decisions(payload) == [
        {"update_id": 5, "callback_query_id": "q1", "decision": "approve", "thesis_id": 7}
    ]


# --- guardas del gate ---------------------------------------------------------

def test_unknown_status_is_not_approvable_and_stays_unchanged(db):
    thesis = _thesis(db, status="archived")
    with pytest.raises(ValueError, match="not an approvable state"):
        ap.apply_approval_decision(db, thesis.id, "approve")
    db.refresh(thesis)
    assert thesis.status == "archived"


def test_only_the_latest_version_can_be_approved(db):
    old = _thesis(db, version=1)
    _thesis(db, version=2)
    with pytest.raises(ValueError, match="stale"):
        ap.apply_approval_decision(db, old.id, "approve")
    db.refresh(old)
    assert old.status == "final"


def test_unknown_decision_and_unknown_thesis_raise(db):
    with pytest.raises(ValueError, match="Unknown approval decision"):
        ap.apply_approval_decision(db, 1, "maybe")
    with pytest.raises(ValueError, match="Unknown thesis id"):
        ap.apply_approval_decision(db, 999, "approve")


def test_approval_without_company_publishes_but_reports_no_knowledge_sync(db):
    thesis = _thesis(db)
    thesis.company_id = 987654  # sqlite no impone la FK: empresa huerfana
    db.commit()
    out: dict = {}
    result = ap.apply_approval_decision(db, thesis.id, "approve", out=out)
    assert result.status == "published"
    assert "knowledge_sync" not in out


def test_approval_reports_the_real_knowledge_sync_result(db):
    thesis = _thesis(db)
    out: dict = {}
    ap.apply_approval_decision(db, thesis.id, "approve", out=out)
    assert out["knowledge_sync"] == {"state": "x"}


# --- hook y poller: nunca rompen ni filtran el token --------------------------

def test_maybe_request_returns_none_when_disabled_or_when_sending_raises(db, monkeypatch):
    thesis = _thesis(db)
    monkeypatch.setattr(ap, "get_settings", lambda: SimpleNamespace(telegram_approval_enabled=False))
    assert ap.maybe_request_thesis_approval(db, thesis, "POOL") is None
    monkeypatch.setattr(ap, "get_settings", lambda: SimpleNamespace(telegram_approval_enabled=True))
    with mock.patch.object(ap, "send_thesis_approval_request", side_effect=RuntimeError("boom")):
        assert ap.maybe_request_thesis_approval(db, thesis, "POOL") is None
    with mock.patch.object(ap, "send_thesis_approval_request", return_value={"status": "failed"}):
        assert ap.maybe_request_thesis_approval(db, thesis, "POOL") is None
    with mock.patch.object(ap, "send_thesis_approval_request", return_value={"status": "delivered", "thesis_id": 1}):
        assert ap.maybe_request_thesis_approval(db, thesis, "POOL") == {"status": "delivered", "thesis_id": 1}


class _Client:
    def __init__(self, **_kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_answer_callback_ignores_bad_ids_and_swallows_network_errors():
    class Boom(_Client):
        posts = 0

        def post(self, *a, **k):
            Boom.posts += 1
            raise RuntimeError("red caida")

    client = Boom()
    for bad in (None, "", 123):
        ap._answer_callback(client, "https://x", "tok", bad, "hola")  # noqa: SLF001
    assert Boom.posts == 0  # id invalido: ni siquiera llama a la red
    ap._answer_callback(client, "https://x", "tok", "q1", "hola")  # noqa: SLF001
    assert Boom.posts == 1  # el error de red se traga: la decision ya estaba guardada


def _settings(**kw):
    base = dict(
        telegram_enabled=True, telegram_approval_enabled=True, telegram_bot_token="123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw",
        telegram_chat_id="1", telegram_api_base_url="https://api.telegram.org",
        telegram_timeout_seconds=5, telegram_approval_state_path="unused",
    )
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("override", [{"telegram_enabled": False}, {"telegram_bot_token": ""}, {"telegram_chat_id": ""}])
def test_poll_without_credentials_does_not_touch_the_network(db, tmp_path, monkeypatch, override):
    def no_network(*a, **k):
        raise AssertionError("no debe abrir cliente HTTP")

    monkeypatch.setattr(ap.httpx, "Client", no_network)
    result = ap.poll_telegram_approvals_once(db, _settings(**override), state_path=tmp_path / "o")
    assert result["status"] == "not_configured"
    assert result["processed"] == 0


def test_poll_network_failure_is_reported_without_leaking_the_token(db, tmp_path, monkeypatch):
    class Failing(_Client):
        def get(self, url, **_k):
            raise RuntimeError(f"fallo en {url}")

    monkeypatch.setattr(ap.httpx, "Client", Failing)
    result = ap.poll_telegram_approvals_once(db, _settings(), state_path=tmp_path / "o")
    assert result["status"] == "failed"
    assert "RuntimeError" in result["error"]
    assert "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw" not in result["error"]
    assert not (tmp_path / "o").exists()  # sin updates no se escribe offset


def test_poll_skips_non_dict_updates_and_updates_without_callback(db, tmp_path, monkeypatch):
    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"result": ["basura", {"update_id": "x"}, {"update_id": 9}, {"update_id": 10, "callback_query": "no"}]}

    class Ok(_Client):
        def get(self, *a, **k):
            return Resp()

    monkeypatch.setattr(ap.httpx, "Client", Ok)
    state = tmp_path / "o"
    result = ap.poll_telegram_approvals_once(db, _settings(), state_path=state)
    assert result["status"] == "ok"
    assert result["skipped"] == 2 and result["processed"] == 0
    assert result["last_update_id"] == 10
    assert state.read_text() == "11"
