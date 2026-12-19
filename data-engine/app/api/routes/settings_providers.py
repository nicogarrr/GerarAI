"""Claves BYOK de fuentes de datos (tenant_provider_settings) - pieza 4.

Rutas /settings/providers: catalogo cerrado de fuentes con clave; el owner
del espacio guarda/borra la clave cifrada. Guardar NO activa el uso: cada
conector se cablea en su fase de migracion. Ninguna respuesta devuelve la
clave (vista exacta: configured + last4) y la auditoria nunca la contiene.

El role-gate de owner se replica aqui (misma regla que settings.llm de
#7197) para que esta pieza no dependa de aquella mientras no este en main:
cuando las dos esten mergeadas se puede deduplicar.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.routes.settings import _require_tenant
from app.core.config import get_settings
from app.core.database import get_db
from app.core.llm_settings_crypto import LLMSettingsCryptoError, encryption_available
from app.core.ui_errors import ui_error
from app.models.entities import Tenant
from app.services import tenant_provider_settings_service as provider_settings_service
from app.services.audit_service import record_audit_event
from app.services.provider_catalog import get_provider_spec
from app.services.provider_probe import probe_provider_key

router = APIRouter()


def _require_settings_owner(db: Session, tenant_id: int) -> str:
    """Solo el propietario del espacio puede guardar/borrar claves de fuentes.

    Misma regla que en settings.llm: el owner es quien materializo el tenant
    (``metadata.created_by``); un tenant legacy sin ``created_by`` lo adopta
    su primer escritor y la adopcion queda auditada; sin owner identificable
    se falla cerrado. La denegacion se audita sin secretos.
    """
    actor = db.info.get("user_id")
    tenant = db.get(Tenant, tenant_id)
    metadata = dict((tenant.metadata_ if tenant is not None else None) or {})
    owner = metadata.get("created_by")
    if not isinstance(owner, str) or not owner.strip():
        owner = None
    if tenant is not None and owner is None and actor:
        metadata["created_by"] = actor
        tenant.metadata_ = metadata
        owner = actor
        record_audit_event(
            db,
            action="settings.provider.owner_bootstrap",
            resource_type="tenant",
            resource_id=str(tenant_id),
            user_id=actor,
            after_state={"owner": actor},
        )
        # La adopcion se confirma ya: el rollback del upsert por IntegrityError
        # (doble PUT concurrente) no debe descartarla, o la clave quedaria
        # guardada por alguien que el sistema no recuerda como owner.
        db.commit()
    if not actor or actor != owner:
        record_audit_event(
            db,
            action="settings.provider.update_denied",
            resource_type="tenant",
            resource_id=str(tenant_id),
            user_id=actor,
            after_state={"owner": owner},
        )
        # La fila de auditoria tiene que sobrevivir al 403: se confirma aqui.
        db.commit()
        raise HTTPException(status_code=403, detail="Solo el propietario del espacio.")
    return actor


# ---- Claves BYOK de fuentes de datos (tenant_provider_settings) ----


class ProviderKeyUpdateRequest(BaseModel):
    """Nueva clave de una fuente de datos. Nunca se devuelve tras guardarla."""

    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=1, max_length=500)
    # Solo fuentes de par clave+secreto (Alpaca); el servicio rechaza el
    # secreto en el resto y su ausencia donde es obligatorio.
    api_secret: str | None = Field(default=None, max_length=500)


_PROVIDER_AUDIT_FIELDS = (
    "provider_id",
    "api_key_configured",
    "api_key_last4",
    "api_secret_configured",
    "api_secret_last4",
)


def _provider_audit_state(view: dict) -> dict:
    """Estado auditable: nunca la clave, solo la vista publica."""
    return {k: view.get(k) for k in _PROVIDER_AUDIT_FIELDS}


@router.get("/providers")
def list_provider_settings(db: Session = Depends(get_db)) -> dict:
    """Todas las fuentes del catalogo con su estado para el tenant firmado."""
    tenant_id = _require_tenant(db)
    return {"providers": provider_settings_service.list_view(db, tenant_id)}


@router.put("/providers/{provider_id}")
def put_provider_key(
    provider_id: str,
    payload: ProviderKeyUpdateRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Guarda (cifrada) la clave de una fuente. Solo el owner del espacio.

    Guardar NO activa la clave: el conector se cablea en su fase de
    migracion. La denegacion y el cambio quedan auditados sin secretos.
    """
    tenant_id = _require_tenant(db)
    actor = _require_settings_owner(db, tenant_id)
    if get_provider_spec(provider_id) is None:
        raise HTTPException(status_code=404, detail="Fuente desconocida.")
    app_settings = get_settings()
    if not encryption_available(app_settings):
        raise HTTPException(
            status_code=503,
            detail=ui_error(503, "encryption_keys_not_configured").detail,
        )
    before_state = _provider_audit_state(provider_settings_service.provider_view(db, tenant_id, provider_id))
    try:
        provider_settings_service.save_key(
            db, tenant_id, provider_id, payload.api_key, app_settings,
            api_secret=payload.api_secret,
        )
        after_state = _provider_audit_state(
            provider_settings_service.provider_view(db, tenant_id, provider_id)
        )
        record_audit_event(
            db,
            action="settings.provider.update",
            resource_type="tenant_provider_settings",
            resource_id=f"{tenant_id}:{provider_id}",
            user_id=actor,
            before_state=before_state,
            after_state=after_state,
        )
        db.commit()
    except LLMSettingsCryptoError as exc:
        db.rollback()
        raise HTTPException(
            status_code=503,
            detail=ui_error(503, "encryption_keys_unavailable").detail,
        ) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return provider_settings_service.provider_view(db, tenant_id, provider_id)


@router.delete("/providers/{provider_id}")
def delete_provider_key(provider_id: str, db: Session = Depends(get_db)) -> dict:
    """Borra la clave de una fuente. Solo el owner; idempotente y auditado."""
    tenant_id = _require_tenant(db)
    actor = _require_settings_owner(db, tenant_id)
    if get_provider_spec(provider_id) is None:
        raise HTTPException(status_code=404, detail="Fuente desconocida.")
    before_state = _provider_audit_state(provider_settings_service.provider_view(db, tenant_id, provider_id))
    existed = provider_settings_service.delete_key(db, tenant_id, provider_id)
    if existed:
        record_audit_event(
            db,
            action="settings.provider.delete",
            resource_type="tenant_provider_settings",
            resource_id=f"{tenant_id}:{provider_id}",
            user_id=actor,
            before_state=before_state,
            after_state={
                "provider_id": provider_id,
                "api_key_configured": False,
                "api_key_last4": None,
                "api_secret_configured": False,
                "api_secret_last4": None,
            },
        )
    db.commit()
    return provider_settings_service.provider_view(db, tenant_id, provider_id)


@router.post("/providers/{provider_id}/probe")
def probe_provider(provider_id: str, db: Session = Depends(get_db)) -> dict:
    """Comprueba la clave guardada del espacio contra el proveedor.

    Solo owner, solo clave guardada (nunca la global), sin escribir datos
    ni cache. La auditoria guarda solo el estado clasificado.
    """
    tenant_id = _require_tenant(db)
    actor = _require_settings_owner(db, tenant_id)
    if get_provider_spec(provider_id) is None:
        raise HTTPException(status_code=404, detail="Fuente desconocida.")
    result = probe_provider_key(db, tenant_id, provider_id)
    record_audit_event(
        db,
        action="settings.provider.probe",
        resource_type="tenant_provider_settings",
        resource_id=f"{tenant_id}:{provider_id}",
        user_id=actor,
        after_state={"provider_id": provider_id, "status": result["status"]},
    )
    db.commit()
    return result
