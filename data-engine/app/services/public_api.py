"""API pública v1 de GerarAI: claves por usuario, scopes y payloads.

Contrato (documentado en docs/api-publica.md y /developers):

- Autenticación: ``Authorization: Bearer gerar_live_<prefijo>.<secreto>``
  o cabecera ``X-API-Key``. En BD solo vive el SHA-256 de la clave entera.
- Solo lectura. Scopes por bloque: research/valuation/thesis/portfolio/
  watchlist/screener/community (``<bloque>:read``). La cartera exige el scope
  ``portfolio:read`` explícito y solo devuelve datos del tenant dueño de
  la clave: no hay forma de pedir datos de otro usuario.
- Errores estándar ``{"error": {"code", "message", "request_id"}}`` y
  éxitos ``{"data": ..., "meta": {"request_id": ...}}``.
- Límite por clave (el de la fila, 60/min por defecto) y por IP, con
  cabeceras X-RateLimit-* y Retry-After al superarlos (app.core.rate_limit).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.local_date import as_date, local_today
from app.models.api_key import ApiKey
from app.models.entities import (
    Company,
    ProPickCandidate,
    ProPickRun,
    SavedScreen,
    SavedScreenMatch,
    Tenant,
    ThesisVersion,
    ValuationModel,
    ValuationOutput,
    WatchItem,
)
from app.schemas.public_v1 import PUBLIC_V1_RESPONSES
from app.services.audit_service import record_audit_event
from app.services.decision_valuation_units import value_currency as verified_value_currency

SCOPES = (
    "research:read",
    "valuation:read",
    "thesis:read",
    "portfolio:read",
    "watchlist:read",
    "screener:read",
    "community:read",
)
# Sin scopes pedidos: todo menos cartera y comunidad (incluye tus tesis
# privadas y el estado de adopción: se pide a propósito, como la cartera).
DEFAULT_SCOPES = tuple(s for s in SCOPES if s not in {"portfolio:read", "community:read"})
MAX_ACTIVE_KEYS = 10
DEFAULT_RATE_LIMIT = 60
MAX_RATE_LIMIT = 120
IP_RATE_LIMIT = 300
OPENAPI_IP_RATE_LIMIT = 60
WATCHLIST_PAGE_LIMIT = 500
KEY_PREFIX = "gerar_live_"


class PublicApiError(Exception):
    """Error del contrato público: código estable + mensaje para humanos."""

    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


def error_response(exc: PublicApiError, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "request_id": request_id,
            }
        },
        headers={"X-Request-Id": request_id, **exc.headers},
    )


def ok_response(data, request_id: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        content={"data": data, "meta": {"request_id": request_id}},
        headers={"X-Request-Id": request_id, **(headers or {})},
    )


# --- Claves ---------------------------------------------------------------


def hash_key(plain: str) -> str:
    return hashlib.sha256(plain.encode()).hexdigest()


def generate_key() -> tuple[str, str]:
    """(clave en claro, prefijo público). El claro se enseña una vez."""
    prefix = f"{KEY_PREFIX}{secrets.token_hex(4)}"
    return f"{prefix}.{secrets.token_urlsafe(32)}", prefix


def parse_prefix(plain: str) -> str | None:
    head, dot, secret = (plain or "").partition(".")
    if not dot or not secret or not head.startswith(KEY_PREFIX):
        return None
    return head


def validate_scopes(raw) -> list[str]:
    if raw is None:
        return list(DEFAULT_SCOPES)
    if not isinstance(raw, list) or not raw:
        raise PublicApiError(422, "validation_error", "scopes debe ser una lista no vacía.")
    unknown = [s for s in raw if s not in SCOPES]
    if unknown:
        raise PublicApiError(
            422, "validation_error",
            f"Scopes no válidos: {', '.join(map(str, unknown))}. Válidos: {', '.join(SCOPES)}.",
        )
    return [s for s in SCOPES if s in raw]


def key_out(key: ApiKey) -> dict:
    """Vista pública de una clave: nunca el hash ni el secreto."""
    return {
        "id": key.id,
        "name": key.name,
        "prefix": key.prefix,
        "scopes": list(key.scopes or []),
        "rate_limit_per_minute": key.rate_limit_per_minute,
        "created_at": _iso(key.created_at),
        "last_used_at": _iso(key.last_used_at),
        "expires_at": _iso(key.expires_at),
        "revoked_at": _iso(key.revoked_at),
        "active": key.revoked_at is None and not _expired(key),
    }


def _expired(key: ApiKey, now: datetime | None = None) -> bool:
    if key.expires_at is None:
        return False
    expires = key.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return expires <= (now or datetime.now(UTC))


def create_key(
    db: Session,
    *,
    tenant_id: int,
    user_id: str,
    name: str,
    scopes=None,
    expires_in_days: int | None = None,
    rate_limit_per_minute: int | None = None,
) -> tuple[ApiKey, str]:
    name = (name or "").strip()
    if not name or len(name) > 120:
        raise PublicApiError(422, "validation_error", "El nombre debe tener entre 1 y 120 caracteres.")
    if expires_in_days is not None and not (1 <= int(expires_in_days) <= 3650):
        raise PublicApiError(422, "validation_error", "expires_in_days debe estar entre 1 y 3650.")
    limit = DEFAULT_RATE_LIMIT if rate_limit_per_minute is None else int(rate_limit_per_minute)
    if not (1 <= limit <= MAX_RATE_LIMIT):
        raise PublicApiError(
            422, "validation_error",
            f"rate_limit_per_minute debe estar entre 1 y {MAX_RATE_LIMIT}.",
        )
    # Serializa altas del mismo tenant para que no rebasen la cuota por carrera.
    if db.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update()) is None:
        raise PublicApiError(401, "unauthorized", "Sesión no válida.")
    now = datetime.now(UTC)
    active = db.scalar(
        select(func.count(ApiKey.id)).where(
            ApiKey.tenant_id == tenant_id, ApiKey.revoked_at.is_(None),
            or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
        )
    )
    if (active or 0) >= MAX_ACTIVE_KEYS:
        raise PublicApiError(
            409, "key_limit_reached",
            f"Ya tienes {MAX_ACTIVE_KEYS} claves activas. Revoca una antes de crear otra.",
        )
    plain, prefix = generate_key()
    key = ApiKey(
        tenant_id=tenant_id,
        user_id=user_id,
        name=name,
        prefix=prefix,
        key_hash=hash_key(plain),
        scopes=validate_scopes(scopes),
        rate_limit_per_minute=limit,
        expires_at=(
            now + timedelta(days=int(expires_in_days))
            if expires_in_days is not None
            else None
        ),
        read_only=True,
    )
    db.add(key)
    db.flush()
    record_audit_event(
        db, action="api_key.create", resource_type="api_key", resource_id=str(key.id),
        tenant_id=tenant_id, user_id=user_id,
    )
    db.commit()
    db.refresh(key)
    return key, plain


def authenticate(db: Session, presented: str | None) -> ApiKey:
    """Clave presentada -> fila, o 401 genérico (sin distinguir el motivo)."""
    invalid = PublicApiError(
        401, "unauthorized", "Clave de API ausente o no válida.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    prefix = parse_prefix(presented or "")
    if prefix is None:
        raise invalid
    key = db.scalar(select(ApiKey).where(ApiKey.prefix == prefix))
    if key is None or not hmac.compare_digest(key.key_hash, hash_key(presented or "")):
        raise invalid
    if key.revoked_at is not None or _expired(key):
        raise invalid
    now = datetime.now(UTC)
    last = key.last_used_at
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    if last is None or (now - last).total_seconds() > 60:
        key.last_used_at = now
        db.commit()
    # Contexto de tenant para el loader criteria: toda lectura posterior
    # queda acotada al dueño de la clave aunque un payload olvide el filtro.
    db.info["tenant_id"] = key.tenant_id
    db.info["user_id"] = key.user_id
    return key


def presented_key(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-api-key") or None


def require_scope(key: ApiKey, scope: str) -> None:
    if scope not in (key.scopes or []):
        raise PublicApiError(
            403, "forbidden_scope",
            f"Esta clave no tiene el scope {scope}. Crea una clave con ese permiso en Ajustes.",
        )


async def enforce_limits(
    request: Request,
    key: ApiKey | None,
    *,
    ip_limit: int | None = None,
    count_ip: bool = True,
) -> dict:
    """Límite por clave y por IP; devuelve cabeceras X-RateLimit-*.

    ``count_ip=False`` cuenta solo el cubo de la clave: lo usa ``_serve``
    tras haber contado ya la IP antes de autenticar (así los intentos con
    clave mala también consumen presupuesto y el 401 lleva cabeceras).
    """
    from app.core.config import get_settings
    from app.core.rate_limit import _local_worker_divisor, public_client_ip, record_public_api_hit

    settings = get_settings()
    ip = public_client_ip(request, settings)
    buckets: list[tuple[str, int]] = []
    if key is not None:
        buckets.append((f"key:{key.id}", key.rate_limit_per_minute))
    if count_ip:
        default_ip_limit = IP_RATE_LIMIT if key else OPENAPI_IP_RATE_LIMIT
        buckets.append((f"ip:{ip}", ip_limit if ip_limit is not None else default_ip_limit))
    headers: dict[str, str] = {}
    for bucket, limit in buckets:
        try:
            count, retry_after, degraded = await record_public_api_hit(bucket, limit=limit)
        except Exception as exc:  # Redis caído en producción: fail-closed
            raise PublicApiError(
                503, "rate_limit_unavailable",
                "El límite de ritmo no está disponible. Reinténtalo en unos segundos.",
            ) from exc
        effective = max(1, limit // _local_worker_divisor()) if degraded else limit
        if bucket.startswith("key:") or key is None:
            headers = {
                "X-RateLimit-Limit": str(effective),
                "X-RateLimit-Remaining": str(max(0, effective - count)),
                "X-RateLimit-Reset": str(int(datetime.now(UTC).timestamp()) + retry_after),
            }
        if count > effective:
            raise PublicApiError(
                429, "rate_limited",
                f"Límite de {effective} peticiones por minuto superado.",
                headers={**headers, "Retry-After": str(retry_after)},
            )
    # Los manejadores globales de FastAPI también responden en nombre de v1.
    # Conservar solo las tres cifras medidas para esta petición, nunca la clave.
    request.state.public_api_rate_headers = headers
    return headers


# --- Payloads -------------------------------------------------------------


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _num(value) -> float | None:
    if value is None:
        return None
    return float(value) if isinstance(value, Decimal) else value


def company_out(company: Company) -> dict:
    return {
        "ticker": company.ticker,
        "name": company.name,
        "exchange": company.exchange,
        "currency": company.currency,
        "sector": company.sector,
        "industry": company.industry,
        "country": company.domicile_country,
        "isin": company.isin,
        "company_type": company.company_type,
        "valuation_model": company.valuation_model,
        "delisted_at": _iso(company.delisted_at),
        "updated_at": _iso(company.updated_at),
        "source": "GerarAI",
        "api_path": f"/api/v1/companies/{company.ticker}",
    }


def companies_payload(db: Session, query: str, sector: str, limit: int, offset: int) -> dict:
    stmt = select(Company)
    if query:
        like = f"%{query}%"
        stmt = stmt.where(or_(Company.ticker.ilike(like), Company.name.ilike(like)))
    if sector:
        stmt = stmt.where(Company.sector.ilike(sector))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    # Mismo guarda que watchlist/propicks/comunidad: un offset mayor que
    # el bigint de Postgres era un 500, no una página vacía.
    rows = db.scalars(
        stmt.order_by(Company.ticker).limit(limit).offset(offset)
    ).all() if offset <= 2**63 - 1 else []
    # Misma señal de paginación que watchlist y screener matches:
    # has_more/next_offset para continuar sin adivinar desde total.
    has_more = offset + len(rows) < total
    return {
        "companies": [company_out(c) for c in rows],
        "total": total,
        "returned": len(rows),
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + len(rows) if has_more else None,
    }


def find_company(db: Session, ticker: str) -> Company:
    company = db.scalar(
        select(Company).where(func.upper(Company.ticker) == ticker.strip().upper())
    )
    if company is None:
        raise PublicApiError(404, "not_found", f"No hay ninguna empresa con ticker {ticker}.")
    return company


def _latest_published_thesis(db: Session, tenant_id: int, company_id: int) -> ThesisVersion | None:
    return db.scalar(
        select(ThesisVersion)
        .where(
            ThesisVersion.tenant_id == tenant_id,
            ThesisVersion.company_id == company_id,
            ThesisVersion.status == "published",
        )
        .order_by(ThesisVersion.version.desc())
        .limit(1)
    )


def _thesis_price_as_of(raw: object, thesis: ThesisVersion) -> str | None:
    if not isinstance(raw, str):
        return None
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        return None
    created = as_date(thesis.created_at)
    # No tomar la fecha de edición de la tesis ni la de una cotización actual.
    return day.isoformat() if created and day <= min(created, local_today()) else None


def valuation_payload(db: Session, tenant_id: int, company: Company) -> dict:
    thesis = _latest_published_thesis(db, tenant_id, company.id)
    outputs = db.execute(
        select(ValuationOutput, ValuationModel)
        .join(ValuationModel, ValuationModel.id == ValuationOutput.valuation_model_id)
        .where(
            ValuationOutput.tenant_id == tenant_id,
            ValuationModel.company_id == company.id,
        )
        .order_by(ValuationOutput.created_at.desc())
        .limit(12)
    ).all()
    if thesis is None and not outputs:
        raise PublicApiError(
            404, "not_found",
            f"Todavía no hay valoración publicada de {company.ticker} en tu cuenta.",
        )
    data: dict = {
        "ticker": company.ticker,
        "name": company.name,
        "currency": None,
        "company_currency": company.currency,
        "source": "GerarAI",
        "api_path": f"/api/v1/companies/{company.ticker}/valuation",
    }
    if thesis is not None:
        basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
        thesis_currency = verified_value_currency(basis.get("value_currency"))
        price = _num(thesis.current_price)
        data["currency"] = thesis_currency
        data["thesis"] = {
            "version": thesis.version,
            "rating": thesis.rating,
            "current_price": price,
            "price_currency": verified_value_currency(basis.get("price_currency")) if price else None,
            "price_as_of": _thesis_price_as_of(basis.get("price_as_of"), thesis) if price else None,
            "value_currency": thesis_currency,
            "bear_value": _num(thesis.bear_value),
            "base_value": _num(thesis.base_value),
            "bull_value": _num(thesis.bull_value),
            "expected_value": _num(thesis.expected_value),
            "margin_of_safety": _num(thesis.margin_of_safety),
            "scenario_probabilities": thesis.scenario_probabilities,
            "updated_at": _iso(thesis.updated_at),
        }
    if outputs:
        seen: set[str] = set()
        scenarios = []
        for output, model in outputs:
            if output.scenario in seen:
                continue
            seen.add(output.scenario)
            payload = output.output_payload if isinstance(output.output_payload, dict) else {}
            scenarios.append({
                "scenario": output.scenario,
                "model_type": model.model_type,
                "value_per_share": _num(output.value_per_share),
                "value_currency": verified_value_currency(payload.get("value_currency")),
                "equity_value": _num(output.equity_value),
                "margin_of_safety": _num(output.margin_of_safety),
                "updated_at": _iso(output.created_at),
            })
        data["model_outputs"] = scenarios
        if thesis is None:
            currencies = {scenario["value_currency"] for scenario in scenarios}
            if len(currencies) == 1:
                data["currency"] = currencies.pop()
    return data


def thesis_payload(db: Session, tenant_id: int, company: Company, include_markdown: bool) -> dict:
    thesis = _latest_published_thesis(db, tenant_id, company.id)
    if thesis is None:
        raise PublicApiError(
            404, "not_found",
            f"Todavía no hay tesis publicada de {company.ticker} en tu cuenta.",
        )
    data = {
        "ticker": company.ticker,
        "name": company.name,
        "version": thesis.version,
        "status": thesis.status,
        "rating": thesis.rating,
        "executive_summary": thesis.executive_summary,
        "hypothesis": thesis.hypothesis,
        "catalysts": thesis.catalysts,
        "invalidation_criteria": thesis.invalidation_criteria,
        "scenario_probabilities": thesis.scenario_probabilities,
        "scores": {
            "data_confidence": thesis.data_confidence_score,
            "source_coverage": thesis.source_coverage_score,
            "red_team": thesis.red_team_score,
            "valuation_risk": thesis.valuation_risk_score,
        },
        "updated_at": _iso(thesis.updated_at),
        "source": "GerarAI",
        "api_path": f"/api/v1/companies/{company.ticker}/thesis",
    }
    if include_markdown:
        data["markdown"] = thesis.thesis_markdown
    return data


def portfolio_payload(db: Session, tenant_id: int) -> dict:
    # Misma lectura canónica que la de Asistenta (EUR, sin totales parciales).
    from app.services.asistenta_lectura import cartera_payload

    data = cartera_payload(db, tenant_id)
    data["source"] = "GerarAI"
    data["api_path"] = "/api/v1/portfolio"
    return data


def watchlist_payload(db: Session, tenant_id: int, *, limit: int = WATCHLIST_PAGE_LIMIT, offset: int = 0) -> dict:
    # A sentinel gives a next-page signal without a second query or a full count.
    # Offset is a signed SQL integer; beyond that range report an empty page.
    rows = db.scalars(
        select(WatchItem)
        .where(WatchItem.tenant_id == tenant_id)
        .order_by(WatchItem.symbol, WatchItem.id)
        .limit(limit + 1)
        .offset(offset)
    ).all() if offset <= 2**63 - 1 else []
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "items": [
            {
                "symbol": row.symbol,
                "company": row.company,
                "added_at": _iso(row.created_at),
                "api_path": f"/api/v1/companies/{row.symbol}",
            }
            for row in rows
        ],
        "total": len(rows),  # v1 compatibility: number returned, not a full count.
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + len(rows) if has_more else None,
        "source": "GerarAI",
        "api_path": "/api/v1/watchlist",
    }


def screener_screens_payload(db: Session, tenant_id: int) -> dict:
    rows = db.scalars(
        select(SavedScreen)
        .where(SavedScreen.tenant_id == tenant_id)
        .order_by(SavedScreen.name)
        .limit(200)
    ).all()
    counts = dict(
        db.execute(
            select(SavedScreenMatch.saved_screen_id, func.count(SavedScreenMatch.id))
            .where(
                SavedScreenMatch.tenant_id == tenant_id,
                SavedScreenMatch.active.is_(True),
            )
            .group_by(SavedScreenMatch.saved_screen_id)
        ).all()
    )
    return {
        "screens": [
            {
                "id": row.id,
                "name": row.name,
                "description": row.description,
                "criteria": row.criteria,
                "ranking_formula": row.ranking_formula,
                "ranking_direction": row.ranking_direction,
                "active": row.active,
                "last_run_at": _iso(row.last_run_at),
                "matches_count": counts.get(row.id, 0),
                "matches_api_path": f"/api/v1/screener/screens/{row.id}/matches",
            }
            for row in rows
        ],
        "total": len(rows),
        "source": "GerarAI",
        "api_path": "/api/v1/screener/screens",
    }


def screener_matches_payload(db: Session, tenant_id: int, screen_id: int, limit: int, *, offset: int = 0) -> dict:
    screen = db.scalar(
        select(SavedScreen).where(
            SavedScreen.id == screen_id, SavedScreen.tenant_id == tenant_id
        )
    )
    if screen is None:
        raise PublicApiError(404, "not_found", "Ese screener guardado no existe en tu cuenta.")
    base = (
        select(SavedScreenMatch, Company)
        .join(Company, Company.id == SavedScreenMatch.company_id)
        .where(
            SavedScreenMatch.tenant_id == tenant_id,
            SavedScreenMatch.saved_screen_id == screen_id,
            SavedScreenMatch.active.is_(True),
        )
    )
    # total es el total real de resultados, no los devueltos tras limit:
    # con limit=10 y 12 matches, total=12 y returned=10.
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(
        base.order_by(Company.ticker, SavedScreenMatch.id).limit(limit + 1).offset(offset)
    ).all() if offset <= 2**63 - 1 else []
    has_more = len(rows) > limit
    rows = rows[:limit]
    return {
        "screen": {
            "id": screen.id,
            "name": screen.name,
            "active": screen.active,
            "criteria": screen.criteria,
            "last_run_at": _iso(screen.last_run_at),
        },
        "matches": [
            {
                "ticker": company.ticker,
                "name": company.name,
                "result": match.result,
                "first_matched_at": _iso(match.first_matched_at),
                "last_matched_at": _iso(match.last_matched_at),
                "api_path": f"/api/v1/companies/{company.ticker}",
            }
            for match, company in rows
        ],
        "total": total,
        "returned": len(rows),
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "next_offset": offset + len(rows) if has_more else None,
        "source": "GerarAI",
        "api_path": f"/api/v1/screener/screens/{screen_id}/matches",
    }

def propicks_payload(db: Session, tenant_id: int, limit: int = 20, *, offset: int = 0) -> dict:
    """Selección ProPicks vigente, con la misma regla que la página web.

    Primero el último run utilizable (completed con aptos) del dueño de la
    clave; si su cuenta aún no tiene uno útil, la selección pública ya
    ejecutada por otro workspace, marcada ``shared`` (solo lectura: el
    embudo es sobre datos de mercado, nunca cartera ni watchlist ajenas).
    Sin run utilizable en ningún sitio: ``run`` nulo y lista vacía, no 404.
    """
    limit = max(1, min(100, limit))
    usable = (ProPickRun.status == "completed", ProPickRun.passed_count > 0)
    run = db.scalar(
        select(ProPickRun)
        .where(ProPickRun.tenant_id == tenant_id, *usable)
        .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
        .limit(1)
    )
    shared = False
    if run is None:
        run = db.scalar(
            # nosemgrep: gerarai-tenant-include-all-in-api -- fallback de solo lectura a la seleccion publica ya ejecutada por otro workspace, igual que la pagina ProPicks.
            select(ProPickRun)
            .where(*usable)
            .order_by(ProPickRun.as_of.desc(), ProPickRun.id.desc())
            .limit(1)
            .execution_options(include_all_tenants=True)
        )
        shared = run is not None and run.tenant_id != tenant_id
    if run is None:
        return {
            "run": None, "picks": [], "total": 0, "returned": 0,
            "limit": limit, "offset": offset,
            "has_more": False, "next_offset": None, "shared": False,
            "note": "Todavía no hay una selección ProPicks utilizable.",
            "source": "GerarAI", "api_path": "/api/v1/propicks",
        }
    base = (
        select(ProPickCandidate, Company)
        .join(Company, Company.id == ProPickCandidate.company_id)
        .where(
            ProPickCandidate.run_id == run.id,
            ProPickCandidate.tenant_id == run.tenant_id,
            ProPickCandidate.passed.is_(True),
        )
    )
    if shared:
        # nosemgrep: gerarai-tenant-include-all-in-api -- solo aplica cuando el run ya se identifico como compartido publico de solo lectura.
        base = base.execution_options(include_all_tenants=True)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(
        base.order_by(
            ProPickCandidate.rank.asc().nulls_last(),
            ProPickCandidate.score.desc().nulls_last(),
            Company.ticker,
        ).limit(limit).offset(offset)
    ).all() if offset <= 2**63 - 1 else []
    return {
        "run": {
            "id": run.id, "as_of": _iso(run.as_of), "status": run.status,
            "funnel_version": run.funnel_version,
            "universe_size": run.universe_size,
            "passed_count": run.passed_count, "top_n": run.top_n,
            "shared": shared,
        },
        "picks": [
            {
                "rank": cand.rank, "ticker": company.ticker,
                "name": company.name, "sector": company.sector,
                "currency": company.currency, "score": _num(cand.score),
                "metrics": cand.metrics, "coverage": cand.coverage,
                "api_path": f"/api/v1/companies/{company.ticker}",
                "thesis_api_path": f"/api/v1/companies/{company.ticker}/thesis",
                "valuation_api_path": f"/api/v1/companies/{company.ticker}/valuation",
            }
            for cand, company in rows
        ],
        "total": total, "returned": len(rows), "limit": limit,
        "offset": offset,
        "has_more": offset + len(rows) < total,
        "next_offset": offset + len(rows) if offset + len(rows) < total else None,
        "shared": shared,
        "note": (
            "Selección pública compartida en solo lectura; tu cuenta aún no "
            "tiene un run ProPicks utilizable propio. Investigación, no "
            "asesoramiento financiero."
            if shared else
            "Investigación, no asesoramiento financiero."
        ),
        "source": "GerarAI", "api_path": "/api/v1/propicks",
    }


# --- OpenAPI público ------------------------------------------------------

_ERROR_SCHEMA = {
    "type": "object",
    "description": "Error estándar de la v1: código estable, mensaje y request_id.",
    "properties": {
        "error": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "example": "unauthorized"},
                "message": {"type": "string"},
                "request_id": {"type": "string"},
            },
            "required": ["code", "message", "request_id"],
        }
    },
    "required": ["error"],
}



COMMUNITY_CONTENT_MAX_CHARS = 20_000


def community_feed_payload(db: Session, *, limit: int = 50, offset: int = 0, query: str = "") -> dict:
    """Feed de comunidad visible para el dueño de la clave (misma
    visibilidad que la web: públicas/de pago + las suyas; nunca privadas
    ajenas ni texto tras paywall sin derecho)."""
    from app.services import community_thesis_service as community

    try:
        data = community.feed(db, limit=limit, offset=offset, query=query or None)
    except community.CommunityThesisError as exc:
        raise PublicApiError(exc.status, "not_found" if exc.status == 404 else "validation_error", exc.message) from exc
    return {**data, "source": "GerarAI", "api_path": "/api/v1/community/theses"}


def community_detail_payload(db: Session, publication_id: int, *, include_content: bool = False) -> dict:
    """Detalle acotado: sin chunks crudos; el texto solo si se pide y con
    techo declarado (``content_truncated``), solo si puede leerlo entero."""
    from app.services import community_thesis_service as community

    try:
        data = community.detail(db, publication_id)
    except community.CommunityThesisError as exc:
        raise PublicApiError(exc.status, "not_found" if exc.status == 404 else "validation_error", exc.message) from exc
    chunks = data.pop("chunks", [])
    data["chunk_count"] = len(chunks)
    if include_content and data.get("can_read_full"):
        text = "\n\n".join(str(c.get("content") or "") for c in chunks)
        data["content"] = text[:COMMUNITY_CONTENT_MAX_CHARS]
        data["content_truncated"] = len(text) > COMMUNITY_CONTENT_MAX_CHARS
    else:
        data["content"] = None
        data["content_truncated"] = False
    data["source"] = "GerarAI"
    data["api_path"] = f"/api/v1/community/theses/{publication_id}"
    return data


_ERROR_EXAMPLES = {
    "401": ("unauthorized", "Clave de API ausente o no válida."),
    "403": ("forbidden_scope", "Esta clave no tiene el scope necesario."),
    "404": ("not_found", "No existe (o no es de tu cuenta)."),
    "405": ("method_not_allowed", "La API pública v1 es de solo lectura: usa GET."),
    "422": ("validation_error", "Parámetros no válidos."),
    "429": ("rate_limited", "Límite de peticiones por minuto superado."),
    "500": ("internal_error", "Error interno."),
    "502": ("engine_unavailable", "El motor de datos no responde."),
    "503": ("rate_limit_unavailable", "El límite de ritmo no está disponible."),
}

_RESPONSE_HEADERS = {
    "X-Request-Id": {
        "description": "Identificador de la petición (meta.request_id en éxitos).",
        "schema": {"type": "string"},
    },
    "X-RateLimit-Limit": {
        "description": "Límite por minuto del último cubo medido (clave o IP).",
        "schema": {"type": "integer"},
    },
    "X-RateLimit-Remaining": {
        "description": "Peticiones restantes en la ventana actual.",
        "schema": {"type": "integer"},
    },
    "X-RateLimit-Reset": {
        "description": "Epoch (segundos) en que se reinicia la ventana.",
        "schema": {"type": "integer"},
    },
}


def _error_response(status: str, description: str) -> dict:
    code, message = _ERROR_EXAMPLES[status]
    headers = dict(_RESPONSE_HEADERS)
    if status == "405":
        # Lo genera el relay Next sin pasar por el contador: no se
        # anuncian cabeceras de límite que esa respuesta no lleva.
        headers = {"X-Request-Id": _RESPONSE_HEADERS["X-Request-Id"],
                   "Allow": {"description": "Métodos admitidos: GET, HEAD.",
                             "schema": {"type": "string", "example": "GET, HEAD"}}}
    if status in ("429", "503"):
        headers["Retry-After"] = {
            "description": "Segundos a esperar antes de reintentar.",
            "schema": {"type": "integer"},
        }
    if status == "503":
        description += (
            ". Si el contador falla antes de medir la cuota, rate_limit_unavailable no devuelve "
            "X-RateLimit-*. Si ya se midió otro límite, conserva esas cabeceras. "
            "Retry-After solo se incluye si el servicio puede indicar un plazo de reintento."
        )
        for name in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "Retry-After"):
            headers[name] = {**headers[name], "required": False}
    if status == "401":
        headers["WWW-Authenticate"] = {
            "description": "Esquema esperado: Bearer.",
            "schema": {"type": "string", "example": "Bearer"},
        }
    return {
        "description": description,
        "headers": headers,
        "content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/Error"},
            "example": {"error": {
                "code": code, "message": message,
                "request_id": "0123456789abcdef",
            }},
        }},
    }


def _op(summary: str, scope: str | None, params: list | None = None, *,
        success_schema: str | None = None, operation_id: str | None = None) -> dict:
    op: dict = {
        "summary": summary,
        "tags": ["API pública v1"],
        "responses": {
            "200": {
                "description": "OK: {data, meta.request_id}",
                "headers": dict(_RESPONSE_HEADERS),
            },
            "401": _error_response("401", "Clave ausente, revocada o caducada"),
            "403": _error_response("403", "La clave no tiene el scope necesario"),
            "404": _error_response("404", "No existe (o no es de tu cuenta)"),
            "405": _error_response("405", "Método no admitido: la v1 es solo GET"),
            "422": _error_response("422", "Parámetros no válidos"),
            "429": _error_response("429", "Límite por clave/IP superado; mira Retry-After"),
            "500": _error_response("500", "Error interno; conserva X-Request-Id"),
            "502": _error_response("502", "Proveedor externo no disponible"),
            "503": _error_response("503", "Servicio temporalmente no disponible"),
        },
    }
    if operation_id:
        op["operationId"] = operation_id
    if success_schema:
        op["responses"]["200"]["content"] = {"application/json": {"schema": {
            "$ref": f"#/components/schemas/{success_schema}",
        }}}
    if scope:
        op["x-required-scope"] = scope
    if scope or summary.startswith("Clave actual"):
        # Bearer o X-API-Key: dos esquemas alternativos, no ambos a la vez.
        op["security"] = [{"bearerAuth": []}, {"apiKeyHeader": []}]
    if params:
        op["parameters"] = params
    return op


def _path_param(name: str, description: str) -> dict:
    schema: dict = {"type": "string", "example": "MSFT"}
    if name.endswith("_id"):
        schema = {"type": "integer", "minimum": 1, "example": 5}
    return {"name": name, "in": "path", "required": True,
            "schema": schema, "description": description}


def openapi_document() -> dict:
    ticker = [_path_param("ticker", "Ticker de la empresa, p. ej. el de su ficha")]
    discovery = _op("Este documento OpenAPI (sin clave)", None, [{
        "name": "format", "in": "query", "schema": {"type": "string"},
        "description": "Usa raw para importar OpenAPI directamente; sin raw se conserva {data, meta}.",
        "example": "raw",
    }], success_schema="PublicOpenApiResponse", operation_id="getOpenApi")
    discovery_ok = discovery["responses"]["200"]
    discovery_ok["description"] = "Documento OpenAPI 3.1 (format=raw) o envoltorio {data, meta}"
    media = discovery_ok["content"]["application/json"]
    media["schema"] = {"oneOf": [media["schema"], {"$ref": "#/components/schemas/PublicOpenApiDocument"}]}
    # Discovery no entra en una sesión de datos: si falla su único contador
    # no existe otra cuota medida ni un plazo conocido para volver a intentar.
    discovery["responses"]["503"].update({
        "description": "Contador de ritmo no disponible (rate_limit_unavailable). Sin cuota medida ni Retry-After.",
        "headers": {"X-Request-Id": _RESPONSE_HEADERS["X-Request-Id"]},
    })
    # Todos los sobres 200 tipados (app.schemas.public_v1) con sus
    # submodelos: ningún endpoint v1 anuncia ya un 200 sin esquema.
    response_schemas: dict = {}
    for model in PUBLIC_V1_RESPONSES:
        schema = model.model_json_schema(ref_template="#/components/schemas/{model}")
        response_schemas.update(schema.pop("$defs", {}))
        response_schemas[model.__name__] = schema
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "GerarAI API pública",
            "version": "1.0.0",
            "description": (
                "API de solo lectura de GerarAI. Crea tu clave en Ajustes → "
                "Conexiones → API pública y envíala como "
                "`Authorization: Bearer gerar_live_...` (o `X-API-Key`). "
                "Cada clave solo ve los datos de su cuenta. Sin CORS: es una "
                "API servidor-a-servidor; no pongas tu clave en código de "
                "navegador, llama desde tu backend. Sin sandbox anónimo: "
                "este documento y /developers son públicos, los datos "
                "exigen tu clave. Investigación, no asesoramiento financiero."
            ),
        },
        "servers": [{"url": "https://gerarai.es", "description": "Producción"}],
        "components": {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http", "scheme": "bearer",
                    "description": "Clave creada en Ajustes → Conexiones → API pública, "
                                   "como Authorization: Bearer gerar_live_...",
                },
                "apiKeyHeader": {
                    "type": "apiKey", "in": "header", "name": "X-API-Key",
                    "description": "La misma clave en la cabecera X-API-Key "
                                   "(alternativa a Bearer, no un segundo secreto).",
                },
            },
            "schemas": {"Error": _ERROR_SCHEMA, **response_schemas},
        },
        "paths": {
            "/api/v1/openapi.json": {"get": discovery},
            "/api/v1/me": {"get": _op("Clave actual: nombre, scopes y límite", None,
                success_schema="PublicMeResponse", operation_id="getMe")},
            "/api/v1/companies": {"get": _op(
                "Buscar empresas del universo GerarAI", "research:read",
                [
                    {"name": "query", "in": "query", "schema": {"type": "string", "maxLength": 120}},
                    {"name": "sector", "in": "query", "schema": {"type": "string", "maxLength": 120}},
                    {"name": "limit", "in": "query",
                     "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50}},
                    {"name": "offset", "in": "query",
                     "schema": {"type": "integer", "minimum": 0, "default": 0}},
                ], success_schema="PublicCompaniesResponse",
                operation_id="listCompanies")},
            "/api/v1/companies/{ticker}": {"get": _op(
                "Ficha básica de una empresa", "research:read", ticker,
                success_schema="PublicCompanyResponse",
                operation_id="getCompany")},
            "/api/v1/companies/{ticker}/valuation": {"get": _op(
                "Valoración de tu cuenta: escenarios de la tesis y salidas del modelo",
                "valuation:read", ticker,
                success_schema="PublicValuationResponse",
                operation_id="getCompanyValuation")},
            "/api/v1/companies/{ticker}/thesis": {"get": _op(
                "Última tesis publicada de tu cuenta (resumen; markdown opcional)",
                "thesis:read",
                ticker + [{"name": "include_markdown", "in": "query",
                           "schema": {"type": "boolean", "default": False}}],
                success_schema="PublicThesisResponse",
                operation_id="getCompanyThesis")},
            "/api/v1/portfolio": {"get": _op(
                "Cartera del dueño de la clave (posiciones y valor en EUR)",
                "portfolio:read", success_schema="PublicPortfolioResponse",
                operation_id="getPortfolio")},
            "/api/v1/propicks": {"get": _op(
                "Selección ProPicks vigente (run utilizable propio o compartido)",
                "research:read",
                [{"name": "limit", "in": "query",
                  "schema": {"type": "integer", "minimum": 1, "maximum": 100,
                             "default": 20}},
                 {"name": "offset", "in": "query",
                  "schema": {"type": "integer", "minimum": 0, "default": 0}}],
                success_schema="PublicProPicksResponse",
                operation_id="listProPicks")},
            "/api/v1/watchlist": {"get": _op(
                "Watchlist del dueño de la clave, ordenada por símbolo", "watchlist:read",
                [
                    {"name": "limit", "in": "query", "schema": {
                        "type": "integer", "minimum": 1, "maximum": WATCHLIST_PAGE_LIMIT,
                        "default": WATCHLIST_PAGE_LIMIT}},
                    # Sin maximum: la ruta acepta cualquier offset >= 0 y
                    # uno enorme devuelve pagina vacia (guarda bigint en
                    # watchlist_payload), como el resto de listas v1. El
                    # maximum 100000 que anunciaba el contrato no existia
                    # en el servidor y un cliente generado rechazaba
                    # paginas que la API si sirve.
                    {"name": "offset", "in": "query", "schema": {
                        "type": "integer", "minimum": 0, "default": 0}},
                ], success_schema="PublicWatchlistResponse",
                operation_id="listWatchlist")},
            "/api/v1/screener/screens": {"get": _op(
                "Screeners guardados del dueño de la clave", "screener:read",
                success_schema="PublicScreensResponse",
                operation_id="listScreens")},
            "/api/v1/screener/screens/{screen_id}/matches": {"get": _op(
                "Coincidencias activas de un screener guardado", "screener:read",
                [_path_param("screen_id", "Id del screener guardado"),
                 {"name": "limit", "in": "query",
                  "schema": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100}},
                 {"name": "offset", "in": "query",
                  "schema": {"type": "integer", "minimum": 0, "default": 0}}],
                success_schema="PublicScreenMatchesResponse",
                operation_id="listScreenMatches")},
            "/api/v1/community/theses": {"get": _op(
                "Feed de tesis de la comunidad visible para tu cuenta (públicas y tuyas)",
                "community:read",
                [{"name": "query", "in": "query", "schema": {"type": "string", "maxLength": 120}},
                 {"name": "limit", "in": "query",
                  "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50}},
                 {"name": "offset", "in": "query",
                  "schema": {"type": "integer", "minimum": 0, "default": 0}}],
                success_schema="PublicCommunityFeedResponse",
                operation_id="listCommunityTheses")},
            "/api/v1/community/theses/{publication_id}": {"get": _op(
                "Detalle de una tesis de la comunidad (texto opcional acotado si puedes leerla)",
                "community:read",
                [_path_param("publication_id", "Id de la publicación en el feed"),
                 {"name": "include_content", "in": "query",
                  "schema": {"type": "boolean", "default": False}}],
                success_schema="PublicCommunityThesisResponse",
                operation_id="getCommunityThesis")},
        },
        "x-scopes": list(SCOPES),
        "x-auth": {
            "type": "api-key",
            "headers": ["Authorization: Bearer <clave>", "X-API-Key: <clave>"],
            "create_key_at": "https://gerarai.es/settings/conexiones",
            "session_cookies_accepted": False,
        },
        "x-cors": {
            "enabled": False,
            "note": "Sin Access-Control-Allow-Origin a propósito: llama "
                    "desde tu servidor y no expongas la clave en el navegador.",
        },
        "x-mcp": {
            "discovery": "https://gerarai.es/.well-known/mcp.json",
            "endpoint": "https://gerarai.es/api/mcp",
            "read_only": True,
            "same_api_key": True,
        },
        "x-sandbox": None,
        "x-rate-limit": {
            "per_key_per_minute_default": DEFAULT_RATE_LIMIT,
            "per_key_per_minute_max": MAX_RATE_LIMIT,
            "per_ip_per_minute": IP_RATE_LIMIT,
            "headers": ["X-RateLimit-Limit", "X-RateLimit-Remaining",
                        "X-RateLimit-Reset", "Retry-After"],
        },
    }
