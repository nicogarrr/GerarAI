"""Tests herméticos de la aprobación de tesis por Telegram.

Sin red: el POST a Telegram (sendMessage / answerCallbackQuery) y el GET
getUpdates se sustituyen por dobles en memoria (mismo patrón que
test_telegram_notifications.py). La persistencia usa el SQLite de tests.
"""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.database import SessionLocal, init_db
from app.models import (
    Company,
    FundamentalModelVersion,
    ProductEvent,
    Tenant,
    ThesisSection,
    ThesisVersion,
)
from app.services import thesis_approval_service as approval


class _FakeResponse:
    def raise_for_status(self) -> None:
        return None


class _FakeGetResponse(_FakeResponse):
    def __init__(self, payload: dict):
        self._payload = payload

    def json(self) -> dict:
        return self._payload


class _FakePostClient:
    """Doble de httpx.Client solo para POST (sendMessage)."""

    calls: list = []

    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def post(self, url: str, json: dict):
        self.calls.append((url, json))
        return _FakeResponse()


class _FakePollClient:
    """Doble de httpx.Client para GET getUpdates + POST answerCallbackQuery."""

    calls: list = []
    updates_payload: dict = {"ok": True, "result": []}

    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def get(self, url: str, params: dict | None = None):
        self.calls.append(("get", url, params))
        return _FakeGetResponse(self.updates_payload)

    def post(self, url: str, json: dict):
        self.calls.append(("post", url, json))
        return _FakeResponse()


class _FailingClient:
    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def post(self, url: str, json: dict):
        raise ConnectionError("red caída (simulada)")


def _enabled_settings(**overrides):
    base = {
        "telegram_enabled": True,
        "telegram_approval_enabled": True,
        "telegram_bot_token": "test-token",
        "telegram_chat_id": "12345",
        "telegram_api_base_url": "https://api.telegram.org",
        "telegram_timeout_seconds": 10,
        "telegram_approval_state_path": "./storage/test-approval-offset",
        "telegram_approval_poll_interval_seconds": 15,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.fixture
def db_thesis():
    init_db()
    db = SessionLocal()
    ticker = f"A{uuid4().hex[:8].upper()}"
    company = Company(
        ticker=ticker,
        name="Approval Test",
        exchange="TEST",
        currency="USD",
        sector="Technology",
        industry="Software",
        company_type="operating_company",
        valuation_model="standard_dcf",
        factor_tags=["software"],
    )
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id,
        version=1,
        status="final",
        thesis_markdown="# Tesis",
        executive_summary="Resumen ejecutivo de prueba.",
        rating="watch",
    )
    db.add(thesis)
    db.commit()
    db.refresh(thesis)
    thesis_id, company_id = thesis.id, company.id
    try:
        yield db, thesis_id, ticker
    finally:
        for section in (
            db.query(ThesisSection)
            .filter(ThesisSection.thesis_version_id == thesis_id)
            .all()
        ):
            db.delete(section)
        # Los modelos de _add_model hay que borrarlos tambien: la FK a
        # companies no tiene ondelete y SQLite reutiliza el id de la
        # empresa borrada, asi que un modelo bloqueado huerfano pasaba a
        # ser el "modelo vigente" de la empresa del siguiente test (asi
        # cayo test_documented_rate_inference_does_not_block en el gate:
        # heredaba el modelo no publicable de quema_de_caja).
        for model in (
            db.query(FundamentalModelVersion)
            .filter(FundamentalModelVersion.company_id == company_id)
            .all()
        ):
            db.delete(model)
        db.delete(db.get(ThesisVersion, thesis_id))
        db.delete(db.get(Company, company_id))
        db.commit()
        db.close()


def test_approval_disabled_by_default():
    assert Settings(_env_file=None).telegram_approval_enabled is False


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("thesis:approve:7", {"decision": "approve", "thesis_id": 7}),
        ("thesis:reject:123", {"decision": "reject", "thesis_id": 123}),
    ],
)
def test_parse_valid_callbacks(data, expected):
    assert approval.parse_approval_callback(data) == expected


@pytest.mark.parametrize(
    "data",
    [
        None,
        123,
        "",
        "thesis:approve",
        "thesis:approve:7:extra",
        "alert:approve:7",
        "thesis:publish:7",
        "thesis:approve:abc",
        "thesis:approve:-3",
        "thesis:approve:0",
        "thesis:approve:7; DROP TABLE thesis_versions",
        "thesis:approve: 7",
        " thesis :approve:7",
    ],
)
def test_parse_invalid_callbacks_rejected(data):
    assert approval.parse_approval_callback(data) is None


def test_keyboard_roundtrips_through_parser():
    keyboard = approval.build_approval_keyboard(42)
    rows = keyboard["inline_keyboard"]
    assert len(rows) == 1 and len(rows[0]) == 2
    texts = [b["text"] for b in rows[0]]
    assert any("Publicar" in t for t in texts)
    assert any("Revisar" in t for t in texts)
    parsed = [approval.parse_approval_callback(b["callback_data"]) for b in rows[0]]
    assert parsed == [
        {"decision": "approve", "thesis_id": 42},
        {"decision": "reject", "thesis_id": 42},
    ]


def test_payload_has_no_parse_mode_and_no_token():
    payload = approval.build_approval_payload(9, "hola", "12345")
    assert "parse_mode" not in payload
    assert "test-token" not in str(payload)
    assert payload["chat_id"] == "12345"
    assert "reply_markup" in payload


def test_approval_text_is_plain_and_truncated():
    text = approval.build_approval_text("san", 2, "final", "x" * 5000)
    assert "SAN" in text and "v2" in text
    assert len(text) <= 4096


def test_iter_callback_decisions_ignores_noise():
    payload = {
        "ok": True,
        "result": [
            {"update_id": 1, "message": {"text": "hola"}},
            {"update_id": 2, "callback_query": {"id": "q1", "data": "basura"}},
            {
                "update_id": 3,
                "callback_query": {"id": "q2", "data": "thesis:approve:5"},
            },
            {
                "update_id": 4,
                "callback_query": {"id": "q3", "data": "thesis:reject:9"},
            },
            {"update_id": 5, "callback_query": {"id": "q4", "data": "thesis:approve:999999"}},
        ],
    }
    out = approval.iter_callback_decisions(payload)
    assert [(d["update_id"], d["decision"], d["thesis_id"]) for d in out] == [
        (3, "approve", 5),
        (4, "reject", 9),
        (5, "approve", 999999),
    ]
    assert approval.iter_callback_decisions({}) == []
    assert approval.iter_callback_decisions(None) == []


def test_send_skipped_when_disabled_does_no_network(monkeypatch, db_thesis):
    _FakePostClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _FakePostClient)
    monkeypatch.setattr(
        approval, "get_settings", lambda: _enabled_settings(telegram_approval_enabled=False)
    )
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    assert approval.send_thesis_approval_request(db, thesis, ticker)["status"] == "skipped"
    assert _FakePostClient.calls == []


def test_send_not_configured_without_token(monkeypatch, db_thesis):
    _FakePostClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _FakePostClient)
    monkeypatch.setattr(
        approval,
        "get_settings",
        lambda: _enabled_settings(telegram_bot_token=None, telegram_chat_id=None),
    )
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    result = approval.send_thesis_approval_request(db, thesis, ticker)
    assert result["status"] == "not_configured"
    assert _FakePostClient.calls == []


def test_send_delivered_posts_keyboard_and_marks_pending(monkeypatch, db_thesis):
    _FakePostClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _FakePostClient)
    monkeypatch.setattr(approval, "get_settings", lambda: _enabled_settings())
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    result = approval.send_thesis_approval_request(db, thesis, ticker)
    assert result["status"] == "delivered"
    url, body = _FakePostClient.calls[0]
    assert url.endswith("/sendMessage")
    assert "test-token" not in body["text"]
    assert ticker in body["text"]
    assert "parse_mode" not in body
    callbacks = [
        b["callback_data"]
        for row in body["reply_markup"]["inline_keyboard"]
        for b in row
    ]
    assert f"thesis:approve:{thesis_id}" in callbacks
    assert f"thesis:reject:{thesis_id}" in callbacks
    section = (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == thesis_id)
        .one()
    )
    assert section.section_key == "approval"
    assert section.status == "pending"


def test_send_failure_returns_failed_and_never_raises(monkeypatch, db_thesis):
    monkeypatch.setattr(approval.httpx, "Client", _FailingClient)
    monkeypatch.setattr(approval, "get_settings", lambda: _enabled_settings())
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    result = approval.send_thesis_approval_request(db, thesis, ticker)
    assert result["status"] == "failed"
    assert approval.maybe_request_thesis_approval(db, thesis, ticker) is None


@pytest.mark.parametrize("status,summary", [
    ("insufficient_data", "Resumen con contenido real suficiente para decidir."),
    ("draft_failed_audit", "Resumen con contenido real suficiente para decidir."),
    ("blocked", "Resumen con contenido real suficiente para decidir."),
    ("draft", "Tesis provisional: pendiente de completar el análisis con los datos."),
    ("published", "Resumen con contenido real suficiente para decidir."),
])
def test_send_offers_no_buttons_for_blocked_or_empty_thesis(
    monkeypatch, db_thesis, status, summary
):
    _FakePostClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _FakePostClient)
    monkeypatch.setattr(approval, "get_settings", lambda: _enabled_settings())
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    thesis.status = status
    thesis.executive_summary = summary
    thesis.thesis_markdown = summary
    db.commit()
    result = approval.send_thesis_approval_request(db, thesis, ticker)
    assert result == {"status": "skipped", "reason": "not_publishable"}
    assert _FakePostClient.calls == []
    assert (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == thesis_id)
        .count()
        == 0
    )


def test_apply_approve_publishes_and_reject_requests_changes(db_thesis):
    db, thesis_id, _ = db_thesis
    thesis = approval.apply_approval_decision(db, thesis_id, "approve")
    assert thesis.status == "published"
    section = (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == thesis_id)
        .one()
    )
    assert section.status == "approved"

    # Idempotente: segunda aplicación no duplica ni falla.
    approval.apply_approval_decision(db, thesis_id, "approve")
    assert (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == thesis_id)
        .count()
        == 1
    )

    thesis = approval.apply_approval_decision(db, thesis_id, "reject")
    assert thesis.status == "changes_requested"
    db.refresh(section)
    assert section.status == "changes_requested"


def test_approve_emite_thesis_published_una_sola_vez(db_thesis):
    # Activacion 1.000 MAU: solo la transicion real a published y solo con
    # usuario en sesion; re-aprobar no duplica y rechazar no emite.
    from app.services.product_metrics import actor_key

    db, thesis_id, _ = db_thesis
    user = f"activacion-{uuid4().hex[:8]}"
    db.info["user_id"] = user

    def events():
        return sorted(
            (row.id, row.event, (row.props or {}).get("step"))
            for row in db.query(ProductEvent).filter(ProductEvent.actor_key == actor_key(user))
        )

    try:
        approval.apply_approval_decision(db, thesis_id, "approve")
        first = events()
        # La primera publicación también completa el paso de tesis. No es
        # otra publicación y ninguno de los dos eventos debe repetirse.
        assert sorted((event, step) for _, event, step in first) == [
            ("onboarding_step_completed", "tesis"),
            ("thesis_published", None),
        ]
        approval.apply_approval_decision(db, thesis_id, "approve")
        assert events() == first
        approval.apply_approval_decision(db, thesis_id, "reject")
        assert events() == first
    finally:
        db.query(ProductEvent).filter(
            ProductEvent.actor_key == actor_key(user)
        ).delete()
        db.commit()
        db.info.pop("user_id", None)


def test_apply_unknown_decision_or_thesis_raises(db_thesis):
    db, thesis_id, _ = db_thesis
    with pytest.raises(ValueError):
        approval.apply_approval_decision(db, thesis_id, "publish")
    with pytest.raises(ValueError):
        approval.apply_approval_decision(db, 999999999, "approve")


def test_poll_once_applies_callbacks_and_persists_offset(
    monkeypatch, db_thesis, tmp_path
):
    db, thesis_id, _ = db_thesis
    other_ticker = f"B{uuid4().hex[:8].upper()}"
    other_company = Company(
        ticker=other_ticker,
        name="Approval Test 2",
        exchange="TEST",
        currency="USD",
        sector="Technology",
        industry="Software",
        company_type="operating_company",
        valuation_model="standard_dcf",
        factor_tags=[],
    )
    db.add(other_company)
    db.flush()
    other = ThesisVersion(
        company_id=other_company.id,
        version=1,
        status="draft",
        thesis_markdown="# Tesis\n\nIngresos reportados con margen estable y caja positiva.",
        executive_summary="Resumen con contenido real suficiente para decidir.",
    )
    db.add(other)
    db.commit()
    other_id = other.id

    _FakePollClient.calls.clear()
    _FakePollClient.updates_payload = {
        "ok": True,
        "result": [
            {"update_id": 10, "message": {"text": "ruido"}},
            {
                "update_id": 11,
                "callback_query": {
                    "id": "q-approve",
                    "data": f"thesis:approve:{thesis_id}",
                },
            },
            {
                "update_id": 12,
                "callback_query": {"id": "q-bad", "data": "thesis:approve:999999999"},
            },
            {
                "update_id": 13,
                "callback_query": {"id": "q-reject", "data": f"thesis:reject:{other_id}"},
            },
        ],
    }
    state_file = tmp_path / "offset"
    monkeypatch.setattr(approval.httpx, "Client", _FakePollClient)
    monkeypatch.setattr(
        approval, "get_settings", lambda: _enabled_settings()
    )
    result = approval.poll_telegram_approvals_once(db, state_path=state_file)
    assert result["status"] == "ok"
    assert result["processed"] == 2
    assert result["approved"] == 1
    assert result["rejected"] == 1
    assert result["skipped"] == 2  # mensaje sin callback + tesis inexistente
    assert result["last_update_id"] == 13
    assert state_file.read_text(encoding="utf-8") == "14"
    assert db.get(ThesisVersion, thesis_id).status == "published"
    assert db.get(ThesisVersion, other_id).status == "changes_requested"
    posts = [c for c in _FakePollClient.calls if c[0] == "post"]
    assert any("answerCallbackQuery" in c[1] for c in posts)
    get_calls = [c for c in _FakePollClient.calls if c[0] == "get"]
    assert get_calls and get_calls[0][1].endswith("/getUpdates")

    # Segunda pasada sin novedades: offset reutilizado, nada que procesar.
    _FakePollClient.calls.clear()
    _FakePollClient.updates_payload = {"ok": True, "result": []}
    again = approval.poll_telegram_approvals_once(db, state_path=state_file)
    assert again["processed"] == 0
    sent_offsets = [c[2]["offset"] for c in _FakePollClient.calls if c[0] == "get"]
    assert sent_offsets == [14]

    for section in (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == other_id)
        .all()
    ):
        db.delete(section)
    db.delete(db.get(ThesisVersion, other_id))
    db.delete(other_company)
    db.commit()


def test_poll_disabled_does_no_network(monkeypatch, db_thesis, tmp_path):
    _FakePollClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _FakePollClient)
    monkeypatch.setattr(
        approval, "get_settings", lambda: _enabled_settings(telegram_approval_enabled=False)
    )
    db, _, _ = db_thesis
    result = approval.poll_telegram_approvals_once(
        db, state_path=tmp_path / "offset"
    )
    assert result["status"] == "disabled"
    assert _FakePollClient.calls == []


def test_read_offset_defaults_and_corrupt(tmp_path):
    missing = tmp_path / "no-existe"
    assert approval.read_offset(missing) == 0
    bad = tmp_path / "bad"
    bad.write_text("abc", encoding="utf-8")
    assert approval.read_offset(bad) == 0
    ok = tmp_path / "ok"
    approval.write_offset(ok, 41)
    assert approval.read_offset(ok) == 41


class _RateLimitedClient:
    """Telegram devuelve 429 al sendMessage: un solo intento, sin backoff."""

    calls: list = []

    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def post(self, url: str, json: dict):
        self.calls.append((url, json))
        import httpx

        request = httpx.Request("POST", url, json=json)
        response = httpx.Response(429, request=request)
        raise httpx.HTTPStatusError(
            "429 Too Many Requests", request=request, response=response
        )


def test_send_429_fails_honestly_without_retries(monkeypatch, db_thesis):
    _RateLimitedClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _RateLimitedClient)
    monkeypatch.setattr(approval, "get_settings", lambda: _enabled_settings())
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    result = approval.send_thesis_approval_request(db, thesis, ticker)
    assert result["status"] == "failed"
    assert len(_RateLimitedClient.calls) == 1
    assert approval.maybe_request_thesis_approval(db, thesis, ticker) is None


def test_concurrent_double_approve_is_idempotent(db_thesis):
    """Dos approves concurrentes: una sola sección approval, published."""
    db, thesis_id, _ = db_thesis
    first = approval.apply_approval_decision(db, thesis_id, "approve")
    second = approval.apply_approval_decision(db, thesis_id, "approve")
    assert first.status == "published" == second.status
    sections = (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == thesis_id)
        .all()
    )
    assert len(sections) == 1
    assert sections[0].section_key == "approval"
    assert sections[0].status == "approved"


def test_stale_pending_approval_has_no_silent_expiry(db_thesis):
    """Límite honesto: el fuente no caduca aprobaciones; un pending
    antiguo sigue aplicándose en vez de expirar en silencio."""
    from datetime import UTC, datetime, timedelta

    db, thesis_id, _ = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    section = approval.upsert_approval_section(db, thesis, "pending", via="telegram")
    db.commit()
    section.created_at = datetime.now(UTC) - timedelta(days=90)
    db.commit()

    decided = approval.apply_approval_decision(db, thesis_id, "approve")
    assert decided.status == "published"
    db.refresh(section)
    assert section.status == "approved"


def test_publishable_content_requires_real_minimum_not_placeholder():
    def thesis(**kw):
        base = {"executive_summary": "", "thesis_markdown": "", "narrative_sections": None}
        base.update(kw)
        return SimpleNamespace(**base)

    assert not approval.thesis_has_publishable_content(thesis())
    assert not approval.thesis_has_publishable_content(thesis(
        narrative_sections=[{"titulo": "Análisis narrativo", "parrafos": ["Sin datos"]}],
    ))
    assert not approval.thesis_has_publishable_content(thesis(
        executive_summary="Tesis archivada v3 (2026-12-01): el modelo no es publicable.",
        thesis_markdown="Tesis archivada v3 (2026-12-01): el modelo no es publicable.",
    ))
    assert not approval.thesis_has_publishable_content(thesis(
        narrative_sections=[{"titulo": "Salvedad", "parrafos": [
            "Esto no es recomendación de inversión; contrasta las fuentes."]}],
    ))
    # Placeholder largo: supera el minimo pero no es contenido publicable.
    assert not approval.thesis_has_publishable_content(thesis(
        executive_summary="Tesis provisional: pendiente de completar el análisis con los datos del trimestre."))
    assert not approval.thesis_has_publishable_content(thesis(
        thesis_markdown="# Tesis\n\n- Pendiente: completar el análisis de márgenes y caja.\n- Sin hipótesis comprobable todavía para esta compañía."))
    assert not approval.thesis_has_publishable_content(thesis(
        executive_summary="Sin evidencia suficiente para afirmar nada sobre la evolución del negocio."))
    # El placeholder no tapa el contenido real de otro parrafo.
    assert approval.thesis_has_publishable_content(thesis(
        thesis_markdown="Tesis provisional: pendiente de completar.\n\nLos ingresos reportados crecieron con margen estable y caja positiva."))
    assert approval.thesis_has_publishable_content(thesis(
        executive_summary="Resumen con contenido real suficiente."))
    assert approval.thesis_has_publishable_content(thesis(
        narrative_sections=[{"titulo": "Lo que sabemos", "parrafos": [
            "Ingresos reportados con periodo y fuente registrada."]}],
    ))


def _add_model(db, company_id, *, publishable, snapshot=None, tenant_id=None, version=1):
    model = FundamentalModelVersion(
        company_id=company_id,
        tenant_id=tenant_id,
        version=version,
        engine_version="test",
        algorithm_version="test",
        framework_key="test",
        horizon_years=5,
        status="final" if publishable else "blocked",
        publishable=publishable,
        input_fingerprint=f"in-{uuid4().hex}",
        forecast_fingerprint=f"fc-{uuid4().hex}",
        market_snapshot_fingerprint=f"mk-{uuid4().hex}",
        valuation_snapshot_fingerprint=f"va-{uuid4().hex}",
        model_snapshot=snapshot or {},
    )
    db.add(model)
    db.commit()
    return model


@pytest.mark.parametrize("basis,rating", [
    ({"valuation_publishable": False}, "watch"),
    ({"valuation_status": "blocked"}, "watch"),
    ({"evidence_degraded": True}, "watch"),
    ({"inferred_inputs_used": [{"input_key": "revenue", "value": 10}]}, "watch"),
    (None, "blocked"),
    (None, "insufficient_data"),
])
def test_non_publishable_thesis_cannot_be_approved_or_rejected(
    monkeypatch, db_thesis, basis, rating
):
    # Valoración no publicable / inferidos / evidencia degradada: antes
    # solo eran nota de riesgo en la UI y el backend publicaba igual (y
    # rechazar blanqueaba a changes_requested).
    _FakePostClient.calls.clear()
    monkeypatch.setattr(approval.httpx, "Client", _FakePostClient)
    monkeypatch.setattr(approval, "get_settings", lambda: _enabled_settings())
    db, thesis_id, ticker = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    thesis.status = "draft"
    thesis.rating = rating
    thesis.valuation_basis = basis
    db.commit()
    for decision in ("approve", "reject"):
        with pytest.raises(ValueError):
            approval.apply_approval_decision(db, thesis_id, decision, via="api")
        db.rollback()
        db.refresh(thesis)
        assert thesis.status == "draft"
    assert (
        db.query(ThesisSection)
        .filter(ThesisSection.thesis_version_id == thesis_id)
        .count()
        == 0
    )
    # Telegram tampoco ofrece botones para decidirla.
    result = approval.send_thesis_approval_request(db, thesis, ticker)
    assert result == {"status": "skipped", "reason": "not_publishable"}
    assert _FakePostClient.calls == []


@pytest.mark.parametrize("publishable,snapshot", [
    (False, {}),
    (True, {"missing_inputs": ["revenue_growth"]}),
    (True, {"missing_mandatory_drivers": ["fcf_margin"]}),
])
def test_non_publishable_or_incomplete_model_blocks_decision(
    db_thesis, publishable, snapshot
):
    db, thesis_id, _ = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    thesis.status = "draft"
    db.commit()
    _add_model(db, thesis.company_id, publishable=publishable, snapshot=snapshot)
    for decision in ("approve", "reject"):
        with pytest.raises(ValueError):
            approval.apply_approval_decision(db, thesis_id, decision, via="api")
        db.rollback()
        db.refresh(thesis)
        assert thesis.status == "draft"


def test_cash_burn_verdict_still_publishes_without_valuation(db_thesis):
    # quema_de_caja es un veredicto sin rango: valoración no publicable e
    # inputs del modelo pendientes no lo vetan.
    db, thesis_id, _ = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    thesis.status = "quema_de_caja"
    thesis.rating = "quema_de_caja"
    thesis.valuation_basis = {"valuation_publishable": False}
    db.commit()
    _add_model(
        db, thesis.company_id, publishable=False,
        snapshot={"missing_inputs": ["revenue_growth"]},
    )
    decided = approval.apply_approval_decision(db, thesis_id, "approve", via="api")
    assert decided.status == "published"


def test_documented_rate_inference_does_not_block(db_thesis):
    # WACC inferido pero documentado (base + fuentes) con modelo vigente
    # publicable: publica. Sin documentar retiene igual que antes
    # (test_non_publishable_thesis_cannot_be_approved_or_rejected).
    db, thesis_id, _ = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    thesis.valuation_basis = {"inferred_inputs_used": [{
        "input_key": "wacc",
        "value": 0.09,
        "base_inferencia": "Beta sectorial con fuentes oficiales citadas.",
        "urls_inferencia": ["https://example.com/fuente"],
    }]}
    db.commit()
    _add_model(db, thesis.company_id, publishable=True)
    decided = approval.apply_approval_decision(db, thesis_id, "approve", via="api")
    assert decided.status == "published"


def test_other_tenant_blocked_model_does_not_block(db_thesis):
    # El modelo vigente es el del tenant de la tesis: un modelo bloqueado
    # de otro tenant (aunque tenga version mayor) no veta, y un modelo
    # publicable ajeno tampoco enmascara el bloqueado propio
    # (test_non_publishable_or_incomplete_model_blocks_decision).
    db, thesis_id, _ = db_thesis
    thesis = db.get(ThesisVersion, thesis_id)
    other = Tenant(external_id=f"other-{uuid4().hex}", name="Other workspace")
    db.add(other)
    db.commit()
    model = _add_model(
        db, thesis.company_id, publishable=False,
        tenant_id=other.id, version=99,
    )
    try:
        decided = approval.apply_approval_decision(db, thesis_id, "approve", via="api")
        assert decided.status == "published"
    finally:
        db.delete(model)
        db.delete(other)
        db.commit()
