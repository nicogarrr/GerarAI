"""Nombre público firmado en la identidad Research OS (fase 3): se acepta el
de la sesión con firma propia ligada al nonce; se descarta cualquier otro.

Ronda 2 (auditor PR 3): la firma con payload legado (nonce None) no verifica,
el formato de la firma es el exacto con etiqueta ":username:" (no vale la de
otro contexto), un nombre inválido con firma válida se descarta y, a nivel de
principal, sin payload ligado no hay username aunque lleguen cabeceras."""

import hashlib
import hmac
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import auth
from app.core.auth import (
    sign_email_identity,
    sign_username_identity,
    verified_username_identity,
)
from app.core.replay import reset_local_nonces
from tests.auth_helpers import bound_headers, legacy_headers

SECRET = "s" * 64


def _firma(username, nonce="n" * 16, ts="1730000000", tenant="user-a", user="user-a"):
    return sign_username_identity(
        SECRET, tenant_id=tenant, user_id=user, timestamp=ts, nonce=nonce, username=username
    )


def test_username_firmado_se_acepta_normalizado():
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, username_header="  Inversor_1 ", signature=_firma("inversor_1"),
    ) == "inversor_1"


def test_username_con_firma_ajena_se_descarta():
    firma_de_otro = _firma("inversor_1", tenant="user-b", user="user-b")
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, username_header="inversor_1", signature=firma_de_otro,
    ) is None


def test_username_sin_cabecera_nonce_o_firma_se_descarta():
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce=None, username_header="inversor_1", signature=_firma("inversor_1"),
    ) is None
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce="n" * 16, username_header=None, signature=_firma("inversor_1"),
    ) is None
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce="n" * 16, username_header="inversor_1", signature=None,
    ) is None


def test_username_malformado_o_firma_no_hex_se_descarta():
    for malo in ("ab", "con espacios", "x" * 21, "con-guion", "@arroba"):
        assert verified_username_identity(
            SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
            nonce="n" * 16, username_header=malo, signature=_firma(malo),
        ) is None
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
        nonce="n" * 16, username_header="inversor_1", signature="zz" * 32,
    ) is None


def _firma_legada(username, ts="1730000000", tenant="user-a", user="user-a"):
    """Firma con payload legado: nonce=None se serializa como 'None' en el HMAC."""
    return sign_username_identity(
        SECRET, tenant_id=tenant, user_id=user, timestamp=ts, nonce=None, username=username
    )


def test_firma_con_payload_legado_o_sin_nonce_se_descarta():
    # Sin nonce no hay nombre, aunque la firma sea exactamente la del payload
    # legado: mata al mutante que elimina el chequeo `nonce is None`.
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce=None, username_header="inversor_1", signature=_firma_legada("inversor_1"),
    ) is None


def test_formato_de_firma_username_es_el_exacto():
    # Vector fijo: tenant:user:timestamp:nonce:username:nombre. Mata al mutante
    # que quita o cambia la etiqueta ":username:" del payload.
    esperada = hmac.new(
        SECRET.encode("utf-8"),
        b"user-a:user-a:1730000000:nnnnnnnnnnnnnnnn:username:inversor_1",
        hashlib.sha256,
    ).hexdigest()
    assert sign_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, username="inversor_1",
    ) == esperada
    # Una firma de otro contexto (email) con los mismos datos no vale.
    firma_email = sign_email_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, email="inversor_1",
    )
    assert verified_username_identity(
        SECRET, tenant_id="user-a", user_id="user-a", timestamp="1730000000",
        nonce="n" * 16, username_header="inversor_1", signature=firma_email,
    ) is None


def test_nombre_invalido_con_firma_valida_se_descarta():
    # La firma es válida PARA ESE NOMBRE ya normalizado: solo el formato lo
    # rechaza. Mata a los mutantes que relajan el fullmatch o la clase.
    for malo in ("ab", "abc def", "x" * 21, "ñaña", "con-guion"):
        norm = malo.strip().lower()
        assert verified_username_identity(
            SECRET, tenant_id="user-a", user_id="user-a", timestamp="1",
            nonce="n" * 16, username_header=malo, signature=_firma(norm, ts="1"),
        ) is None


PRINCIPAL_SECRET = "p" * 64


def _settings_principal(**overrides) -> SimpleNamespace:
    base = dict(
        research_auth_required=True,
        research_auth_secret=PRINCIPAL_SECRET,
        research_auth_max_age_seconds=300,
        research_auth_strict_binding=False,
        is_production=False,
        is_local_environment=True,
        redis_url="redis://127.0.0.1:1/0",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.fixture
def principal_client(monkeypatch):
    monkeypatch.setattr(auth, "get_settings", lambda: _settings_principal())
    app = FastAPI()

    @app.post("/probe")
    def probe(principal=Depends(auth.get_research_principal)):
        if principal is None:
            return {"anonymous": True}
        return {"tenant": principal.tenant_external_id, "username": principal.username}

    reset_local_nonces()
    return TestClient(app, raise_server_exceptions=False)


def _cabeceras_username(headers, username, nonce):
    headers = dict(headers)
    headers["X-CavaAI-Username"] = username
    headers["X-CavaAI-Username-Signature"] = sign_username_identity(
        PRINCIPAL_SECRET,
        tenant_id=headers["X-CavaAI-Tenant"],
        user_id=headers["X-CavaAI-User"],
        timestamp=headers["X-CavaAI-Timestamp"],
        nonce=nonce,
        username=username,
    )
    return headers


def test_principal_legado_no_obtiene_username_con_firma_ligada(principal_client):
    # Request legacy (sin payload ligado) con firma de username válida: el
    # nonce firmado no se propaga, el principal queda sin username.
    headers = _cabeceras_username(
        legacy_headers(PRINCIPAL_SECRET, "t-1", "u-1"), "inversor_1", nonce="n" * 16
    )
    r = principal_client.post("/probe", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"tenant": "t-1", "username": None}


def test_principal_legado_no_obtiene_username_con_payload_legado(principal_client):
    # Ni con la firma del payload legado (nonce None) obtiene username.
    headers = _cabeceras_username(
        legacy_headers(PRINCIPAL_SECRET, "t-1", "u-1"), "inversor_1", nonce=None
    )
    r = principal_client.post("/probe", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"tenant": "t-1", "username": None}


def test_principal_con_cabeceras_ligadas_a_medias_es_401(principal_client):
    # Un nonce suelto no convierte la petición en ligada ni otorga username:
    # falta el resto del payload ligado y se rechaza entera. Mata al mutante
    # any->all en uses_bound_payload.
    headers = legacy_headers(PRINCIPAL_SECRET, "t-1", "u-1")
    headers["X-CavaAI-Nonce"] = "n" * 16
    headers = _cabeceras_username(headers, "inversor_1", nonce="n" * 16)
    r = principal_client.post("/probe", headers=headers)
    assert r.status_code == 401
    assert r.json()["detail"] == auth.MSG_INVALID_SIGNATURE


def test_principal_ligado_si_obtiene_username(principal_client):
    # Control positivo: con payload ligado completo y firma de username con el
    # mismo nonce, el principal sí lo obtiene.
    headers = bound_headers(
        PRINCIPAL_SECRET, "t-1", "u-1", method="POST", path="/probe", body=b""
    )
    headers = _cabeceras_username(headers, "inversor_1", nonce=headers["X-CavaAI-Nonce"])
    r = principal_client.post("/probe", headers=headers, content=b"")
    assert r.status_code == 200
    assert r.json() == {"tenant": "t-1", "username": "inversor_1"}
