"""API pública v1 (claves por usuario) + gestión de claves en Ajustes.

Dos routers con autenticaciones distintas, a propósito:

- ``public_router`` (/api/v1/*): fuera de private_dependencies en main.py;
  su auth ES la clave Bearer/X-API-Key del usuario (hash en BD, scopes,
  revocación, límite por clave e IP). Solo GET.
- ``management_router`` (/api/settings/api-keys): dentro del router privado
  (firma HMAC de sesión vía Next); crea/lista/revoca las claves del tenant
  de la sesión. El secreto se devuelve una sola vez, al crear.
"""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.models.api_key import ApiKey
from app.services import public_api as service
from app.services.audit_service import record_audit_event
from app.services.public_api import PublicApiError

public_router = APIRouter(include_in_schema=False)
management_router = APIRouter(include_in_schema=False)


async def _serve(request: Request, scope: str | None, payload) -> object:
    """Auth + límites + envoltorio estándar para todo /api/v1."""
    request_id = service.new_request_id()
    headers: dict = {}
    try:
        # La IP se cuenta antes de autenticar: una clave mala también
        # consume presupuesto (300/min) y el 401/403 lleva X-RateLimit-*,
        # como promete /developers («cada respuesta»).
        headers = await service.enforce_limits(
            request, None, ip_limit=service.IP_RATE_LIMIT)
        with SessionLocal() as db:
            key = service.authenticate(db, service.presented_key(request))
            headers = await service.enforce_limits(request, key, count_ip=False)
            if scope is not None:
                service.require_scope(key, scope)
            data = payload(db, key)
            return service.ok_response(data, request_id, headers)
    except PublicApiError as exc:
        exc.headers = {**headers, **exc.headers}
        return service.error_response(exc, request_id)


@public_router.get("/api/v1/openapi.json")
async def openapi_json(request: Request, response_format: str = Query(default="", alias="format")):
    """Serve an importable contract without breaking existing envelope readers."""
    request_id = service.new_request_id()
    try:
        headers = await service.enforce_limits(request, None)
        document = service.openapi_document()
        if response_format == "raw":
            return JSONResponse(content=document, headers={"X-Request-Id": request_id, **headers})
        return service.ok_response(document, request_id, headers)
    except PublicApiError as exc:
        return service.error_response(exc, request_id)


@public_router.get("/api/v1/me")
async def me(request: Request):
    return await _serve(request, None, lambda db, key: {
        "key": service.key_out(key),
        "scopes": list(key.scopes or []),
        "docs": "/developers",
        # Importable tal cual: sin format=raw respondería el envoltorio
        # {data, meta}, que un cliente generado no puede importar.
        "openapi": "/api/v1/openapi.json?format=raw",
    })


@public_router.get("/api/v1/companies")
async def companies(
    request: Request,
    query: str = Query(default="", max_length=120),
    sector: str = Query(default="", max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    return await _serve(request, "research:read", lambda db, key:
                        service.companies_payload(db, query, sector, limit, offset))


@public_router.get("/api/v1/companies/{ticker}")
async def company(request: Request, ticker: str):
    return await _serve(request, "research:read", lambda db, key:
                        service.company_out(service.find_company(db, ticker)))


@public_router.get("/api/v1/companies/{ticker}/valuation")
async def valuation(request: Request, ticker: str):
    return await _serve(request, "valuation:read", lambda db, key:
                        service.valuation_payload(
                            db, key.tenant_id, service.find_company(db, ticker)))


@public_router.get("/api/v1/companies/{ticker}/thesis")
async def thesis(request: Request, ticker: str, include_markdown: bool = False):
    return await _serve(request, "thesis:read", lambda db, key:
                        service.thesis_payload(
                            db, key.tenant_id, service.find_company(db, ticker),
                            include_markdown))


@public_router.get("/api/v1/portfolio")
async def portfolio(request: Request):
    return await _serve(request, "portfolio:read", lambda db, key:
                        service.portfolio_payload(db, key.tenant_id))


@public_router.get("/api/v1/propicks")
async def propicks(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    return await _serve(request, "research:read", lambda db, key:
                        service.propicks_payload(db, key.tenant_id, limit, offset=offset))


@public_router.get("/api/v1/watchlist")
async def watchlist(
    request: Request,
    limit: int = Query(default=service.WATCHLIST_PAGE_LIMIT, ge=1, le=service.WATCHLIST_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
):
    return await _serve(request, "watchlist:read", lambda db, key:
                        service.watchlist_payload(db, key.tenant_id, limit=limit, offset=offset))


@public_router.get("/api/v1/screener/screens")
async def screener_screens(request: Request):
    return await _serve(request, "screener:read", lambda db, key:
                        service.screener_screens_payload(db, key.tenant_id))


@public_router.get("/api/v1/screener/screens/{screen_id}/matches")
async def screener_matches(
    request: Request,
    # minimum 1 como declara el OpenAPI publico: sin el, un id 0/negativo
    # pasaba la validacion y salia 401/404 en vez del 422 del contrato.
    screen_id: int = Path(ge=1),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    return await _serve(request, "screener:read", lambda db, key:
                        service.screener_matches_payload(db, key.tenant_id, screen_id, limit, offset=offset))


@public_router.get("/api/v1/community/theses")
async def community_theses(
    request: Request,
    query: str = Query(default="", max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    return await _serve(request, "community:read", lambda db, key:
                        service.community_feed_payload(db, limit=limit, offset=offset, query=query))


@public_router.get("/api/v1/community/theses/{publication_id}")
async def community_thesis(
    request: Request,
    publication_id: int = Path(ge=1),
    include_content: bool = False,
):
    return await _serve(request, "community:read", lambda db, key:
                        service.community_detail_payload(
                            db, publication_id, include_content=include_content))


# --- Gestión (sesión firmada; tenant y usuario salen de get_db) -----------


class CreateApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] | None = None
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=service.MAX_RATE_LIMIT)


def _tenant_user(db: Session) -> tuple[int, str]:
    tenant_id = db.info.get("tenant_id")
    user_id = db.info.get("user_id")
    if not tenant_id or not user_id:
        raise PublicApiError(401, "unauthorized", "Sesión no válida.")
    return int(tenant_id), str(user_id)


@management_router.get("/api-keys")
def list_api_keys(db: Session = Depends(get_db)):
    request_id = service.new_request_id()
    try:
        tenant_id, _ = _tenant_user(db)
        rows = db.scalars(
            select(ApiKey)
            .where(ApiKey.tenant_id == tenant_id)
            .order_by(ApiKey.created_at.desc())
            .limit(50)
        ).all()
        return service.ok_response(
            {"keys": [service.key_out(k) for k in rows],
             "scopes": list(service.SCOPES),
             "max_active_keys": service.MAX_ACTIVE_KEYS},
            request_id,
        )
    except PublicApiError as exc:
        return service.error_response(exc, request_id)


@management_router.post("/api-keys", status_code=201)
def create_api_key(body: CreateApiKeyIn, db: Session = Depends(get_db)):
    request_id = service.new_request_id()
    try:
        tenant_id, user_id = _tenant_user(db)
        key, plain = service.create_key(
            db, tenant_id=tenant_id, user_id=user_id, name=body.name,
            scopes=body.scopes, expires_in_days=body.expires_in_days,
            rate_limit_per_minute=body.rate_limit_per_minute,
        )
        response = service.ok_response(
            {"key": service.key_out(key), "secret": plain,
             "warning": "Guarda la clave ahora: no se volverá a mostrar."},
            request_id,
        )
        response.status_code = 201
        return response
    except PublicApiError as exc:
        return service.error_response(exc, request_id)


@management_router.delete("/api-keys/{key_id}")
def revoke_api_key(key_id: int, db: Session = Depends(get_db)):
    request_id = service.new_request_id()
    try:
        tenant_id, user_id = _tenant_user(db)
        key = db.scalar(
            select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        if key is None:
            raise PublicApiError(404, "not_found", "Esa clave no existe en tu cuenta.")
        if key.revoked_at is None:
            key.revoked_at = datetime.now(UTC)
            record_audit_event(
                db, action="api_key.revoke", resource_type="api_key", resource_id=str(key.id),
                tenant_id=tenant_id, user_id=user_id,
            )
            db.commit()
            db.refresh(key)
        return service.ok_response({"key": service.key_out(key)}, request_id)
    except PublicApiError as exc:
        return service.error_response(exc, request_id)
