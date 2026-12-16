import math
from datetime import UTC, date, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.auth import MSG_IDENTITY_REQUIRED
from app.core.config import get_settings
from app.core.database import get_db
from app.core.llm_settings_crypto import (
    LLMSettingsCryptoError,
    encryption_available,
)
from app.core.rate_limit import enforce_llm_test_rate_limit
from app.core.ui_errors import ui_error
from app.llm.base import bearer_fingerprint, breaker_snapshot, seed_quota_breakers
from app.llm.chat_provider import (
    GEMINI_MODEL,
    GEMINI_MODEL_2,
    GO_SUBSCRIPTION_MODEL,
    GO_SUBSCRIPTION_PROVIDER,
    OPENCODE_FREE_PROVIDER,
)
from app.llm.factory import create_llm_provider
from app.llm.free_only import restricted
from app.llm.opencode_usage import fetch_cached_go_weekly_resets_at, fetch_go_usage, remember_go_quota
from app.llm.tenant_config import current_tenant_llm_config
from app.models.entities import BudgetUsage, Tenant
from app.services.audit_service import record_audit_event
from app.services.budget import BudgetController
from app.services.jev_availability import credit_status
from app.services.llm_router import route_table
from app.services.tenant_llm_settings_service import (
    StoredKeyEndpointMismatch,
    TenantLLMUpdate,
    probe_connection,
    save_tenant_settings,
    settings_view,
    stored_api_key,
)

router = APIRouter()


class LLMProviderEntry(BaseModel):
    id: str
    label: str
    base_url: str
    default_model: str
    requires_custom_url: bool


class LLMSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    source: Literal["platform", "tenant"]
    status: str
    provider: str
    base_url: str | None = None
    model: str | None = None
    fallback_model: str | None = None
    reasoning_effort: str | None = None
    enabled: bool
    configured: bool
    api_key_configured: bool
    api_key_last4: str | None = None
    key_version: int | None = None
    billing_scope: str
    encryption_available: bool
    message: str
    error: str | None = None
    providers: list[LLMProviderEntry]


class LLMSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    fallback_model: str | None = Field(default=None, max_length=200)
    reasoning_effort: str | None = Field(default=None, max_length=20)
    api_key: str | None = Field(default=None, max_length=500)
    clear_api_key: bool = False
    enabled: bool = True


class LLMTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=500)


class LLMTestResponse(BaseModel):
    ok: bool
    status_code: int | None
    provider: str
    base_url: str
    model: str
    message: str


def _require_tenant(db: Session) -> int:
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        raise HTTPException(
            status_code=401, detail=MSG_IDENTITY_REQUIRED
        )
    return tenant_id


_LLM_AUDIT_FIELDS = (
    "source",
    "provider",
    "base_url",
    "model",
    "fallback_model",
    "reasoning_effort",
    "enabled",
    "api_key_configured",
    "api_key_last4",
    "key_version",
)


def _llm_audit_state(view: dict) -> dict:
    """Estado auditable de los ajustes LLM: nunca la clave, solo la vista
    publica (provider, base_url, last4...)."""
    return {k: view.get(k) for k in _LLM_AUDIT_FIELDS}


def _require_settings_owner(db: Session, tenant_id: int) -> str:
    """Solo el propietario del espacio puede cambiar proveedor/base_url/clave.

    El modelo de datos no tiene miembros ni roles: el owner es quien
    materializo el tenant (``metadata.created_by`` lo fija la sesion firmada).
    Un tenant legacy sin ``created_by`` lo adopta su primer escritor (hoy un
    espacio es de un solo usuario, asi que nadie puede quedar fuera) y la
    adopcion queda auditada. Sin owner identificable se falla cerrado. Tanto
    la adopcion como la denegacion se auditan sin secretos.
    """
    actor = db.info.get("user_id")
    tenant = db.get(Tenant, tenant_id)
    metadata = dict((tenant.metadata_ if tenant is not None else None) or {})
    owner = metadata.get("created_by")
    # Un created_by vacio o de otro tipo (metadata legacy corrupta) cuenta
    # como "sin owner": nunca puede casar con un user_id, asi que tratarlo
    # como owner valido cerraria el tenant para siempre. Entra en la via de
    # adopcion auditada como cualquier tenant legacy.
    if not isinstance(owner, str) or not owner.strip():
        owner = None
    if tenant is not None and owner is None and actor:
        metadata["created_by"] = actor
        tenant.metadata_ = metadata
        owner = actor
        record_audit_event(
            db,
            action="settings.llm.owner_bootstrap",
            resource_type="tenant",
            resource_id=str(tenant_id),
            user_id=actor,
            after_state={"owner": actor},
        )
    if not actor or actor != owner:
        record_audit_event(
            db,
            action="settings.llm.update_denied",
            resource_type="tenant_llm_settings",
            resource_id=str(tenant_id),
            user_id=actor,
            after_state={"reason": "not_owner"},
        )
        # La fila de auditoria tiene que sobrevivir al 403: se confirma aqui.
        db.commit()
        raise HTTPException(
            status_code=403,
            detail="Solo el propietario del espacio puede cambiar las claves y el proveedor LLM.",
        )
    return actor


def maf_version() -> str:
    """Versión MAF real desde metadata del paquete (nunca hardcodeada)."""
    try:
        return f"agent-framework-core=={_pkg_version('agent-framework-core')}"
    except PackageNotFoundError:
        return "agent-framework-core==unknown"


@router.get("/llm", response_model=LLMSettingsResponse)
def get_llm_settings(db: Session = Depends(get_db)) -> dict:
    return settings_view(db, get_settings())


# Topes publicados del nivel gratuito de AI Studio (medidos 2026-11-01):
# RPM/RPD/TPM por modelo. El consumo real no lo expone Google por API; el
# panel lo estima con los contadores propios.
GEMINI_FREE_PUBLISHED_LIMITS = {
    GEMINI_MODEL: {"rpm": 15, "rpd": 500, "tpm": 250_000},
    GEMINI_MODEL_2: {"rpm": 5, "rpd": 20},
}


class LlmUsageLeg(BaseModel):
    id: str
    label: str
    provider: str
    model: str | None = None
    active: bool
    state: str  # ok | limited | off
    estimated: bool
    limited_until: str | None = None
    quota: dict | None = None
    today: dict | None = None
    today_by_model: dict | None = None
    published_limits: dict | None = None


class LlmUsageResponse(BaseModel):
    source: Literal["platform", "tenant"]
    generated_at: str
    legs: list[LlmUsageLeg]
    message: str | None = None


def _tenant_usage_today(db: Session, tenant_id: int, models: list[str]) -> dict:
    """Llamadas y tokens de hoy del PROPIO tenant para esos modelos.

    NUNCA el agregado global: BudgetUsage es dato de cada cliente y este
    endpoint no tiene rol de operador, asi que la vista global entre
    tenants seria una fuga (hallazgo de auditoria). Son contadores PROPIOS
    (BudgetUsage), la base de las cifras estimadas cuando el proveedor no
    expone su cuota. La cuota de Go, en cambio, la lee el proveedor sobre la
    clave de plataforma y no contiene datos de ningun tenant.
    """
    today = date.today()
    # El modelo registrado es el que devuelve el proveedor (resp.model):
    # algunos lo prefijan con su namespace («models/gemini-...»). Contar
    # solo el id exacto dejaba el contador a 0 con respuestas reales.
    def _escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    model_match = or_(
        BudgetUsage.model.in_(models),
        *(
            BudgetUsage.model.like(f"%/{_escape(model)}", escape="\\")
            for model in models
            if model
        ),
    )
    calls, tokens = db.execute(
        select(
            func.count(BudgetUsage.id),
            func.coalesce(func.sum(BudgetUsage.token_count), 0),
        ).where(
            BudgetUsage.usage_date == today,
            model_match,
            BudgetUsage.tenant_id == tenant_id,
        )
    ).one()
    return {"date": today.isoformat(), "calls": int(calls or 0), "tokens": int(tokens or 0)}


def _tenant_usage_today_by_model(
    db: Session, tenant_id: int, models: list[str]
) -> dict[str, dict]:
    """Contador propio de hoy separado por modelo.

    Los topes gratuitos de Gemini son POR MODELO (p. ej. 500/día el
    Flash-Lite y 20/día el Flash): sumar ambos en un solo número y
    compararlo con el tope mayor pintaba un margen que no existe.
    """
    return {
        model: {
            "calls": (usage := _tenant_usage_today(db, tenant_id, [model]))["calls"],
            "tokens": usage["tokens"],
        }
        for model in models
    }


def _sanitize_go_quota(raw: object) -> dict | None:
    """Cuota Go validada campo a campo; None si el payload no es el esperado.

    OpenCode puede cambiar su JSON (weekly como lista, percent como string,
    etc.): mejor mostrar "desconocido" que romper Ajustes con un 500. Solo
    pasan ``percent`` numerico, ``status``/``resetsAt`` de texto y las
    ventanas conocidas.
    """
    if not isinstance(raw, dict):
        return None
    usage = raw.get("usage")
    if not isinstance(usage, dict):
        return None
    clean: dict[str, dict] = {}
    for window in ("rolling", "weekly", "monthly"):
        data = usage.get(window)
        if not isinstance(data, dict):
            continue
        entry: dict = {}
        percent_value = data.get("percent")
        if (
            isinstance(percent_value, (int, float))
            and not isinstance(percent_value, bool)
            and math.isfinite(percent_value)
        ):
            entry["percent"] = percent_value
        for field in ("status", "resetsAt"):
            value = data.get(field)
            if isinstance(value, str):
                entry[field] = value
        clean[window] = entry
    return clean


@router.get("/llm/availability")
def get_llm_availability(feature: Literal["chat", "thesis", "analysis", "debate"], db: Session = Depends(get_db)) -> dict:
    """Breakers locales + cuota real de Go. Nunca gasta tokens.

    ``resets_at`` (A13-H1) es la fecha REAL de renovación semanal de Go
    cuando su cuota está agotada, que el breaker local no conoce (tope
    24 h). A14: la consulta a ``/usage`` (caché de 15 min, también
    negativa) se hace SIEMPRE en la cadena de plataforma, no solo cuando
    ya hay pausa: los breakers viven en memoria y un reinicio del
    backend los borra, dejando la disponibilidad en «unverified» con la
    cuota agotada hasta el domingo. Si /usage dice agotada, se siembran
    los breakers de Go hasta ``resetsAt`` y se recalcula la cadena: si
    queda respaldo, se degrada; si no, se pausa. La cuota de plataforma
    no aplica a BYOK, al modo solo gratuito ni a otra clave de tesis.
    """
    _require_tenant(db)
    from app.services.llm_availability import availability
    result = availability(feature)
    app_settings = get_settings()
    go_key = (app_settings.opencode_go_api_key or "").strip()
    # La fecha de /usage pertenece a una cuenta, no a cualquier ruta
    # llamada «opencode-go». Una tesis con clave separada conserva su
    # estado local, sin consultar ni atribuirse el saldo de la plataforma.
    independent_thesis = (
        feature == "thesis"
        and app_settings.thesis_go_enabled
        and (app_settings.thesis_go_api_key or "").strip() != go_key
    )
    if (
        not app_settings.gemini_only
        and app_settings.chat_go_subscription_enabled
        and go_key
        and current_tenant_llm_config() is None
        and result.get("state") != "off"
        and not independent_thesis
        and not restricted(app_settings)
    ):
        resets_at = fetch_cached_go_weekly_resets_at(
            app_settings.chat_go_subscription_base_url,
            go_key,
            session=app_settings.opencode_go_session,
        )
        if resets_at:
            try:
                until = datetime.fromisoformat(resets_at.replace("Z", "+00:00")).timestamp()
            except ValueError:
                until = 0.0
            # Todos los modelos que las cadenas de plataforma pueden pedir
            # a Go: el primario de chat es GO_SUBSCRIPTION_MODEL fijo (no
            # opencode_go_model, que puede ser un free), análisis/debate
            # usan opencode_go_model(+fallback) y la tesis dedicada
            # thesis_go_model. Sembrar solo opencode_go_model dejaba el
            # chat sin pausa tras el reinicio si diferían (auditoría r4).
            models = {
                GO_SUBSCRIPTION_MODEL,
                (app_settings.opencode_go_model or "").strip(),
                (app_settings.opencode_go_fallback_model or "").strip(),
                (getattr(app_settings, "thesis_go_model", "") or "").strip(),
            }
            seed_quota_breakers(
                [
                    (provider, model)
                    for provider in (GO_SUBSCRIPTION_PROVIDER, "opencode-go")
                    for model in models
                    if model
                ],
                go_key,
                until,
            )
            result = availability(feature)
            if result.get("state") in ("paused", "degraded"):
                result = {**result, "resets_at": resets_at}
            elif result.get("state") == "unverified":
                # La cadena de esta función no tocó Go (p. ej. chat con
                # respaldo libre) y salía «sin comprobar» con la cuota
                # agotada hasta resets_at: el panel no avisaba de nada.
                # Se declara degradado por cuota con la fecha real; el
                # aviso del Cerebro la pinta antes de enviar.
                import time as _time

                result = {
                    **result,
                    "state": "degraded",
                    "reason": "quota",
                    "retry_after_seconds": max(0, int(until - _time.time())),
                    "resets_at": resets_at,
                }
    return result


@router.get("/llm/usage", response_model=LlmUsageResponse)
async def get_llm_usage(db: Session = Depends(get_db)) -> dict:
    """Panel de uso de la cadena de plataforma (Ajustes).

    Go: cuota REAL del proveedor (GET /zen/go/v1/usage, verificado
    2026-11-01). OpenCode free y Gemini: sin API de cuota publica, se
    muestran los contadores propios marcados como estimados y el estado del
    breaker de cuota (abierto hasta el reset/Retry-After del proveedor).
    Tenants con clave propia (BYOK): su consumo es cosa de su proveedor.

    Modo explicito Gemini unico (LLM_PROVIDER=gemini): solo viaja la pata
    de Gemini. Pintar OpenCode Go/free como «Desactivado» junto a un subtitulo
    de cadena Go->free->Gemini describia una cadena que ya no responde, y
    el contador de Gemini se separa por modelo porque su tope gratuito
    publicado es por modelo y sobre la clave compartida de la plataforma
    (Google no expone el consumo real de esa clave).
    """
    app_settings = get_settings()
    tenant_id = _require_tenant(db)
    if not app_settings.gemini_only and current_tenant_llm_config() is not None:
        return {
            "source": "tenant",
            "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "legs": [],
            "message": "tenant_byok",
        }
    go_fingerprint = bearer_fingerprint(app_settings.opencode_go_api_key)
    snapshot = breaker_snapshot(fingerprints={
        GO_SUBSCRIPTION_PROVIDER: go_fingerprint,
        OPENCODE_FREE_PROVIDER: go_fingerprint,
        "gemini": bearer_fingerprint(app_settings.gemini_api_key),
    })

    def limited_until(provider: str) -> str | None:
        entries = [b for b in snapshot if b["provider"] == provider]
        if not entries:
            return None
        until = max(float(b["until"]) for b in entries)
        return datetime.fromtimestamp(until, tz=UTC).isoformat().replace("+00:00", "Z")

    legs: list[dict] = []

    go_active = bool(
        not app_settings.gemini_only
        and app_settings.chat_go_subscription_enabled
        and (app_settings.opencode_go_api_key or "").strip()
    )
    quota = None
    go_resets_at = None
    if go_active:
        raw = await fetch_go_usage(
            app_settings.chat_go_subscription_base_url,
            app_settings.opencode_go_api_key or "",
            session=app_settings.opencode_go_session,
        )
        quota = _sanitize_go_quota(raw)
        # Alimenta la caché que lee /llm/availability para la fecha de
        # renovación de la pausa (A13-H1): sin otra consulta a Go. Solo
        # devuelve fecha si la cuota está agotada de verdad (A14).
        go_resets_at = remember_go_quota(raw)
    go_until = limited_until(GO_SUBSCRIPTION_PROVIDER)
    if go_resets_at:
        # «Sin cuota hasta {fecha}» debe decir la renovación REAL (domingo),
        # no el breaker local topado a 24 h (A14: Ajustes decía «hasta el
        # 12 dic 16:12» con el reset el domingo 13).
        candidates = [go_resets_at]
        if go_until:
            candidates.append(go_until)
        go_until = max(
            candidates,
            key=lambda value: datetime.fromisoformat(value.replace("Z", "+00:00")),
        )
    # Cualquier ventana agotada limita igual (rolling/weekly/monthly):
    # mirar solo la semanal decía «ok» con la mensual al 100 % (2026-12-14).
    windows = [(quota or {}).get(name) or {} for name in ("rolling", "weekly", "monthly")]
    go_state = "off"
    if go_active:
        go_state = (
            "limited"
            if go_until
            or any(
                window.get("status") == "rate-limited"
                or (window.get("percent") or 0) >= 100
                for window in windows
            )
            else "ok"
        )
    legs.append({
        "id": "opencode-go",
        "label": "OpenCode Go",
        "provider": GO_SUBSCRIPTION_PROVIDER,
        "model": app_settings.opencode_go_model,
        "active": go_active,
        "state": go_state,
        "estimated": False,
        # Inactivo (Gemini unico): un breaker viejo de Go no se pinta como
        # limite vigente de la cadena que responde.
        "limited_until": go_until if go_active else None,
        "quota": quota,
        "today": _tenant_usage_today(db, tenant_id, [app_settings.opencode_go_model]),
    })

    free_active = app_settings.opencode_free_chat_fallback_active
    free_model = (app_settings.opencode_free_model or "").strip()
    free_until = limited_until(OPENCODE_FREE_PROVIDER)
    legs.append({
        "id": "opencode-free",
        "label": "OpenCode free",
        "provider": OPENCODE_FREE_PROVIDER,
        "model": free_model,
        "active": free_active,
        "state": "off" if not free_active else ("limited" if free_until else "ok"),
        "estimated": True,
        "limited_until": free_until if free_active else None,
        "today": _tenant_usage_today(db, tenant_id, [free_model]) if free_model else None,
    })

    gemini_active = app_settings.gemini_chat_fallback_active
    gemini_until = limited_until("gemini")
    legs.append({
        "id": "gemini",
        "label": "Gemini (AI Studio)",
        "provider": "gemini",
        # La cadena Gemini son DOS modelos en orden; declarar solo el
        # primero ocultaba el segundo (y su tope de 20/dia).
        "model": f"{GEMINI_MODEL} → {GEMINI_MODEL_2}",
        "active": gemini_active,
        "state": "off" if not gemini_active else ("limited" if gemini_until else "ok"),
        "estimated": True,
        "limited_until": gemini_until if gemini_active else None,
        "today": _tenant_usage_today(db, tenant_id, [GEMINI_MODEL, GEMINI_MODEL_2]),
        "today_by_model": _tenant_usage_today_by_model(
            db, tenant_id, [GEMINI_MODEL, GEMINI_MODEL_2]
        ),
        "published_limits": GEMINI_FREE_PUBLISHED_LIMITS,
    })

    if app_settings.gemini_only:
        # Sin patas desactivadas de proveedores que no se llaman nunca.
        legs = [leg for leg in legs if leg["id"] == "gemini"]

    return {
        "source": "platform",
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "legs": legs,
        "message": None,
    }


@router.put("/llm", response_model=LLMSettingsResponse)
def update_llm_settings(
    payload: LLMSettingsUpdateRequest,
    db: Session = Depends(get_db),
) -> dict:
    tenant_id = _require_tenant(db)
    actor = _require_settings_owner(db, tenant_id)
    app_settings = get_settings()
    before_state = _llm_audit_state(settings_view(db, app_settings))
    update = TenantLLMUpdate(
        provider=payload.provider,
        model=payload.model,
        base_url=payload.base_url,
        fallback_model=payload.fallback_model,
        reasoning_effort=payload.reasoning_effort,
        api_key=payload.api_key,
        clear_api_key=payload.clear_api_key,
        enabled=payload.enabled,
    )
    if update.api_key and update.api_key.strip() and not encryption_available(app_settings):
        raise HTTPException(
            status_code=503,
            detail=ui_error(503, "encryption_keys_not_configured").detail,
        )
    try:
        save_tenant_settings(db, update, app_settings)
        after_state = _llm_audit_state(settings_view(db, app_settings))
        record_audit_event(
            db,
            action="settings.llm.update",
            resource_type="tenant_llm_settings",
            resource_id=str(tenant_id),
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
    return settings_view(db, app_settings)


@router.post(
    "/llm/test",
    response_model=LLMTestResponse,
    dependencies=[Depends(enforce_llm_test_rate_limit)],
)
async def test_llm_settings(
    payload: LLMTestRequest,
    db: Session = Depends(get_db),
) -> dict:
    _require_tenant(db)
    app_settings = get_settings()
    key = (payload.api_key or "").strip()
    if not key:
        try:
            key = (
                stored_api_key(
                    db,
                    app_settings,
                    provider=payload.provider,
                    base_url=payload.base_url,
                )
                or ""
            )
        except StoredKeyEndpointMismatch as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=ui_error(502, "saved_key_unreadable").detail,
            ) from exc
    if not key:
        raise HTTPException(
            status_code=422,
            detail="Introduce una API key para probar la conexión.",
        )
    try:
        return await probe_connection(
            provider=payload.provider,
            base_url=payload.base_url,
            api_key=key,
            model=payload.model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("")
def settings(db: Session = Depends(get_db)) -> dict:
    app_settings = get_settings()
    provider = create_llm_provider(app_settings)
    tenant = current_tenant_llm_config()
    llm_status: dict = {
        # Gemini unico: el proveedor activo real es Gemini, no la cascada
        # ni el modelo de OpenCode Go que ya no se llama.
        "provider": "gemini" if app_settings.gemini_only and provider.name != "disabled" else provider.name,
        "configured": provider.name != "disabled",
        # Model only when active; the API key is never exposed here.
        "model": (
            GEMINI_MODEL
            if app_settings.gemini_only and provider.name != "disabled"
            else app_settings.opencode_go_model if provider.name != "disabled" else None
        ),
    }
    if tenant is not None and not app_settings.gemini_only:
        llm_status.update(
            {
                "provider": tenant.provider,
                "configured": provider.name != "disabled",
                "model": tenant.model,
                "source": "tenant",
                "billing_scope": "tenant",
                "api_key_configured": tenant.has_api_key,
                "api_key_last4": tenant.api_key_last4,
            }
        )
        if provider.name == "disabled":
            llm_status["reason"] = getattr(provider, "reason", "disabled")
        return {
            "app_env": app_settings.app_env,
            "maf_version": maf_version(),
            "budget": BudgetController().current_usage(
                db, admin=db.info.get("tenant_id") is None
            ),
            "routes": route_table(),
            "llm": llm_status,
            "connectors": {
                "typesafe": credit_status(),
                "fmp": bool(app_settings.fmp_api_key),
                "ibkr": bool(app_settings.ibkr_flex_token and app_settings.ibkr_flex_query_id),
                "fred": bool(app_settings.fred_api_key),
                "manual_transcript_import": "available",
                "langfuse": app_settings.langfuse_enabled,
                "qdrant_url": bool(app_settings.qdrant_url),
            },
        }
    # Cascada gratuita: el modelo depende del miembro que responda; se listan
    # los miembros en orden (sin claves ni URLs).
    members = getattr(provider, "member_names", None)
    if members:
        if not app_settings.gemini_only:
            llm_status["model"] = None
        # Sin duplicados: Gemini unico son dos modelos del mismo proveedor.
        llm_status["members"] = list(dict.fromkeys(members))
    if provider.name == "disabled":
        llm_status["reason"] = getattr(provider, "reason", "disabled")
    return {
        "app_env": app_settings.app_env,
        "maf_version": maf_version(),
        # Vista de operacion: con sesion autenticada muestra el consumo del
        # tenant; sin contexto (sesion anonima), el agregado global es el
        # contexto admin y se pide explicitamente.
        "budget": BudgetController().current_usage(
            db, admin=db.info.get("tenant_id") is None
        ),
        "routes": route_table(),
        "llm": llm_status,
        "connectors": {
            "typesafe": credit_status(),
            "fmp": bool(app_settings.fmp_api_key),
            "ibkr": bool(app_settings.ibkr_flex_token and app_settings.ibkr_flex_query_id),
            "fred": bool(app_settings.fred_api_key),
            "manual_transcript_import": "available",
            "langfuse": app_settings.langfuse_enabled,
            # Booleano de presencia: la URL (posible secreto de red) jamás
            # sale por la API.
            "qdrant_url": bool(app_settings.qdrant_url),
        },
    }


class IBKRConnectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(repr=False)
    query_id: str = Field(min_length=1, max_length=32)
    account_id: str = Field(min_length=3, max_length=64)
    complete_query: bool = False


@router.get("/ibkr")
def get_ibkr_connection(db: Session = Depends(get_db)) -> dict:
    from app.services import ibkr_connection_service as ibkr
    _require_tenant(db)
    return ibkr.view(db)


@router.put("/ibkr", dependencies=[Depends(enforce_llm_test_rate_limit)])
async def connect_ibkr(payload: IBKRConnectRequest, db: Session = Depends(get_db)) -> dict:
    from starlette.concurrency import run_in_threadpool

    from app.services import ibkr_connection_service as ibkr
    tenant_id = _require_tenant(db)
    # Credenciales de broker: mismo role-gate owner-only que las claves LLM.
    _require_settings_owner(db, tenant_id)
    settings = get_settings()
    if not encryption_available(settings):
        raise HTTPException(status_code=503, detail=ui_error(503, "encryption_unavailable_token").detail)
    try:
        token, query_id, account_id = ibkr.validate_input(payload.token, payload.query_id, payload.account_id)
        # Release the auth read transaction before waiting for IBKR.
        await run_in_threadpool(db.commit)
        xml = await ibkr.download(token, query_id)
        statement_date = ibkr.check_report(xml, account_id)
        return await run_in_threadpool(
            ibkr.save_connection, db, settings, token=token, query_id=query_id,
            account_id=account_id, complete_query=payload.complete_query,
            statement_date=statement_date,
        )
    except ibkr.SyncBusy as exc:
        await run_in_threadpool(db.rollback)
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (ibkr.ConnectionError, LLMSettingsCryptoError) as exc:
        await run_in_threadpool(db.rollback)
        detail = str(exc) if isinstance(exc, ibkr.ConnectionError) else "El cifrado no está disponible. No se ha guardado el token."
        raise HTTPException(status_code=422, detail=detail) from None


@router.delete("/ibkr")
def disconnect_ibkr(db: Session = Depends(get_db)) -> dict:
    from app.services import ibkr_connection_service as ibkr
    tenant_id = _require_tenant(db)
    _require_settings_owner(db, tenant_id)
    try:
        return ibkr.disconnect(db)
    except ibkr.SyncBusy as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/ibkr/sync", dependencies=[Depends(enforce_llm_test_rate_limit)])
async def sync_ibkr_connection(db: Session = Depends(get_db)) -> dict:
    from starlette.concurrency import run_in_threadpool

    from app.services import ibkr_connection_service as ibkr
    tenant_id = _require_tenant(db)
    _require_settings_owner(db, tenant_id)
    revision: int | None = None
    receipt_id: int | None = None
    lease = ibkr.sync_lease(db)
    entered = False
    try:
        await run_in_threadpool(lease.__enter__)
        entered = True
        token, query_id, account_id, revision = await run_in_threadpool(ibkr.credentials, db, get_settings())
        receipt_id = await run_in_threadpool(ibkr.start_receipt, db, revision=revision, origin="manual")
        xml = await ibkr.download(token, query_id)
        return await run_in_threadpool(ibkr.import_report, db, xml, account_id, revision, receipt_id=receipt_id)
    except ibkr.SyncBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception as exc:
        await run_in_threadpool(ibkr.record_failure, db, revision=revision, receipt_id=receipt_id,
                                error_code=ibkr.error_kind(exc), error_reason=ibkr.error_reason(exc))
        detail = str(exc) if isinstance(exc, ibkr.ConnectionError) else "No se pudo sincronizar IBKR. Conservamos los datos anteriores."
        raise HTTPException(status_code=422, detail=detail) from None
    finally:
        if entered:
            await run_in_threadpool(lease.__exit__, None, None, None)

# No service-wide env mutation: these settings belong to the signed tenant.
from app.api.routes.dca_settings import router as dca_settings_router

router.include_router(dca_settings_router, prefix="/dca", tags=["settings"])
