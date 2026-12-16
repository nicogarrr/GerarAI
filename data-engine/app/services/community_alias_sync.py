"""Cliente del canal interno BCT-05 (transporte (a): scheduler -> Next firmado).

El data-engine NO conecta a Mongo: firma cada llamada con una clave dedicada
(COMMUNITY_ALIAS_SYNC_SECRET, distinta de RESEARCH_AUTH_SECRET) y Next re-lee
la autoridad en cada accion. El outbox Mongo sigue siendo la fuente de
reintentos ante reinicios del scheduler: el ack solo se envia tras el commit
SQL y una entrega repetida es un no-op por revision. Apagado por defecto
(community_alias_sync_enabled=False); activarlo es decision de despliegue.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CommunityProfile, Tenant
from app.services.community_alias_projection import (
    CurrentAliasState,
    apply_current_alias_projection,
)

logger = logging.getLogger(__name__)

SYNC_PATH = "/api/internal/community-alias-sync"
_SCOPE = "community-alias-sync"
_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
_ALIAS_RE = re.compile(r"[a-z0-9_]{3,20}")


def sync_signature(secret: str, timestamp: str, nonce: str, body: bytes) -> str:
    """Mismo mensaje que lib/auth/community-alias-sync-auth.ts (vector cruzado en tests)."""
    body_hash = hashlib.sha256(body).hexdigest()
    message = f"{_SCOPE}:{timestamp}:{nonce}:POST:{SYNC_PATH}:{body_hash}".encode()
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _signed_post(client: httpx.Client, secret: str, payload: dict[str, Any]) -> httpx.Response:
    body = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    response = client.post(SYNC_PATH, content=body, headers={
        "content-type": "application/json",
        "x-gerarai-sync-timestamp": timestamp,
        "x-gerarai-sync-nonce": nonce,
        "x-gerarai-sync-signature": sync_signature(secret, timestamp, nonce, body),
    })
    response.raise_for_status()
    return response


def _client(settings, client: httpx.Client | None) -> httpx.Client:
    if client is not None:
        return client
    base = settings.community_alias_sync_base_url or settings.app_url
    return httpx.Client(base_url=base, timeout=_TIMEOUT)


def _configured(settings) -> str | None:
    """Secreto si el canal esta operativo; None si el tick debe omitirse."""
    if not settings.community_alias_sync_enabled:
        return None
    secret = settings.community_alias_sync_secret
    if len(secret) < 32 or not (settings.community_alias_sync_base_url or settings.app_url):
        logger.error("community-alias-sync: habilitado sin clave >=32 o URL base; tick omitido")
        return None
    return secret


def run_community_alias_sync(
    db: Session, settings, *, client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Un tick: pull firmado, proyeccion por identidad con commit propio, ack."""
    secret = _configured(settings)
    if secret is None:
        return {"skipped": True}
    http = _client(settings, client)
    owns = client is None
    try:
        pulled = _signed_post(http, secret, {"action": "pull", "limit": 20}).json()
        oldest_ms = int(pulled.get("oldestPendingMs") or 0)
        if oldest_ms:
            # Metrica del contrato: antiguedad de pendientes del registro durable.
            logger.info("community-alias-sync: pendiente mas antiguo %d ms", oldest_ms)
        acked: list[str] = []
        applied = noop = failed = 0
        for delivery in pulled.get("deliveries", []):
            try:
                state = CurrentAliasState(
                    owner_id=delivery["ownerId"],
                    owner_revision=int(delivery["ownerRevision"]),
                    alias=delivery["alias"],
                    slot_version=delivery["slotVersion"],
                )
                with db.begin():
                    result = apply_current_alias_projection(db, state)
                if result in ("saved", "no_change"):
                    acked.append(delivery["eventId"])
                    applied += result == "saved"
                    noop += result == "no_change"
                # "no_profile": el titular nunca abrio perfil; no se crea y el
                # evento NO se ack-nowledgera hasta que exista (o lo supere otro).
            except Exception:  # noqa: BLE001 - no tumbes el tick por un evento
                failed += 1
                db.rollback()
        completed = 0
        if acked:
            completed = int(_signed_post(http, secret, {"action": "ack", "eventIds": acked}).json().get("completed") or 0)
        return {"skipped": False, "applied": applied, "noop": noop, "failed": failed,
                "acked": completed, "oldestPendingMs": oldest_ms}
    finally:
        if owns:
            http.close()


def shadow_compare_community_aliases(
    db: Session, settings, *, client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Comparacion en sombra: lee perfiles vivos, verifica contra la autoridad, NO escribe."""
    secret = _configured(settings)
    if secret is None:
        return {"skipped": True}
    rows = db.execute(
        select(CommunityProfile.id, Tenant.external_id, CommunityProfile.username)
        .join(Tenant, Tenant.id == CommunityProfile.tenant_id)
        .execution_options(include_all_tenants=True)
    ).all()
    by_alias: dict[str, dict[str, Any]] = {}
    # Filas aparcadas por #9779 ("~...") u otros valores que no son alias no se
    # envian: la ruta verify rechaza el lote completo ante un formato invalido.
    aliases = sorted({row.username for row in rows if _ALIAS_RE.fullmatch(row.username or '')})
    skipped_rows = len(rows) - sum(1 for row in rows if _ALIAS_RE.fullmatch(row.username or ''))
    http = _client(settings, client)
    owns = client is None
    try:
        for start in range(0, len(aliases), 100):
            batch = aliases[start:start + 100]
            bindings = _signed_post(http, secret, {"action": "verify", "aliases": batch}).json().get("bindings", [])
            for binding in bindings:
                by_alias[binding["alias"]] = binding
    finally:
        if owns:
            http.close()
    matches = mismatches = unverified = 0
    for row in rows:
        if not _ALIAS_RE.fullmatch(row.username or ''):
            unverified += 1
            continue
        binding = by_alias.get(row.username)
        if binding is None:
            unverified += 1  # alias sin dueno vigente verificado: la lectura publica fallaria cerrada
        elif binding["ownerId"] == row.external_id:
            matches += 1
        else:
            mismatches += 1  # la fila viva muestra un alias que Mongo da a OTRA identidad
            logger.warning("community-alias-sync sombra: perfil %s muestra un alias que la autoridad da a otra identidad", row.id)
    return {"skipped": False, "checked": len(rows), "matches": matches,
            "mismatches": mismatches, "unverified": unverified, "non_alias_rows": skipped_rows}
