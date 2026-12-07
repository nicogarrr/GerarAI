"""Barrido adversarial de aislamiento entre tenants: rutas aun no sondeadas.

Complementa a test_cross_tenant_probes.py / _probes_by_id.py /
_new_endpoints.py / test_tax_report_cross_tenant.py cubriendo los huecos que
quedaban: PDF de cartera por id, declarante fiscal, research-sessions y
memory-items de /api/memory, enlaces publicos de tesis (share), comentarios
de tesis ajenos, noticias por id (second-order / translation), baja de
suscripciones push, preferencias de email y suscripciones de Telegram.

Patron: el tenant A siembra cada recurso (por API firmada o directo en BD con
su tenant_id real) y el tenant B intenta leerlo, modificarlo, borrarlo o
accionarlo. Ninguna sonda de B puede tener exito (2xx) y, al final, el
recurso de A debe seguir intacto y visible solo para A.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import (
    AlertSubscription,
    Company,
    EmailPreference,
    NewsEvent,
    Tenant,
    ThesisComment,
    ThesisShareLink,
    ThesisVersion,
)
from app.models.entities import PushSubscription, TelegramChatBinding
from app.services.web_push import endpoint_hash
from tests.auth_helpers import auth_settings, bound_headers, signed_request

SECRET = "cross-tenant-sweep-secret-with-at-least-32-ch"


def _no_network(monkeypatch) -> None:
    import socket

    real = socket.create_connection

    def local_only(address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise OSError(f"network disabled in tenant sweep: {host}")
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", local_only)
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "testserver")


@pytest.fixture()
def env(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app.broker, "enqueue", lambda message, delay=None: message)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app, raise_server_exceptions=False)

    def call(tenant: str, method: str, path: str, json_body=None, params=None, headers=None, user=None):
        return signed_request(
            client, SECRET, f"{tenant}-{suffix}", user or f"user-{tenant}-{suffix}",
            method, path, json_body=json_body, params=params, headers=headers,
        )

    ensured = call("a", "POST", "/api/companies/ensure", {"ticker": "MSFT"})
    assert ensured.status_code in (200, 201), ensured.text

    def tenant_id(tenant: str) -> int:
        with SessionLocal() as db:
            row = db.scalar(select(Tenant).where(Tenant.external_id == f"{tenant}-{suffix}"))
            assert row is not None
            return row.id

    def company_id() -> int:
        with SessionLocal() as db:
            row = db.scalar(select(Company).where(Company.ticker == "MSFT"))
            assert row is not None
            return row.id

    return {"call": call, "client": client, "suffix": suffix,
            "tenant_id": tenant_id, "company_id": company_id}


def _assert_denied(response, what: str) -> None:
    assert response.status_code >= 400, (
        f"cross-tenant {what} succeeded: {response.status_code} {response.text[:300]}"
    )
    assert response.status_code < 500, (
        f"cross-tenant {what} crashed: {response.status_code} {response.text[:300]}"
    )


def _seed_transaction(call) -> int:
    created = call("a", "POST", "/api/portfolio/transactions", {
        "ticker": "MSFT", "action": "buy", "quantity": 3, "price": 100,
        "trade_date": "2024-01-15", "currency": "USD",
    })
    assert created.status_code == 201, created.text
    return created.json()["id"]


# ---------------------------------------------------------------- portfolio


def test_portfolio_pdf_by_id_cross_tenant(env):
    call = env["call"]
    _seed_transaction(call)
    listed = call("a", "GET", "/api/portfolio")
    assert listed.status_code == 200, listed.text
    portfolio_id = listed.json()[0]["id"]

    own = call("a", "GET", f"/api/portfolio/{portfolio_id}/pdf")
    assert own.status_code == 200, own.text
    assert own.content[:5] == b"%PDF-"

    _assert_denied(call("b", "GET", f"/api/portfolio/{portfolio_id}/pdf"), "portfolio pdf")


# ---------------------------------------------------------------- taxes


def test_taxes_declarant_cross_tenant(env):
    call = env["call"]
    nif_a = f"X{env['suffix'][:7].upper()}"
    written = call("a", "PUT", "/api/taxes/declarant", {
        "nif": nif_a, "apellidos_nombre": "Garcia Iglesias A",
    })
    assert written.status_code == 200, written.text

    read_b = call("b", "GET", "/api/taxes/declarant")
    assert read_b.status_code == 200, read_b.text
    assert nif_a not in read_b.text
    assert "Garcia Iglesias A" not in read_b.text

    put_b = call("b", "PUT", "/api/taxes/declarant", {
        "nif": "YB999999", "apellidos_nombre": "Otra Persona B",
    })
    assert put_b.status_code == 200, put_b.text

    again_a = call("a", "GET", "/api/taxes/declarant")
    assert nif_a in again_a.text
    assert "Garcia Iglesias A" in again_a.text
    assert "Otra Persona B" not in again_a.text


# ---------------------------------------------------------------- memory


def test_memory_research_sessions_and_items_cross_tenant(env):
    call = env["call"]
    marker = f"nota-privada-{env['suffix']}"
    session = call("a", "POST", "/api/memory/research-sessions", {
        "ticker": "MSFT", "title": f"sesion {env['suffix']}",
        "question": "¿Sigue viva la tesis?",
    })
    assert session.status_code in (200, 201), session.text
    session_id = session.json()["id"]

    item = call("a", "POST", "/api/memory/memory-items", {
        "ticker": "MSFT", "content": marker,
    })
    assert item.status_code in (200, 201), item.text

    sessions_b = call("b", "GET", "/api/memory/research-sessions")
    assert sessions_b.status_code == 200, sessions_b.text
    assert session_id not in {row.get("id") for row in sessions_b.json()}

    items_b = call("b", "GET", "/api/memory/memory-items")
    assert items_b.status_code == 200, items_b.text
    assert marker not in items_b.text

    # B no puede colgar una nota de la sesion de investigacion de A.
    attach = call("b", "POST", "/api/memory/memory-items", {
        "ticker": "MSFT", "content": "inyeccion cruzada",
        "research_session_id": session_id,
    })
    _assert_denied(attach, "memory item sobre sesion ajena")


# ---------------------------------------------------------------- tesis


def _seed_published_thesis(env) -> ThesisVersion:
    with SessionLocal() as db:
        row = ThesisVersion(
            tenant_id=env["tenant_id"]("a"),
            company_id=env["company_id"](),
            version=1,
            status="published",
            thesis_markdown="# Tesis privada de A",
            executive_summary="Resumen privado de A.",
            rating="watch",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def test_thesis_share_cross_tenant(env):
    call = env["call"]
    thesis = _seed_published_thesis(env)
    with SessionLocal() as db:
        link = ThesisShareLink(
            tenant_id=env["tenant_id"]("a"),
            thesis_version_id=thesis.id,
            token_hash="a" * 64,
        )
        db.add(link)
        db.commit()
        db.refresh(link)
        link_id = link.id

    state_a = call("a", "GET", "/api/thesis/MSFT/share")
    assert state_a.status_code == 200, state_a.text
    assert state_a.json()["active"] is True

    # B no ve el enlace de A como propio...
    state_b = call("b", "GET", "/api/thesis/MSFT/share")
    assert state_b.status_code == 200, state_b.text
    assert state_b.json()["active"] is False

    # ...ni puede revocarlo (la revocacion es idempotente: hay que mirar la BD).
    revoked_b = call("b", "DELETE", "/api/thesis/MSFT/share")
    assert revoked_b.status_code < 500, revoked_b.text
    with SessionLocal() as db:
        row = db.get(ThesisShareLink, link_id)
        assert row is not None and row.revoked_at is None

    # ...ni crear un enlace sobre la tesis publicada de A.
    create_b = call("b", "POST", "/api/thesis/MSFT/share")
    _assert_denied(create_b, "share create sobre tesis ajena")
    with SessionLocal() as db:
        row = db.get(ThesisShareLink, link_id)
        assert row is not None and row.revoked_at is None


def _comment_edit_request(env, tenant: str, user: str, body: bytes):
    """PATCH /api/thesis/MSFT/comment con username firmado: la sonda llega al
    check de propiedad, no se queda en la puerta de «falta username»."""
    import time

    timestamp = str(int(time.time()))
    nonce = uuid4().hex
    username = f"u{uuid4().hex[:9]}"
    signature = auth_module.sign_username_identity(
        SECRET,
        tenant_id=f"{tenant}-{env['suffix']}",
        user_id=user,
        timestamp=timestamp,
        nonce=nonce,
        username=username,
    )
    bound = bound_headers(
        SECRET, f"{tenant}-{env['suffix']}", user,
        method="PATCH", path="/api/thesis/MSFT/comment",
        body=body, timestamp=timestamp, nonce=nonce,
    )
    bound["Content-Type"] = "application/json"
    bound["X-CavaAI-Username"] = username
    bound["X-CavaAI-Username-Signature"] = signature
    return env["client"].request(
        "PATCH", "/api/thesis/MSFT/comment", headers=bound, content=body,
    )


def _seed_comment(env, user: str, body: str = "comentario original de A") -> int:
    thesis = _seed_published_thesis(env)
    with SessionLocal() as db:
        comment = ThesisComment(
            tenant_id=env["tenant_id"]("a"),
            user_id=user,
            thesis_version_id=thesis.id,
            company_id=env["company_id"](),
            body=body,
        )
        db.add(comment)
        db.commit()
        db.refresh(comment)
        return comment.id


def test_thesis_comment_edit_delete_cross_tenant(env):
    call = env["call"]
    comment_id = _seed_comment(env, f"user-a-{env['suffix']}")

    edit_b = _comment_edit_request(env, "b", f"user-b-{env['suffix']}", b'{"body": "editado por B"}')
    _assert_denied(edit_b, "editar comentario ajeno")

    delete_b = call("b", "DELETE", "/api/thesis/MSFT/comment")
    assert delete_b.status_code < 500, delete_b.text

    with SessionLocal() as db:
        row = db.get(ThesisComment, comment_id)
        assert row is not None
        assert row.body == "comentario original de A"
        assert row.edited_at is None


def test_thesis_comment_same_tenant_other_user(env):
    """Segunda capa: otro USUARIO del MISMO tenant tampoco toca el comentario.

    Mata el mutante que quita el filtro user_id de _own(): con solo tenant_id
    este usuario podria editar y borrar el comentario de su companero.
    """
    call = env["call"]
    owner = f"user-a-{env['suffix']}"
    other = f"user2-a-{env['suffix']}"
    comment_id = _seed_comment(env, owner)

    edit_other = _comment_edit_request(env, "a", other, b'{"body": "editado por el otro"}')
    assert edit_other.status_code == 404, edit_other.text

    delete_other = call("a", "DELETE", "/api/thesis/MSFT/comment", user=other)
    assert delete_other.status_code < 500, delete_other.text
    assert delete_other.json().get("deleted") is not True

    with SessionLocal() as db:
        row = db.get(ThesisComment, comment_id)
        assert row is not None
        assert row.body == "comentario original de A"
        assert row.edited_at is None


def test_thesis_comment_same_user_id_cross_tenant(env):
    """Mata el mutante que quita tenant_id de _own(): el MISMO user_id
    autenticado en tenant B tampoco puede tocar el comentario de A.
    """
    call = env["call"]
    owner = f"user-a-{env['suffix']}"
    comment_id = _seed_comment(env, owner)

    edit_b = _comment_edit_request(env, "b", owner, b'{"body": "editado desde B"}')
    assert edit_b.status_code == 404, edit_b.text

    delete_b = call("b", "DELETE", "/api/thesis/MSFT/comment", user=owner)
    assert delete_b.status_code < 500, delete_b.text
    assert delete_b.json().get("deleted") is not True

    with SessionLocal() as db:
        row = db.get(ThesisComment, comment_id)
        assert row is not None
        assert row.body == "comentario original de A"
        assert row.edited_at is None


# ---------------------------------------------------------------- noticias


def test_news_event_by_id_cross_tenant(env):
    call = env["call"]
    from datetime import UTC, datetime

    with SessionLocal() as db:
        event = NewsEvent(
            tenant_id=env["tenant_id"]("a"),
            company_id=env["company_id"](),
            title=f"Noticia privada {env['suffix']}",
            source="publisher.example",
            url=f"https://publisher.example/{env['suffix']}",
            date=datetime.now(UTC),
            metadata_={"date_source": "source", "connector": "rss",
                       "source_headline": "privada"},
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        event_id = event.id

    own = call("a", "GET", f"/api/news/{event_id}/second-order")
    assert own.status_code == 200, own.text

    _assert_denied(call("b", "GET", f"/api/news/{event_id}/second-order"), "second-order")
    _assert_denied(call("b", "POST", f"/api/news/{event_id}/translation"), "translation")
    _assert_denied(
        call("b", "POST", f"/api/news/{event_id}/translation/summary"),
        "translation summary",
    )


# ---------------------------------------------------------------- canales


def test_push_subscription_remove_cross_tenant(env):
    call = env["call"]
    endpoint_a = f"https://push.example/sub/{env['suffix']}"
    with SessionLocal() as db:
        sub = PushSubscription(
            tenant_id=env["tenant_id"]("a"),
            user_id=f"user-a-{env['suffix']}",
            endpoint=endpoint_a,
            endpoint_hash=endpoint_hash(endpoint_a),
            p256dh="p256dh-a",
            auth_secret="auth-a",
            user_agent="agent-a",
        )
        db.add(sub)
        db.commit()
        db.refresh(sub)
        sub_id = sub.id

    removed_b = call("b", "POST", "/api/alerts/push/subscriptions/remove", {
        "endpoint": endpoint_a,
    })
    assert removed_b.status_code < 500, removed_b.text
    assert removed_b.json().get("removed") is not True

    with SessionLocal() as db:
        assert db.get(PushSubscription, sub_id) is not None


def test_push_subscription_remove_same_tenant_other_user(env):
    """Segunda capa: otro USUARIO del MISMO tenant no da de baja el dispositivo.

    Mata los dos mutantes del remove: sin tenant+user explicitos y sin
    user_id (solo tenant): con solo tenant esta sonda borraria la fila.
    """
    call = env["call"]
    endpoint_a = f"https://push.example/sub/{env['suffix']}"
    with SessionLocal() as db:
        sub = PushSubscription(
            tenant_id=env["tenant_id"]("a"),
            user_id=f"user-a-{env['suffix']}",
            endpoint=endpoint_a,
            endpoint_hash=endpoint_hash(endpoint_a),
            p256dh="p256dh-a",
            auth_secret="auth-a",
            user_agent="agent-a",
        )
        db.add(sub)
        db.commit()
        db.refresh(sub)
        sub_id = sub.id

    removed_other = call("a", "POST", "/api/alerts/push/subscriptions/remove",
                         {"endpoint": endpoint_a}, user=f"user2-a-{env['suffix']}")
    assert removed_other.status_code < 500, removed_other.text
    assert removed_other.json().get("removed") is not True

    with SessionLocal() as db:
        assert db.get(PushSubscription, sub_id) is not None


def test_email_preferences_cross_tenant(env):
    call = env["call"]
    with SessionLocal() as db:
        pref = EmailPreference(
            tenant_id=env["tenant_id"]("a"),
            user_id=f"user-a-{env['suffix']}",
            event_type="daily_digest",
            enabled=True,
        )
        db.add(pref)
        db.commit()

    listed_b = call("b", "GET", "/api/alerts/email-preferences")
    assert listed_b.status_code == 200, listed_b.text
    prefs_b = {row["event_type"]: row["enabled"]
               for row in listed_b.json().get("preferences", [])}
    assert prefs_b.get("daily_digest") is not True

    put_b = call("b", "PUT", "/api/alerts/email-preferences/daily_digest",
                 {"enabled": False})
    assert put_b.status_code == 200, put_b.text

    with SessionLocal() as db:
        row = db.scalar(select(EmailPreference).where(
            EmailPreference.tenant_id == env["tenant_id"]("a"),
            EmailPreference.event_type == "daily_digest",
        ))
        assert row is not None and row.enabled is True


def test_email_preferences_cross_user_mismo_tenant(env):
    """Mismo tenant, DOS usuarios: el PUT de uno nunca toca la fila del otro.

    Hermano same-tenant del mutante M3c de push (#7082): el guard de
    user_id en el select del PUT es lo unico que impide que user-b pise la
    preferencia de user-a. Sin el, B encontraria la fila de A (mismo
    tenant y event_type) y la apagaria.
    """
    call = env["call"]
    user_a = f"user-a-{env['suffix']}"
    user_b = f"user-b-mismo-tenant-{env['suffix']}"
    with SessionLocal() as db:
        db.add(
            EmailPreference(
                tenant_id=env["tenant_id"]("a"),
                user_id=user_a,
                event_type="daily_digest",
                enabled=True,
            )
        )
        db.commit()

    # B (mismo tenant) no ve la preferencia de A.
    listed_b = call("a", "GET", "/api/alerts/email-preferences", user=user_b)
    assert listed_b.status_code == 200, listed_b.text
    prefs_b = {row["event_type"]: row["enabled"] for row in listed_b.json().get("preferences", [])}
    assert prefs_b.get("daily_digest") is not True

    # B escribe SU preferencia: la de A queda intacta.
    put_b = call("a", "PUT", "/api/alerts/email-preferences/daily_digest", {"enabled": False}, user=user_b)
    assert put_b.status_code == 200, put_b.text

    with SessionLocal() as db:
        row_a = db.scalar(
            select(EmailPreference).where(
                EmailPreference.tenant_id == env["tenant_id"]("a"),
                EmailPreference.user_id == user_a,
                EmailPreference.event_type == "daily_digest",
            )
        )
        assert row_a is not None and row_a.enabled is True
        row_b = db.scalar(
            select(EmailPreference).where(
                EmailPreference.tenant_id == env["tenant_id"]("a"),
                EmailPreference.user_id == user_b,
                EmailPreference.event_type == "daily_digest",
            )
        )
        assert row_b is not None and row_b.enabled is False


def test_email_preferences_mismo_user_id_en_dos_tenants(env):
    """El MISMO user_id existe en tenant A y tenant B: B no ve ni pisa la fila de A.

    Caso (a) de la revision de A1 en #7108: con user_ids distintos entre
    tenants, un select sin filtro de tenant no se nota (el user_id ya
    desempata). Con el mismo user_id en ambos, el filtro de tenant es lo
    unico que separa las filas.
    """
    call = env["call"]
    shared_user = f"user-compartido-{env['suffix']}"
    with SessionLocal() as db:
        db.add(
            EmailPreference(
                tenant_id=env["tenant_id"]("a"),
                user_id=shared_user,
                event_type="daily_digest",
                enabled=True,
            )
        )
        db.commit()

    # El mismo user_id en tenant B no ve la preferencia que tiene en A.
    listed_b = call("b", "GET", "/api/alerts/email-preferences", user=shared_user)
    assert listed_b.status_code == 200, listed_b.text
    prefs_b = {row["event_type"]: row["enabled"] for row in listed_b.json().get("preferences", [])}
    assert prefs_b.get("daily_digest") is not True

    # Su PUT en B escribe la fila de B; la de A queda intacta.
    put_b = call(
        "b", "PUT", "/api/alerts/email-preferences/daily_digest", {"enabled": False}, user=shared_user
    )
    assert put_b.status_code == 200, put_b.text

    with SessionLocal() as db:
        row_a = db.scalar(
            select(EmailPreference).where(
                EmailPreference.tenant_id == env["tenant_id"]("a"),
                EmailPreference.user_id == shared_user,
                EmailPreference.event_type == "daily_digest",
            )
        )
        assert row_a is not None and row_a.enabled is True
        row_b = db.scalar(
            select(EmailPreference).where(
                EmailPreference.tenant_id == env["tenant_id"]("b"),
                EmailPreference.user_id == shared_user,
                EmailPreference.event_type == "daily_digest",
            )
        )
        assert row_b is not None and row_b.enabled is False


def test_email_preferences_put_solo_toca_su_event_type(env):
    """Dos event_types sembrados para A: el PUT a uno deja el otro intacto.

    Caso (b) de la revision de A1 en #7108: un select del PUT sin filtro de
    event_type encontraria la fila equivocada (o varias) y el PUT apagaria
    preferencias que no le tocan.
    """
    call = env["call"]
    user_a = f"user-a-dos-eventos-{env['suffix']}"
    with SessionLocal() as db:
        # El select mutante (sin event_type) devuelve la primera fila del
        # indice unico (tenant_id, user_id, event_type): diariamente "daily_"
        # antes que "earnings". El PUT va al que ordena SEGUNDO para que el
        # mutante apague la fila equivocada.
        for event in ("daily_digest", "earnings"):
            db.add(
                EmailPreference(
                    tenant_id=env["tenant_id"]("a"),
                    user_id=user_a,
                    event_type=event,
                    enabled=True,
                )
            )
        db.commit()

    put_a = call("a", "PUT", "/api/alerts/email-preferences/earnings", {"enabled": False}, user=user_a)
    assert put_a.status_code == 200, put_a.text

    with SessionLocal() as db:
        rows = {
            row.event_type: row.enabled
            for row in db.scalars(
                select(EmailPreference).where(
                    EmailPreference.tenant_id == env["tenant_id"]("a"),
                    EmailPreference.user_id == user_a,
                )
            )
        }
    assert rows == {"daily_digest": True, "earnings": False}


def test_telegram_subscriptions_cross_tenant(env):
    call = env["call"]
    # chat_id valido segun el schema (^[1-9][0-9]{0,19}$): si contiene letras
    # la sonda muere en el 422 del schema y NUNCA ejercita el guard de binding.
    chat_a = str(9_000_000_000 + int(env["suffix"], 16) % 999_999_999)
    with SessionLocal() as db:
        db.add(TelegramChatBinding(
            tenant_id=env["tenant_id"]("a"),
            user_id=f"user-a-{env['suffix']}",
            chat_id=chat_a,
        ))
        db.add(AlertSubscription(
            tenant_id=env["tenant_id"]("a"),
            user_id=f"user-a-{env['suffix']}",
            event_type="price_alert",
            enabled=True,
            chat_id=chat_a,
        ))
        db.commit()

    listed_b = call("b", "GET", "/api/alerts/telegram-subscriptions")
    assert listed_b.status_code == 200, listed_b.text
    assert chat_a not in listed_b.text

    # La sonda peligrosa: ACTIVAR entregas al chat de A. Sin un binding de
    # Telegram propio (tenant B + user B + chat de A) debe ser 403 del guard
    # de binding: con chat_id valido el schema ya no da un 422 que lo tape.
    put_b = call("b", "PUT", "/api/alerts/telegram-subscriptions/price_alert",
                 {"enabled": True, "chat_id": chat_a})
    assert put_b.status_code == 403, put_b.text
    assert put_b.json()["detail"] == "Vincula y confirma este chat con Asistenta antes de activarlo"

    with SessionLocal() as db:
        row = db.scalar(select(AlertSubscription).where(
            AlertSubscription.tenant_id == env["tenant_id"]("a"),
            AlertSubscription.event_type == "price_alert",
        ))
        assert row is not None and row.enabled is True and row.chat_id == chat_a
        # Y B no se queda con una suscripcion activa apuntando al chat de A.
        row_b = db.scalar(select(AlertSubscription).where(
            AlertSubscription.tenant_id == env["tenant_id"]("b"),
            AlertSubscription.event_type == "price_alert",
        ))
        assert row_b is None or not (
            row_b.enabled and row_b.chat_id == chat_a
        )


# ---------------------------------------------------------------- anonimo


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/portfolio/1/pdf"),
    ("GET", "/api/taxes/declarant"),
    ("GET", "/api/memory/research-sessions"),
    ("GET", "/api/memory/memory-items"),
    ("GET", "/api/thesis/MSFT/share"),
    ("GET", "/api/news/1/second-order"),
    ("GET", "/api/alerts/telegram-subscriptions"),
    ("GET", "/api/alerts/email-preferences"),
])
def test_anonymous_gets_401(env, method, path):
    response = env["client"].request(method, path)
    assert response.status_code == 401, (
        f"anonymous {method} {path}: {response.status_code}"
    )
