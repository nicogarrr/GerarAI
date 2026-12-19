"""Claves BYOK de fuentes de DATOS por tenant (tenant_provider_settings).

Espejo del patron de los ajustes LLM (tenant_llm_settings_service): misma
Fernet/MultiFernet (fail-closed en prod, rotacion por re-cifrado), GET nunca
devuelve la clave (solo configured + last4) y el catalogo de fuentes es
cerrado (provider_catalog). Guardar una clave NO la activa: cada conector se
cablea en su fase de migracion y, hasta entonces, sigue con la clave global.
"""

from __future__ import annotations

import hashlib

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.llm_settings_crypto import (
    decrypt_api_key,
    encrypt_api_key,
    encryption_available,
    last4,
    needs_reencryption,
)
from app.models.entities import TenantProviderSettings
from app.services.provider_catalog import DATA_PROVIDER_CATALOG, get_provider_spec


def read_row(db: Session, tenant_id: int, provider_id: str) -> TenantProviderSettings | None:
    """Fila de un tenant para una fuente, o None. Sin filtrar por catalogo."""
    return db.scalars(
        select(TenantProviderSettings).where(
            TenantProviderSettings.tenant_id == tenant_id,
            TenantProviderSettings.provider_id == provider_id,
        )
    ).first()


def save_key(
    db: Session,
    tenant_id: int,
    provider_id: str,
    api_key: str,
    settings: Settings | None = None,
    api_secret: str | None = None,
) -> TenantProviderSettings:
    """Guarda (cifrada) la clave de una fuente para el tenant.

    Rechaza fuentes fuera del catalogo y claves vacias; la excepcion de
    cifrado la traduce la ruta (503). Una clave nueva reemplaza a la anterior
    (misma politica que LLM: PREVIOUS solo sirve para re-cifrar). Las
    fuentes de par clave+secreto (Alpaca) exigen el secreto y lo guardan
    cifrado en su columna; en el resto un secreto enviado se rechaza, no
    se guarda un dato que ningun conector va a usar.
    """
    spec = get_provider_spec(provider_id)
    if spec is None:
        raise ValueError(f"proveedor_desconocido: {provider_id!r} no esta en el catalogo")
    plaintext = api_key.strip()
    if not plaintext:
        raise ValueError("clave_vacia: la clave no puede estar vacia")
    secret = (api_secret or "").strip()
    if spec.requires_secret and not secret:
        raise ValueError("secreto_vacio: esta fuente exige clave y secreto")
    if secret and not spec.requires_secret:
        raise ValueError("secreto_no_aplica: esta fuente solo usa clave")
    resolved = settings or get_settings()
    row = read_row(db, tenant_id, provider_id)
    if row is None:
        row = TenantProviderSettings(tenant_id=tenant_id, provider_id=provider_id)
        row.key_version = 0  # el +1 de abajo deja la primera version en 1
        db.add(row)
        try:
            db.flush()
        except IntegrityError:
            # Dos PUT concurrentes sobre una fuente sin fila: uno gano la
            # insercion entre el read y el flush. Se relee la fila ganadora
            # y se actualiza (upsert): ultima escritura gana, sin 500.
            db.rollback()
            row = read_row(db, tenant_id, provider_id)
            if row is None:
                raise
            _apply_credentials(row, plaintext, secret, resolved)
            db.flush()
            return row
    _apply_credentials(row, plaintext, secret, resolved)
    db.flush()
    return row


def _apply_credentials(
    row: TenantProviderSettings, plaintext: str, secret: str, resolved: Settings
) -> None:
    row.api_key_ciphertext = encrypt_api_key(plaintext, resolved)
    row.api_key_last4 = last4(plaintext)
    row.api_secret_ciphertext = encrypt_api_key(secret, resolved) if secret else None
    row.api_secret_last4 = last4(secret) if secret else None
    row.key_version = (row.key_version or 0) + 1


def delete_key(db: Session, tenant_id: int, provider_id: str) -> bool:
    """Borra la clave de una fuente para el tenant. False si no habia fila."""
    if get_provider_spec(provider_id) is None:
        raise ValueError(f"proveedor_desconocido: {provider_id!r} no esta en el catalogo")
    row = read_row(db, tenant_id, provider_id)
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def provider_view(db: Session, tenant_id: int, provider_id: str) -> dict:
    """Vista publica de una fuente: NUNCA la clave, solo configured + last4."""
    spec = get_provider_spec(provider_id)
    if spec is None:
        raise ValueError(f"proveedor_desconocido: {provider_id!r} no esta en el catalogo")
    row = read_row(db, tenant_id, provider_id)
    configured = bool(row and row.api_key_ciphertext)
    secret_configured = bool(row and row.api_secret_ciphertext)
    return {
        "provider_id": spec.provider_id,
        "name": spec.name,
        "auth_location": spec.auth_location,
        "license_note": spec.license_note,
        "requires_secret": spec.requires_secret,
        "categories": list(spec.categories),
        "api_key_configured": configured,
        "api_key_last4": row.api_key_last4 if configured else None,
        "api_secret_configured": secret_configured,
        "api_secret_last4": row.api_secret_last4 if secret_configured else None,
    }


def list_view(db: Session, tenant_id: int) -> list[dict]:
    """Vista publica de todas las fuentes del catalogo para el tenant."""
    return [provider_view(db, tenant_id, provider_id) for provider_id in DATA_PROVIDER_CATALOG]


def stored_api_key(
    db: Session, tenant_id: int, provider_id: str, settings: Settings | None = None
) -> str | None:
    """Clave en claro para que el CONECTOR la use (nunca para exponerla).

    Re-cifra en caliente si el sobre usa una clave PREVIOUS (rotacion), como
    los ajustes LLM. None si no hay clave guardada.
    """
    row = read_row(db, tenant_id, provider_id)
    if row is None or not row.api_key_ciphertext:
        return None
    resolved = settings or get_settings()
    plaintext = decrypt_api_key(row.api_key_ciphertext, resolved)
    if needs_reencryption(row.api_key_ciphertext, resolved):
        row.api_key_ciphertext = encrypt_api_key(plaintext, resolved)
        db.flush()
    return plaintext


def stored_api_secret(
    db: Session, tenant_id: int, provider_id: str, settings: Settings | None = None
) -> str | None:
    """Secreto en claro para el CONECTOR (nunca para exponerlo), o None."""
    row = read_row(db, tenant_id, provider_id)
    if row is None or not row.api_secret_ciphertext:
        return None
    resolved = settings or get_settings()
    plaintext = decrypt_api_key(row.api_secret_ciphertext, resolved)
    if needs_reencryption(row.api_secret_ciphertext, resolved):
        row.api_secret_ciphertext = encrypt_api_key(plaintext, resolved)
        db.flush()
    return plaintext


def resolve_provider_key(
    db: Session, tenant_id: int | None, provider_id: str, settings: Settings | None = None
) -> tuple[str | None, str]:
    """Clave que un CONECTOR de datos debe usar en esta llamada.

    Devuelve (clave, namespace_cache). Con clave de tenant guardada en
    tenant_provider_settings, el conector usa la clave del tenant y las
    caches/cuotas van bajo ese namespace: los datos pagados por la cuota de
    un tenant jamas se sirven a otro. Devuelve (None, "platform") cuando el
    tenant no tiene clave propia: el llamador cae a la clave global de
    settings y mantiene EXACTAMENTE el comportamiento anterior a BYOK. Una
    clave de tenant desactivada (enabled=False) no se devuelve aqui (el
    tenant se sale de su propia clave) y NO bloquea el fallback de
    plataforma.
    """
    if tenant_id is not None:
        key = stored_api_key(db, tenant_id, provider_id, settings)
        if key is not None:
            return key, tenant_key_namespace(tenant_id, key)
    return None, "platform"


def tenant_key_namespace(tenant_id: int | None, api_key: str | None) -> str:
    """Prefijo de cache/cuota para datos traidos con una clave concreta.

    Aislamiento (diseno BYOK, hueco A): los datos pagados por la clave de un
    tenant jamas se sirven a otro ni comparten cuota con la plataforma. El
    prefijo lleva el tenant y un hash IRREVERSIBLE de la clave (nunca la
    clave ni su last4: los prefijos aparecen en logs y claves Redis). Sin
    clave de usuario el namespace es el de la plataforma.
    """
    if tenant_id is None or not api_key:
        return "platform"
    digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]
    return f"t{tenant_id}:k{digest}"


__all__ = [
    "delete_key",
    "encryption_available",
    "list_view",
    "provider_view",
    "read_row",
    "resolve_provider_key",
    "save_key",
    "stored_api_key",
    "stored_api_secret",
    "tenant_key_namespace",
]
