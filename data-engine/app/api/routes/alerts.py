import logging
import os
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.ui_errors import ui_error
from app.models import AlertDelivery, AlertRule, Company, NewsEvent, ResearchAlert
from app.models.entities import InsiderFiling, InsiderTransaction
from app.schemas import (
    AlertAnalysisReadOut,
    AlertRuleOut,
    AlertsTelegramStatusOut,
    OpenAlertsCountOut,
    ResearchAlertAction,
    ResearchAlertChannels,
    ResearchAlertOut,
)
from app.services.alert_rule_service import AlertRuleService

logger = logging.getLogger(__name__)
from app.services.company_resolver import resolve_company
from app.services.notification_service import NotificationService
from app.services.review_alert_service import ReviewAlertService

router = APIRouter()

# Tipos operativos que nunca son una alerta del inversor. Los nuevos ya llevan
# metadata.audience=internal_ops; esta lista oculta también las filas antiguas
# anteriores a esa marca (el feed mostraba «Cola finnhub atascada»).
INTERNAL_ALERT_TYPES = frozenset({
    "typesafe_credit_exhausted",
    "queue_stuck",
    "queue_deadletter_growth",
    "source_freshness",
    "source_health",
    "db_connection",
})


_PRICE_DIRECTION: dict[str, frozenset[str]] = {
    "price_above": frozenset({">", ">="}),
    "price_below": frozenset({"<", "<="}),
}


_MAX_ALERT_PRICE = Decimal("99999999999999.999999")


_COMPOUND_ALERT_TYPES = frozenset({"ma_cross", "combined"})


def _require_compound_alerts_enabled(alert_type: str) -> None:
    """Tras ALERTAS_COMBINADAS_ENABLED (apagado por defecto): sin flag, 404."""
    if alert_type in _COMPOUND_ALERT_TYPES and not getattr(
        get_settings(), "alertas_combinadas_enabled", False
    ):
        raise HTTPException(
            status_code=404, detail="Las alertas combinadas no están activadas"
        )


class ManualAlertCreate(BaseModel):
    ticker: str = Field(min_length=1, max_length=20)
    alert_type: Literal[
        "price_above", "price_below", "price_change", "news", "earnings",
        "ma_cross", "combined",
    ]
    operator: Literal[">", "<", ">=", "<=", "=="] = "=="
    value: float | str = 1
    #: Condición completa en alertas por cruce de medias y combinadas
    #: (ver app.services.alert_conditions); obligatoria en esos tipos.
    spec: dict | None = None

    @field_validator("value")
    @classmethod
    def _finite_value(cls, value: float | str) -> float | str:
        from app.services.alert_rule_service import _is_non_finite

        if _is_non_finite(value):
            raise ValueError("value must be a finite number")
        return value

    @model_validator(mode="after")
    def _numeric_threshold(self) -> "ManualAlertCreate":
        _validate_alert_threshold(self.alert_type, self.operator, self.value)
        return self


def _validate_alert_threshold(alert_type: str, operator: str, value: float | str) -> None:
    """Reglas de negocio del umbral, compartidas por el alta y la edicion.

    Las alertas de precio y de cambio comparan numeros: un umbral de texto
    («abc», «1,234») se guardaba igual y la regla no podia dispararse nunca,
    sin ningun aviso (``_matches`` solo admite == / != sobre texto).
    """
    from app.services.alert_rule_service import _numeric_threshold

    if alert_type not in {"price_above", "price_below", "price_change"}:
        return
    threshold = _numeric_threshold(value)
    if threshold is None:
        raise ValueError("El umbral de una alerta de precio o de cambio debe ser un número")
    if alert_type not in _PRICE_DIRECTION:
        return
    # La web deriva el operador del tipo («por encima» = «>», «por debajo» = «<»)
    # y exige un precio > 0; la API aceptaba price_above con «<» (avisaba al BAJAR
    # de un precio llamado «por encima») y umbrales 0 o negativos, que se cumplen
    # siempre o nunca. Se rechaza igual que en la web.
    if operator not in _PRICE_DIRECTION[alert_type]:
        raise ValueError(
            "El operador no coincide con la dirección de la alerta: "
            "«por encima» usa > o >=, «por debajo» usa < o <="
        )
    if threshold <= 0:
        raise ValueError("El precio de la alerta debe ser mayor que 0")
    # 1e308 pasaba: «por encima de 1e308» no avisa nunca y «por debajo»
    # avisa siempre. Mismo techo que el precio de una operacion (Numeric(20, 6)).
    if Decimal(str(value).strip()) > _MAX_ALERT_PRICE:
        raise ValueError("El precio de la alerta es demasiado alto")


class AlertRuleUpdate(BaseModel):
    """Edicion parcial de una regla existente.

    Solo campos de la regla: ni ``tenant_id`` ni ``company_id`` se aceptan. La
    compania se cambia con ``ticker``, resuelto por la propia ruta; la regla se
    carga con el filtro de tenant de la sesion, asi que un id de otra cuenta
    responde 404 y nunca se puede mover una regla ajena.
    """

    alert_type: Literal[
        "price_above", "price_below", "price_change", "news", "earnings",
        "ma_cross", "combined",
    ] | None = None
    operator: Literal[">", "<", ">=", "<=", "=="] | None = None
    value: float | str | None = None
    spec: dict | None = None
    ticker: str | None = Field(default=None, min_length=1, max_length=20)
    channels: list[Literal["in_app", "telegram"]] | None = None
    active: bool | None = None
    #: Fin del silencio. ``null`` explicito lo quita; ausente no lo toca.
    snoozed_until: datetime | None = None

    @field_validator("value")
    @classmethod
    def _finite_value(cls, value: float | str | None) -> float | str | None:
        from app.services.alert_rule_service import _is_non_finite

        if value is not None and _is_non_finite(value):
            raise ValueError("value must be a finite number")
        return value


def _is_unverified_stub(company: Company) -> bool:
    """Ficha creada solo con el ticker y nunca enriquecida (nombre = ticker, bolsa desconocida)."""
    return (
        (company.name or "").strip().upper() == (company.ticker or "").strip().upper()
        and (company.exchange or "UNKNOWN").strip().upper() == "UNKNOWN"
        and company.company_type == "research_candidate"
    )


@router.post("", response_model=AlertRuleOut, status_code=201)
def create_alert(
    payload: ManualAlertCreate, db: Session = Depends(get_db)
) -> AlertRule:
    company = resolve_company(db, payload.ticker)
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    if _is_unverified_stub(company):
        # /companies/ensure crea una ficha minima para cualquier ticker con formato valido;
        # si Finnhub no la reconocio (sigue sin nombre ni bolsa), no se crean alertas sobre ella.
        raise ui_error(422, "symbol_not_recognized", ticker=company.ticker)
    _require_compound_alerts_enabled(payload.alert_type)
    try:
        rule = AlertRuleService().create(
            db,
            company,
            rule_type=payload.alert_type,
            operator=payload.operator,
            value=payload.value,
            spec=payload.spec,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from app.services.product_metrics import emit_product_event

    kind = {
        "price_above": "precio",
        "price_below": "precio",
        "price_change": "precio",
        "earnings": "resultados",
        "ma_cross": "combinada",
        "combined": "combinada",
    }.get(payload.alert_type, "otra")
    emit_product_event(db, "alert_created", {"kind": kind})
    return rule


@router.get("/rules", response_model=list[AlertRuleOut])
def list_alert_rules(
    ticker: str | None = None,
    active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
) -> list[AlertRule]:
    statement = select(AlertRule)
    if ticker:
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        statement = statement.where(AlertRule.company_id == company.id)
    if active is not None:
        statement = statement.where(AlertRule.active.is_(active))
    return list(
        # id como desempate: con created_at repetido (reglas creadas en lote) LIMIT/OFFSET
        # sin orden total repetia o saltaba reglas entre paginas en Postgres.
        db.scalars(
            statement.order_by(desc(AlertRule.created_at), desc(AlertRule.id)).limit(limit).offset(offset)
        ).all()
    )


@router.get("/telegram-status", response_model=AlertsTelegramStatusOut)
def telegram_status() -> dict:
    """Presencia de la configuracion Telegram para la guia de /alerts.

    Solo presencia de config y el nombre publico del bot: ningun secreto
    (token, chat_id, URL) sale por la API.
    """
    settings = get_settings()
    enabled = bool(settings.telegram_enabled)
    has_token = bool(settings.telegram_bot_token)
    has_chat = bool(settings.telegram_chat_id)
    return {
        "enabled": enabled,
        "has_bot_token": has_token,
        "has_chat_id": has_chat,
        "configured": enabled and has_token and has_chat,
        "bot_username": settings.telegram_bot_username or None,
    }


@router.post("/rules/evaluate")
def evaluate_alert_rules(db: Session = Depends(get_db)) -> dict:
    results = AlertRuleService().evaluate_all(db)
    return {"status": "ok", "evaluated": len(results), "results": results}


@router.delete("/rules/{rule_id}", response_model=AlertRuleOut)
def deactivate_alert_rule(
    rule_id: int, db: Session = Depends(get_db)
) -> AlertRule:
    rule = db.get(AlertRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    rule.active = False
    db.commit()
    db.refresh(rule)
    return rule


@router.patch("/rules/{rule_id}", response_model=AlertRuleOut)
def update_alert_rule(
    rule_id: int, payload: AlertRuleUpdate, db: Session = Depends(get_db)
) -> AlertRule:
    """Edita una regla del propio usuario (y solo esa).

    ``db.get`` aplica el filtro de tenant de la sesion: una regla de otra
    cuenta es 404 en la carga, antes de tocar nada. El cuerpo no admite
    ``tenant_id`` ni ``company_id``; la compania solo cambia por ``ticker``
    resuelto con ``resolve_company``. La validacion de tipo/operador/umbral es
    la misma del alta (``_validate_alert_threshold``) y el guardado reutiliza
    ``AlertRuleService.update``.
    """
    rule = db.get(AlertRule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Alert rule not found")
    company = db.get(Company, rule.company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")
    if payload.ticker is not None:
        company = resolve_company(db, payload.ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        if _is_unverified_stub(company):
            raise ui_error(422, "symbol_not_recognized", ticker=company.ticker)

    provided = payload.model_fields_set
    condition = rule.condition if isinstance(rule.condition, dict) else {}
    rule_type = payload.alert_type or rule.rule_type
    # Silenciar o desactivar una regla compuesta sigue permitido con el
    # flag apagado; lo que exige flag es crearla o cambiar su condición.
    if payload.alert_type in _COMPOUND_ALERT_TYPES or payload.spec is not None:
        _require_compound_alerts_enabled(rule_type)
    operator = payload.operator if payload.operator is not None else str(condition.get("operator") or "==")
    value = payload.value if "value" in provided and payload.value is not None else condition.get("value")
    if value is None and rule_type in _COMPOUND_ALERT_TYPES:
        value = 1
    if value is None:
        raise HTTPException(status_code=422, detail="El umbral de la alerta es obligatorio")
    # Sin spec nueva, una regla compuesta conserva la suya; cambiar de tipo
    # a compuesta sin spec lo rechaza el servicio con su motivo.
    spec = payload.spec
    if spec is None and rule_type in _COMPOUND_ALERT_TYPES and rule.rule_type == rule_type:
        spec = condition.get("spec")

    try:
        _validate_alert_threshold(rule_type, operator, value)
        if "snoozed_until" in provided:
            # El silencio vive en metadata (la columna no existe y el JSON ya
            # sale en AlertRuleOut): sin migracion y sin otro estado paralelo.
            metadata = dict(rule.metadata_ or {})
            if payload.snoozed_until is None:
                metadata.pop("snoozed_until", None)
            else:
                until = (
                    payload.snoozed_until
                    if payload.snoozed_until.tzinfo is not None
                    else payload.snoozed_until.replace(tzinfo=UTC)
                )
                if until <= datetime.now(UTC):
                    raise ValueError("La fecha de silencio debe estar en el futuro")
                metadata["snoozed_until"] = until.isoformat()
            rule.metadata_ = metadata
        return AlertRuleService().update(
            db,
            rule,
            company=company,
            rule_type=rule_type,
            operator=operator,
            value=value,
            channels=list(
                payload.channels if payload.channels is not None else (rule.channels or ["in_app"])
            ),
            active=payload.active if payload.active is not None else rule.active,
            spec=spec,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError as exc:
        # UNIQUE (tenant, compania, nombre): editar el umbral hasta igualar
        # otra regla del mismo valor no puede acabar en un 500.
        db.rollback()
        raise ui_error(409, "alert_rule_duplicate") from exc


def _snooze_expired(snoozed_until: datetime | None, now: datetime) -> bool:
    """¿Caducó el snooze?

    `snoozed_until` llega del cliente como `datetime` (Pydantic no le impone
    zona) y la base lo devuelve naive: SQLite no guarda el offset, asi que al
    releerlo se pierde el tz y `naive <= aware` lanza
    `TypeError: can't compare offset-naive and offset-aware datetimes`. Se
    normaliza a UTC asumiendo que un valor naive ya esta en UTC, que es como se
    escribe en el resto de la app.
    """
    if snoozed_until is None:
        return False
    value = (
        snoozed_until
        if snoozed_until.tzinfo is not None
        else snoozed_until.replace(tzinfo=UTC)
    )
    return value <= now


def _safe_http_url(value: object) -> str | None:
    """Solo una URL absoluta http/https con host puede salir como enlace: el
    valor acaba en el href de un <a target="_blank"> y NewsEvent.url acepta
    cualquier string, asi que javascript:/data:/relativas se descartan (None)
    en la frontera de salida en lugar de llegar al cliente."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlparse(value.strip())
        hostname = parsed.hostname
    except ValueError:
        # URL malformada («https://[broken/path»): una alerta asi no puede
        # tumbar el GET /api/alerts entero con un 500. El acceso a
        # .hostname tambien puede lanzar ValueError (corchetes IPv6 rotos).
        return None
    if parsed.scheme in ("http", "https") and hostname:
        return value.strip()
    return None



def _parse_alert_date(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def _triage_row(alert, company, event):
    """Evidencia de una alerta para el triaje (ver services/alert_triage)."""
    from app.services.alert_triage import TriageRow

    metadata = alert.metadata_ or {}
    observation = metadata.get("observation") if isinstance(metadata.get("observation"), dict) else {}
    nested = {}
    for key in ("dca", "valuation"):
        if isinstance(metadata.get(key), dict):
            nested = metadata[key]
            break
    sources = nested.get("sources") if isinstance(nested.get("sources"), list) else []
    observation_source = (
        observation.get("source") or nested.get("price_source")
        or (sources[0] if sources else None)
    )
    observation_date = _parse_alert_date(
        observation.get("date") or observation.get("as_of")
        or nested.get("signal_date") or nested.get("as_of")
    )
    event_metadata = (event.metadata_ or {}) if event else {}
    headline = metadata.get("event_headline") or metadata.get("headline")
    if not (isinstance(headline, str) and headline.strip()) and event:
        headline = event.title
    return TriageRow(
        id=alert.id,
        severity=alert.severity or "info",
        status=alert.status or "open",
        alert_type=alert.alert_type or "",
        title=alert.title or "",
        company_id=alert.company_id,
        ticker=company.ticker if company else None,
        headline=headline if isinstance(headline, str) else None,
        source_url=_safe_http_url(metadata.get("source_url"))
        or (_safe_http_url(event.url) if event else None),
        source_name=metadata.get("source") or (event.source if event else None),
        event_date=event.date if event and event_metadata.get("date_source") in ("source", "gdelt_first_seen") else None,
        triggered_at=alert.last_triggered_at,
        created_at=alert.created_at,
        snoozed_until=alert.snoozed_until,
        user_rule=metadata.get("alert_rule_id") is not None,
        observation_source=str(observation_source) if observation_source else None,
        observation_date=observation_date,
        news_event_id=metadata.get("news_event_id") if isinstance(metadata.get("news_event_id"), int) else None,
    )


def _triaged(db, alerts, now):
    """Representantes triados de `alerts` (dedup + severidad efectiva).

    Las alertas de noticia ajena/clickbait se excluyen ANTES de contar o
    paginar, con el mismo gate de relevancia del feed de noticias: el
    badge y la lista ven el mismo universo.
    """
    from app.services.alert_triage import triage

    company_ids = {a.company_id for a in alerts if a.company_id is not None}
    companies = {
        c.id: c
        for c in db.scalars(select(Company).where(Company.id.in_(company_ids)))
    } if company_ids else {}
    news_ids = {
        (a.metadata_ or {}).get("news_event_id") for a in alerts
        if (a.metadata_ or {}).get("news_event_id")
    }
    events = {
        e.id: e for e in db.scalars(select(NewsEvent).where(NewsEvent.id.in_(news_ids)))
    } if news_ids else {}
    rows = []
    by_id = {}
    for alert in alerts:
        company = companies.get(alert.company_id)
        event = events.get((alert.metadata_ or {}).get("news_event_id"))
        if event and company and alert.alert_type in (
            "tracked_news", "news_material_update", "news", "news_alert",
        ):
            from app.api.routes.news import _is_off_topic

            if _is_off_topic(event, company):
                continue
        rows.append(_triage_row(alert, company, event))
        by_id[alert.id] = alert
    return triage(rows, now), by_id, companies, events


# Estados que escribe ReviewAlertService (y el «open» de alta). Un filtro con
# otro valor no puede casar nunca: antes devolvía 200 [] y un error de tecleo
# parecía «no hay alertas».
_ALERT_STATUSES = frozenset({"open", "acknowledged", "snoozed", "resolved"})


@router.get("/open-count", response_model=OpenAlertsCountOut)
def open_alerts_count(db: Session = Depends(get_db)) -> OpenAlertsCountOut:
    """Conteo de la campana: abiertas TRIADAS por severidad efectiva.

    Mismo universo y misma proyección que el listado (sin tipos
    operativos ni audiencia internal_ops; snooze caducado cuenta como
    abierta): duplicados plegados, «critical» solo accionable con
    titular/fuente/fecha y máximo una por empresa. Antes contaba la
    severidad cruda guardada: 4.953 abiertas y 491 críticas sin titular
    verificable (auditoría 2026-12-14), un badge increíble que además
    no cuadraba con la lista. El escaneo lee solo las columnas del
    triaje; shortcut: si las abiertas crecen a decenas de miles, mover
    la proyección a SQL o cachear el conteo por tenant.
    """
    now = datetime.now(UTC)
    alerts = list(db.scalars(
        select(ResearchAlert).where(
            ResearchAlert.alert_type.notin_(INTERNAL_ALERT_TYPES),
            or_(
                ResearchAlert.metadata_["audience"].as_string().is_(None),
                ResearchAlert.metadata_["audience"].as_string() != "internal_ops",
            ),
            or_(
                ResearchAlert.status == "open",
                (ResearchAlert.status == "snoozed")
                & (ResearchAlert.snoozed_until.is_not(None))
                & (ResearchAlert.snoozed_until <= now),
            ),
        ).limit(20000)
    ).all())
    representatives, _by_id, _companies, _events = _triaged(db, alerts, now)
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0, "info": 0}
    for row in representatives:
        counts[row.effective_severity] += 1
    return OpenAlertsCountOut(open=len(representatives), **counts)


@router.get("", response_model=list[ResearchAlertOut])
def list_alerts(
    ticker: str | None = None,
    status: str | None = None,
    include_snoozed: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[ResearchAlertOut]:
    # Diagnostico (ALERTS_TIMING=1): desglose por tramos. Perfil local
    # 2026-10-31 con volumen de prod (100 alertas): handler ~17,6 ms sin
    # tramo dominante; prod p50 263 ms. Coste con flag apagado: 7
    # time.monotonic() (~1 us). Los marcos no cambian ninguna consulta.
    # El join de compania del 31-oct se revirtio el mismo dia: el A/B del
    # piloto lo midio peor (~4-10 %). companies_ms vuelve a ser una consulta.
    _t0 = time.monotonic()
    now = datetime.now(UTC)
    # Product feed is not an operations console. Filter BEFORE limit so an
    # operational alert cannot consume a user-visible slot. Keep stored rows.
    # Legacy TypeSafe incidents predate the explicit audience marker.
    # La compañía va en una consulta IN aparte, NO en el join del listado:
    # el A/B del 31-oct sobre restore PG midio el outerjoin 1:1 como
    # regresion (p50 25,4 -> 27,9/26,3 ms, ~4-10 % peor) y la consulta IN
    # separada como la forma rapida. Solo lo que mide mejor se queda.
    statement = select(ResearchAlert).where(
        ResearchAlert.alert_type.notin_(INTERNAL_ALERT_TYPES),
        or_(
            ResearchAlert.metadata_["audience"].as_string().is_(None),
            ResearchAlert.metadata_["audience"].as_string() != "internal_ops",
        ),
    )
    if ticker:
        # F313: mismo criterio de identidad que /api/alerts/rules (que sí
        # usa resolve_company): el alias europeo SAN.MC resuelve SAN; el
        # match literal devolvía 404 para la misma entidad.
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        statement = statement.where(ResearchAlert.company_id == company.id)
    if status:
        if status not in _ALERT_STATUSES:
            raise HTTPException(status_code=422, detail="Invalid alert status")
        statement = statement.where(ResearchAlert.status == status)
    elif not include_snoozed:
        # Solo REAPARECEN las alertas cuyo snooze ya caduco: un snooze sin
        # fecha es indefinido (silenciar = ocultar) y uno con fecha futura
        # sigue activo; ambos quedan fuera salvo include_snoozed=True.
        # (`snoozed_until <= now` con NULL evalua a NULL -> excluida, que es
        # exactamente la semantica de snooze indefinido.)
        statement = statement.where(
            or_(
                ResearchAlert.status != "snoozed",
                ResearchAlert.snoozed_until <= now,
            )
        )
    # Priorizacion (749 alertas, navegador 2026-12-12): con limite 100 y
    # orden solo por recencia, una critica abierta de ayer quedaba fuera
    # tras 100 avisos menores de hoy. Primero lo accionable (abierta >
    # reconocida > snoozed > resuelta), luego severidad, luego el ultimo
    # disparo real. Filas antiguas sin last_triggered_at caen a created_at.
    # Accionables (abierta o reconocida) primero y, entre ellas, manda la
    # severidad: una alta reconocida no queda tras una baja abierta solo
    # por el estado. Silenciadas y resueltas, al final.
    status_rank = case(
        (ResearchAlert.status.in_(("open", "acknowledged")), 0),
        (ResearchAlert.status == "snoozed", 1),
        else_=2,
    )
    severity_rank = case(
        (ResearchAlert.severity == "critical", 0),
        (ResearchAlert.severity == "high", 1),
        (ResearchAlert.severity == "medium", 2),
        (ResearchAlert.severity == "low", 3),
        else_=4,
    )
    # Triaje antes de paginar (auditoría 2026-12-14): se escanea un
    # margen amplio, se pliegan duplicados del mismo hecho, se recalcula
    # la severidad efectiva (crítica solo accionable con evidencia) y
    # recién entonces se corta a `limit`. Con el corte en SQL, 100
    # copias/ruido ocupaban la página y el badge contaba otra cosa.
    scan_limit = min(2000, max(limit * 20, 200))
    scanned = list(
        db.scalars(
            statement.order_by(
                status_rank,
                severity_rank,
                desc(func.coalesce(ResearchAlert.last_triggered_at, ResearchAlert.created_at)),
                desc(ResearchAlert.id),
            ).limit(scan_limit)
        ).all()
    )
    representatives, _by_id, companies, news_events = _triaged(db, scanned, now)
    _sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    representatives.sort(key=lambda row: (
        0 if row.status in ("open", "acknowledged") else 1 if row.status == "snoozed" else 2,
        _sev_rank[row.effective_severity],
    ))
    # Máximo creíble visible: sin filtro por empresa, una sola empresa no
    # copa la página (3 por empresa en primera pasada; si sobran huecos
    # se rellena con el resto en su orden de triaje).
    selected_rows = []
    if ticker:
        selected_rows = representatives[:limit]
    else:
        per_company: dict[object, int] = {}
        deferred = []
        for row in representatives:
            company_key = row.company_id if row.company_id is not None else row.alert_type
            if per_company.get(company_key, 0) >= 3:
                deferred.append(row)
                continue
            per_company[company_key] = per_company.get(company_key, 0) + 1
            selected_rows.append(row)
            if len(selected_rows) >= limit:
                break
        if len(selected_rows) < limit:
            selected_rows.extend(deferred[: limit - len(selected_rows)])
    triage_by_id = {row.id: row for row in selected_rows}
    alerts = [_by_id[row.id] for row in selected_rows]
    # Un GET no escribe. Antes el handler reabria las alertas cuyo snooze habia
    # caducado y hacia commit, lo que hacia la operacion no idempotente (dos
    # GET seguidos no dan el mismo resultado), rompia cualquier cache HTTP de la
    # ruta, y podia devolver 500 en un camino de lectura. Aqui solo se refleja
    # el estado derivado en la respuesta, sin tocar la fila: la fila queda
    # 'snoozed' en base y cada respuesta deriva a 'open' sin escritura.
    # El estado derivado se refleja en DTOs, NUNCA en las entidades ORM:
    # mutarlas dejaba la sesion sucia y cualquier commit posterior del mismo
    # request podia flushear una escritura desde un GET.
    _t1 = time.monotonic()
    # companies/news_events ya vienen del triaje (una consulta IN por
    # conjunto, no por fila). F172: la URL de la fuente viene de
    # metadata.source_url o del NewsEvent enlazado; sin URL no se inventa.
    _t2 = time.monotonic()
    # Older insider alerts retain a transaction fingerprint even when the
    # issuer has no Company row. Read identity from that exact source row,
    # never from the alert title, and keep the tenant in the lookup key.
    _t3 = time.monotonic()
    fingerprints = {
        alert.metadata_.get("tx_fingerprint")
        for alert in alerts
        if alert.alert_type.startswith("insider_") and alert.metadata_
        and isinstance(alert.metadata_.get("tx_fingerprint"), str)
    }
    insider_issuers = {}
    if fingerprints:
        rows = db.execute(
            select(InsiderTransaction, InsiderFiling)
            .join(InsiderFiling, InsiderFiling.id == InsiderTransaction.filing_id)
            .where(InsiderTransaction.fingerprint.in_(fingerprints))
        ).all()
        insider_issuers = {
            (tx.tenant_id, tx.fingerprint): (tx.issuer_ticker, filing.issuer_name)
            for tx, filing in rows
            if tx.tenant_id == filing.tenant_id
        }
    _t4 = time.monotonic()
    # Delivery rows are authoritative; metadata is only a legacy mirror and
    # may be absent (in-app creators) or stale (retries/backfill).
    delivery_rows = db.scalars(select(AlertDelivery).where(
        AlertDelivery.alert_id.in_([alert.id for alert in alerts]),
    )).all() if alerts else []
    deliveries = {}
    for row in delivery_rows:
        deliveries.setdefault((row.tenant_id, row.alert_id), {})[row.channel] = {
            "status": row.status,
            "attempted_at": row.updated_at.isoformat() if row.updated_at else None,
            "error": row.last_error,
        }
    _t5 = time.monotonic()
    result: list[ResearchAlertOut] = []
    for alert in alerts:
        out = ResearchAlertOut.model_validate(alert)
        company = companies.get(alert.company_id)
        out.ticker = company.ticker if company else None
        out.company_name = company.name if company else None
        metadata = alert.metadata_ or {}
        actual = deliveries.get((alert.tenant_id, alert.id), {})
        merged_deliveries = {**(metadata.get("deliveries") or {}), **actual}
        triage_row = triage_by_id.get(alert.id)
        out.metadata = {**metadata, "deliveries": merged_deliveries}
        if triage_row is not None:
            # Severidad efectiva del triaje; la guardada queda declarada
            # cuando difiere, y grouped_count dice cuántas copias del
            # mismo hecho se plegaron en este representante.
            out.severity = triage_row.effective_severity
            if triage_row.grouped_count:
                out.metadata["grouped_count"] = triage_row.grouped_count
            if alert.severity != triage_row.effective_severity:
                out.metadata["severity_original"] = alert.severity
        channels = list(dict.fromkeys(
            [c for c in (alert.channels or []) if isinstance(c, str) and c]
            + [c for c in merged_deliveries if isinstance(c, str) and c]
        ))
        out.channels = channels or ["in_app"]
        if company is None and alert.alert_type.startswith("insider_"):
            fingerprint = metadata.get("tx_fingerprint")
            issuer = (
                insider_issuers.get((alert.tenant_id, fingerprint))
                if isinstance(fingerprint, str) else None
            )
            if issuer is not None:
                out.ticker, out.company_name = issuer
            elif isinstance(metadata.get("issuer_ticker"), str):
                out.ticker = metadata["issuer_ticker"].strip() or None
        event = news_events.get(metadata.get("news_event_id"))
        out.source_url = _safe_http_url(metadata.get("source_url")) or (
            _safe_http_url(event.url) if event else None
        )
        # news_alert es el mismo hecho de noticia con otro productor:
        # excluirlo dejaba críticas de Inicio sin titular aunque el
        # evento enlazado lo traía (auditoría 2026-12-14).
        if alert.alert_type in ("tracked_news", "news_material_update", "news", "news_alert"):
            meta_headline = metadata.get("event_headline") or metadata.get("headline")
            title = ((event.title if event else "") or "").strip()
            if not title and isinstance(meta_headline, str):
                title = meta_headline.strip()
            out.event_headline = title or None
        if event and alert.alert_type in ("tracked_news", "news_material_update", "news", "news_alert"):
            event_metadata = event.metadata_ or {}
            source_headline = event_metadata.get("source_headline")
            source_url = _safe_http_url(event.url)
            if (event_metadata.get("public") is True
                    and event_metadata.get("headline_from_source") is not False and source_url
                    and source_url == out.source_url
                    and isinstance(source_headline, str) and source_headline.strip()):
                out.public_source_headline = source_headline.strip()
        if event:
            # Document type only from a specific form token in the source
            # headline, never from an arbitrary model summary or SEC domain.
            headline = (event.metadata_ or {}).get("source_headline")
            if isinstance(headline, str):
                match = re.search(r"\b(10-K|10-Q|8-K|20-F|6-K)\b", headline, re.IGNORECASE)
                out.event_form = match.group(1).upper() if match else None
            source = (event.metadata_ or {}).get("date_source")
            if source in ("source", "gdelt_first_seen"):
                out.event_date = event.date
                out.event_date_source = source
        # Fuente declarada (nombre, no solo dominio): la del evento
        # enlazado o la que el productor dejó en metadata. Sin ninguna
        # no se inventa; la UI cae al dominio de source_url o lo dice.
        declared_source = (event.source if event else None) or metadata.get("source")
        if isinstance(declared_source, str) and declared_source.strip():
            out.metadata["source_name"] = declared_source.strip()[:80]
        if alert.status == "snoozed" and _snooze_expired(alert.snoozed_until, now):
            out.status = "open"
            out.snoozed_until = None
        result.append(out)
    if os.environ.get("ALERTS_TIMING") == "1":
        _t6 = time.monotonic()
        logger.info(
            "alerts_timing query_ms=%.1f companies_ms=%.1f news_ms=%.1f "
            "insider_ms=%.1f deliveries_ms=%.1f dto_ms=%.1f total_ms=%.1f "
            "alerts=%d companies=%d news=%d deliveries=%d",
            (_t1 - _t0) * 1000, (_t2 - _t1) * 1000, (_t3 - _t2) * 1000,
            (_t4 - _t3) * 1000, (_t5 - _t4) * 1000, (_t6 - _t5) * 1000,
            (_t6 - _t0) * 1000,
            len(alerts), len(companies), len(news_events), len(delivery_rows),
        )
    return result


@router.get("/{alert_id}/analysis", response_model=AlertAnalysisReadOut,
                    response_model_exclude_unset=True)
def get_alert_analysis(alert_id: int, db: Session = Depends(get_db)) -> dict:
    from app.services.alert_analysis_service import read_analysis

    try:
        return read_analysis(db, alert_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{alert_id}/action", response_model=ResearchAlertOut)
def action_alert(
    alert_id: int,
    payload: ResearchAlertAction,
    db: Session = Depends(get_db),
) -> ResearchAlert:
    alert = db.get(ResearchAlert, alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    try:
        ReviewAlertService().transition_alert(
            alert,
            action=payload.action,
            actor=payload.actor,
            snoozed_until=payload.snoozed_until,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    db.refresh(alert)
    return alert


@router.post("/{alert_id}/dispatch")
def dispatch_alert(
    alert_id: int, db: Session = Depends(get_db)
) -> dict:
    alert = db.get(ResearchAlert, alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {
        "alert_id": alert.id,
        "deliveries": NotificationService().dispatch(db, alert),
    }


@router.patch("/{alert_id}/channels", response_model=ResearchAlertOut)
def update_alert_channels(
    alert_id: int,
    payload: ResearchAlertChannels,
    db: Session = Depends(get_db),
) -> ResearchAlert:
    alert = db.get(ResearchAlert, alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.channels = list(dict.fromkeys(payload.channels))
    db.commit()
    db.refresh(alert)
    return alert


OutboundEventType = Literal[
    "thesis_broken",
    "new_filing",
    "insiders",
    "shorts_rising",
    "daily_digest",
    "dca_levels",
    "valuation_levels",
    "macro_event",
    "earnings",
    "price_alert",
    "screen_new_matches",
]


class TelegramSubscriptionIn(BaseModel):
    enabled: bool = False
    chat_id: str = Field(pattern=r"^[1-9][0-9]{0,19}$", description="Chat privado previamente vinculado mediante prueba del bot y confirmación del propietario")


class TelegramSubscriptionOut(BaseModel):
    event_type: OutboundEventType
    enabled: bool
    chat_id: str | None = None


@router.get("/telegram-subscriptions", response_model=list[TelegramSubscriptionOut])
def list_telegram_subscriptions(db: Session = Depends(get_db)) -> list[dict]:
    from app.models import AlertSubscription
    from app.models.entities import TelegramChatBinding
    from app.services.outbound_alerts import EVENT_TYPES

    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        raise ui_error(401, "verified_identity_required")
    rows = {row.event_type: row for row in db.scalars(select(AlertSubscription).where(
        AlertSubscription.user_id == user,
        AlertSubscription.tenant_id == tenant,
    ))}
    binding = db.scalar(select(TelegramChatBinding).where(
        TelegramChatBinding.tenant_id == tenant,
        TelegramChatBinding.user_id == user,
    ))
    bound_chat_id = binding.chat_id if binding is not None else None
    return [{"event_type": kind, "enabled": rows[kind].enabled if kind in rows else False,
             "chat_id": bound_chat_id or (rows[kind].chat_id if kind in rows else None)} for kind in EVENT_TYPES]


@router.put("/telegram-subscriptions/{event_type}", response_model=TelegramSubscriptionOut)
def set_telegram_subscription(
    event_type: OutboundEventType,
    payload: TelegramSubscriptionIn,
    db: Session = Depends(get_db),
) -> dict:
    from app.models import AlertSubscription

    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        raise ui_error(401, "verified_identity_required")
    from app.services.telegram_link import binding_for

    if payload.enabled and not binding_for(db, tenant, user, payload.chat_id):
        raise ui_error(403, "chat_link_required")
    row = db.scalar(select(AlertSubscription).where(
        AlertSubscription.tenant_id == tenant, AlertSubscription.event_type == event_type,
    ))
    if row and row.user_id != user:
        raise ui_error(403, "subscription_owner_only")
    now = datetime.now(UTC)
    if row is None:
        row = AlertSubscription(tenant_id=tenant, user_id=user, event_type=event_type,
                                chat_id=payload.chat_id, enabled=payload.enabled, enabled_at=now)
        db.add(row)
    else:
        if payload.enabled and (not row.enabled or row.chat_id != payload.chat_id):
            row.enabled_at = now
        row.enabled, row.chat_id = payload.enabled, payload.chat_id
    db.commit()
    return {"event_type": event_type, "enabled": row.enabled, "chat_id": row.chat_id}


# --- Correo por usuario -----------------------------------------------------

EmailEventType = OutboundEventType


class EmailPreferenceIn(BaseModel):
    enabled: bool = False


class EmailPreferenceOut(BaseModel):
    event_type: OutboundEventType
    enabled: bool


class EmailStatusOut(BaseModel):
    # Direccion propia firmada por la sesion (None si el frontend aun no la
    # envio), SMTP listo para enviar y opt-in por tipo.
    email: str | None = None
    smtp: bool = False
    preferences: list[EmailPreferenceOut]


@router.get("/email-preferences", response_model=EmailStatusOut)
def list_email_preferences(db: Session = Depends(get_db)) -> dict:
    from app.models import EmailPreference
    from app.services import email_alerts
    from app.services.email_delivery import smtp_host_configured
    from app.services.outbound_alerts import EVENT_TYPES

    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        raise ui_error(401, "verified_identity_required")
    rows = {row.event_type: row for row in db.scalars(select(EmailPreference).where(
        EmailPreference.tenant_id == tenant,
        EmailPreference.user_id == user,
    ))}
    binding = email_alerts.binding_for(db, tenant, user)
    return {
        "email": binding.address if binding else None,
        "smtp": smtp_host_configured(get_settings()),
        "preferences": [
            {"event_type": kind, "enabled": rows[kind].enabled if kind in rows else False}
            for kind in EVENT_TYPES
        ],
    }


@router.put("/email-preferences/{event_type}", response_model=EmailPreferenceOut)
def set_email_preference(
    event_type: EmailEventType,
    payload: EmailPreferenceIn,
    db: Session = Depends(get_db),
) -> dict:
    from app.models import EmailPreference
    from app.services import email_alerts

    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        raise ui_error(401, "verified_identity_required")
    if payload.enabled and email_alerts.binding_for(db, tenant, user) is None:
        # Sin direccion firmada por la sesion no hay destino propio: activar
        # el opt-in no debe caer en la lista global de otra cuenta.
        raise ui_error(403, "email_binding_required")
    row = db.scalar(select(EmailPreference).where(
        EmailPreference.tenant_id == tenant,
        EmailPreference.user_id == user,
        EmailPreference.event_type == event_type,
    ))
    now = datetime.now(UTC)
    if row is None:
        row = EmailPreference(tenant_id=tenant, user_id=user, event_type=event_type,
                              enabled=payload.enabled, enabled_at=now)
        db.add(row)
    else:
        # enabled_at solo se mueve al (re)activar: las alertas anteriores al
        # alta nunca salen por correo.
        if payload.enabled and not row.enabled:
            row.enabled_at = now
        row.enabled = payload.enabled
    db.commit()
    return {"event_type": event_type, "enabled": row.enabled}


# --- Web Push (PWA) -------------------------------------------------------

PushEventType = OutboundEventType


class PushConfigOut(BaseModel):
    enabled: bool
    public_key: str | None = None


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200, pattern=r"^[A-Za-z0-9_\-=]+$")
    auth: str = Field(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9_\-=]+$")


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)
    keys: PushKeys
    user_agent: str | None = Field(default=None, max_length=200)


class PushEndpointIn(BaseModel):
    endpoint: str = Field(min_length=20, max_length=1000)


class PushPreferenceIn(BaseModel):
    enabled: bool = False


class PushPreferenceOut(BaseModel):
    event_type: PushEventType
    enabled: bool


class PushStatusOut(BaseModel):
    enabled: bool
    public_key: str | None = None
    devices: int
    preferences: list[PushPreferenceOut]
    # Hashes (nunca el endpoint en crudo) para que el cliente sepa si ESTE
    # navegador sigue registrado: con solo el conteo, un navegador olvidado
    # con otro dispositivo vivo no se autocuraba.
    endpoint_hashes: list[str] = []


def _push_identity(db: Session) -> tuple[int, str]:
    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        raise ui_error(401, "verified_identity_required")
    return tenant, user


@router.get("/push/config", response_model=PushConfigOut)
def push_config() -> dict:
    from app.services.web_push import is_configured

    settings = get_settings()
    ready = is_configured(settings)
    return {"enabled": ready, "public_key": settings.vapid_public_key if ready else None}


@router.get("/push/status", response_model=PushStatusOut)
def push_status(db: Session = Depends(get_db)) -> dict:
    from app.models import PushPreference
    from app.services.outbound_alerts import EVENT_TYPES
    from app.services.web_push import devices_for, is_configured

    tenant, user = _push_identity(db)
    settings = get_settings()
    ready = is_configured(settings)
    rows = {row.event_type: row.enabled for row in db.scalars(select(PushPreference).where(
        PushPreference.tenant_id == tenant, PushPreference.user_id == user))}
    devices = devices_for(db, tenant, user)
    return {"enabled": ready, "public_key": settings.vapid_public_key if ready else None,
            "devices": len(devices), "endpoint_hashes": [row.endpoint_hash for row in devices],
            "preferences": [{"event_type": kind, "enabled": rows.get(kind, False)} for kind in EVENT_TYPES]}


@router.post("/push/subscriptions", status_code=201)
def register_push_device(payload: PushSubscriptionIn, db: Session = Depends(get_db)) -> dict:
    from app.models import PushSubscription
    from app.services.web_push import endpoint_hash, endpoint_is_allowed, is_configured

    tenant, user = _push_identity(db)
    if not is_configured(get_settings()):
        raise ui_error(409, "push_not_configured")
    if not endpoint_is_allowed(payload.endpoint):
        raise ui_error(422, "push_endpoint_unsupported")
    digest = endpoint_hash(payload.endpoint)
    row = db.scalar(select(PushSubscription).where(
        PushSubscription.tenant_id == tenant, PushSubscription.endpoint_hash == digest))
    if row is not None and row.user_id != user:
        raise ui_error(403, "device_belongs_to_other")
    if row is None:
        db.add(PushSubscription(tenant_id=tenant, user_id=user, endpoint=payload.endpoint,
                                endpoint_hash=digest, p256dh=payload.keys.p256dh,
                                auth_secret=payload.keys.auth, user_agent=payload.user_agent))
    else:
        row.p256dh, row.auth_secret, row.user_agent = payload.keys.p256dh, payload.keys.auth, payload.user_agent
    db.commit()
    return {"registered": True}


@router.post("/push/subscriptions/remove")
def remove_push_device(payload: PushEndpointIn, db: Session = Depends(get_db)) -> dict:
    from app.models import PushSubscription
    from app.services.web_push import endpoint_hash

    tenant, user = _push_identity(db)
    row = db.scalar(select(PushSubscription).where(
        PushSubscription.tenant_id == tenant, PushSubscription.user_id == user,
        PushSubscription.endpoint_hash == endpoint_hash(payload.endpoint)))
    if row is not None:
        db.delete(row)
        db.commit()
    return {"removed": row is not None}


class DeliveryTestIn(BaseModel):
    channel: Literal["telegram", "email", "push"]


class DeliveryTestOut(BaseModel):
    channel: str
    status: str
    error: str | None = None
    retry_after_seconds: int | None = None


@router.post("/delivery-test", response_model=DeliveryTestOut)
def delivery_test(payload: DeliveryTestIn, db: Session = Depends(get_db)) -> dict:
    """Prueba de entrega al destino propio verificado, 1/hora y canal.

    Acredita que el canal llega sin crear alertas ni tocar el outbox; el
    mensaje va rotulado como prueba. Sin destino/configuracion no envia
    nada y no consume el enfriamiento.
    """
    from app.services.delivery_test import send_delivery_test

    tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
    if not tenant or not user:
        raise ui_error(401, "verified_identity_required")
    return send_delivery_test(db, get_settings(), payload.channel)


@router.put("/push/preferences/{event_type}", response_model=PushPreferenceOut)
def set_push_preference(event_type: PushEventType, payload: PushPreferenceIn,
                        db: Session = Depends(get_db)) -> dict:
    from app.models import PushPreference
    from app.services.web_push import devices_for, is_configured

    tenant, user = _push_identity(db)
    if payload.enabled:
        if not is_configured(get_settings()):
            raise ui_error(409, "push_not_configured")
        if not devices_for(db, tenant, user):
            raise ui_error(403, "enable_notifications_first")
    row = db.scalar(select(PushPreference).where(
        PushPreference.tenant_id == tenant, PushPreference.user_id == user,
        PushPreference.event_type == event_type))
    now = datetime.now(UTC)
    if row is None:
        row = PushPreference(tenant_id=tenant, user_id=user, event_type=event_type,
                             enabled=payload.enabled, enabled_at=now)
        db.add(row)
    else:
        if payload.enabled and not row.enabled:
            row.enabled_at = now
        row.enabled = payload.enabled
    db.commit()
    return {"event_type": event_type, "enabled": row.enabled}


class SessionBriefingPreferenceIn(BaseModel):
    enabled: bool = False


class SessionBriefingPreferenceOut(BaseModel):
    available: bool
    enabled: bool


@router.get("/session-briefings", response_model=SessionBriefingPreferenceOut)
def get_session_briefing_preference(db: Session = Depends(get_db)) -> dict[str, bool]:
    """Interruptor de briefings de sesión. Con el flag apagado, available es false."""
    from app.services.session_briefings import preference_state

    return preference_state(db)


@router.put("/session-briefings", response_model=SessionBriefingPreferenceOut)
def put_session_briefing_preference(
    payload: SessionBriefingPreferenceIn,
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Guarda el opt-in. Con SESSION_BRIEFINGS_ENABLED apagado no escribe nada."""
    from app.services.session_briefings import set_preference

    try:
        return set_preference(db, payload.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Tenant context required") from exc
