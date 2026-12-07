"""Barrido adversarial de canales de salida entre tenants.

Los exports condensan lo privado en un artefacto descargable: si una capa de
filtrado falla aqui, la fuga no es una fila suelta sino el documento entero.
Sondea epub/pdf/obsidian por ticker, el vault Obsidian completo, el export
anual y el canal del feed ICS (token de capacidad: estado, regeneracion
cruzada y revocacion), con dos usuarios firmados en tenants distintos.

Patron: A siembra (tesis en BORRADOR, para que el fallback compartido de
tesis publicadas no aplique; operacion con cantidad marca) y B ataca. Las
sondas de B no pueden ver el marcador de A ni alterar su canal.
"""

from __future__ import annotations

import io
import zipfile
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import CalendarFeedToken, Company, Tenant, ThesisVersion
from tests.auth_helpers import auth_settings, signed_request

SECRET = "cross-tenant-exports-secret-with-at-least-32"


def _no_network(monkeypatch) -> None:
    import socket

    real = socket.create_connection

    def local_only(address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise OSError(f"network disabled in exports sweep: {host}")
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


def _seed_draft_thesis(env, marker: str) -> ThesisVersion:
    with SessionLocal() as db:
        row = ThesisVersion(
            tenant_id=env["tenant_id"]("a"),
            company_id=env["company_id"](),
            version=1,
            status="draft",
            thesis_markdown=f"# {marker}",
            executive_summary=marker,
            rating="watch",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def _seed_transaction(env, marker_qty: float) -> None:
    created = env["call"]("a", "POST", "/api/portfolio/transactions", {
        "ticker": "MSFT", "action": "buy", "quantity": marker_qty, "price": 100,
        "trade_date": "2024-01-15", "currency": "USD",
    })
    assert created.status_code == 201, created.text


# ---------------------------------------------------------------- tesis


def _zip_texts(content: bytes) -> str:
    """Texto legible de TODAS las entradas de un zip (epub, obsidian)."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return "\n".join(
            zf.read(name).decode("utf-8", "replace") for name in zf.namelist()
        )


def _pdf_text(content: bytes) -> str:
    """Texto extraido del PDF: los bytes crudos estan comprimidos y una
    busqueda sobre ellos nunca encontraria nada (sonda vacia)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_thesis_exports_cross_tenant(env):
    call = env["call"]
    marker = f"MarcadorPrivado-{env['suffix']}"
    _seed_draft_thesis(env, marker)

    # Contiene-en-A ruta a ruta (tras descomprimir/extraer): sin esto la
    # ausencia en B no prueba nada.
    own_epub = call("a", "GET", "/api/thesis/MSFT/epub")
    assert own_epub.status_code == 200, own_epub.text
    assert marker in _zip_texts(own_epub.content)

    own_pdf = call("a", "GET", "/api/thesis/MSFT/pdf")
    assert own_pdf.status_code == 200, own_pdf.text
    assert marker in _pdf_text(own_pdf.content)

    own_zip = call("a", "GET", "/api/thesis/MSFT/obsidian.zip")
    assert own_zip.status_code == 200, own_zip.text
    assert marker in _zip_texts(own_zip.content)

    for path, extractor in (
        ("/api/thesis/MSFT/epub", _zip_texts),
        ("/api/thesis/MSFT/pdf", _pdf_text),
        ("/api/thesis/MSFT/obsidian.zip", _zip_texts),
    ):
        response = call("b", "GET", path)
        assert response.status_code < 500, f"{path}: {response.text[:200]}"
        if response.status_code == 200:
            assert marker not in extractor(response.content), (
                f"{path} filtra contenido de la tesis en borrador de A"
            )


def test_obsidian_vault_cross_tenant(env):
    call = env["call"]
    # Marcador que el vault SI escribe: el markdown de la tesis en borrador
    # aparece en "Tesis MSFT v1.md" (las cantidades no se renderizan).
    marker = f"VaultPrivado-{env['suffix']}"
    _seed_draft_thesis(env, marker)
    # El vault solo incluye empresas en cartera/watchlist: la posicion mete
    # MSFT (y su tesis marcada) en el vault de A.
    _seed_transaction(env, 5.0)

    own = call("a", "GET", "/api/obsidian/vault.zip")
    assert own.status_code == 200, own.text
    assert marker in _zip_texts(own.content)

    vault_b = call("b", "GET", "/api/obsidian/vault.zip")
    assert vault_b.status_code < 500, vault_b.text[:200]
    if vault_b.status_code == 200:
        assert marker not in _zip_texts(vault_b.content), (
            "vault.zip de B filtra la tesis en borrador de A"
        )


# ---------------------------------------------------------------- export anual


def test_export_year_cross_tenant(env):
    call = env["call"]
    marker_qty = 3.141
    _seed_transaction(env, marker_qty)

    own = call("a", "GET", "/api/export/2024")
    assert own.status_code == 200, own.text
    assert "3.141" in own.text

    export_b = call("b", "GET", "/api/export/2024")
    assert export_b.status_code == 200, export_b.text
    assert "3.141" not in export_b.text
    assert "MSFT" not in export_b.text

    export_b_csv = call("b", "GET", "/api/export/2024", params={"format": "csv"})
    assert export_b_csv.status_code == 200, export_b_csv.text
    assert "MSFT" not in export_b_csv.text


# ---------------------------------------------------------------- feed ICS


def test_calendar_feed_channel_cross_tenant(env):
    call = env["call"]
    created_a = call("a", "POST", "/api/calendar/feed", {"scope": "followed"})
    assert created_a.status_code == 200, created_a.text
    token_a = created_a.json()["token"]
    assert token_a.startswith("gfc_")

    # El estado de B no revela nada del canal de A.
    state_b = call("b", "GET", "/api/calendar/feed")
    assert state_b.status_code == 200, state_b.text
    assert token_a not in state_b.text
    assert state_b.json()["active"] is False

    # B regenera SU canal: el token de A no se revoca ni cambia.
    created_b = call("b", "POST", "/api/calendar/feed", {"scope": "watchlist"})
    assert created_b.status_code == 200, created_b.text
    assert created_b.json()["token"] != token_a
    with SessionLocal() as db:
        row_a = db.scalar(select(CalendarFeedToken).where(
            CalendarFeedToken.tenant_id == env["tenant_id"]("a"),
        ))
        assert row_a is not None and row_a.revoked_at is None

    # La revocacion de A es inmediata y no toca el canal de B.
    revoked = call("a", "DELETE", "/api/calendar/feed")
    assert revoked.status_code == 200, revoked.text
    feed_a = env["client"].get(f"/api/calendar/feed/{token_a}.ics")
    assert feed_a.status_code == 404, feed_a.text[:200]
    feed_b = env["client"].get(f"/api/calendar/feed/{created_b.json()['token']}.ics")
    assert feed_b.status_code == 200, feed_b.text[:200]

    # Token desconocido: el mismo 404 uniforme (sin oraculo de validez).
    unknown = env["client"].get("/api/calendar/feed/gfc_" + "x" * 43 + ".ics")
    assert unknown.status_code == 404


def test_calendar_feed_token_mal_formado_mismo_404(env):
    """Tokens con formato invalido reciben el MISMO 404 que uno desconocido:
    sin oraculo de formato ni de validez."""
    unknown = env["client"].get("/api/calendar/feed/gfc_" + "x" * 43 + ".ics")
    assert unknown.status_code == 404

    for bad in ("sinprefijovalido123", "gfc_" + "y" * 100, "gfc_ñoño"):
        response = env["client"].get(f"/api/calendar/feed/{bad}.ics")
        assert response.status_code == 404, f"{bad}: {response.status_code}"
        assert response.text == unknown.text
