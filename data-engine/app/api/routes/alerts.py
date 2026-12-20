import json
import logging
import os
import re
import threading
import time
from dataclasses import replace as _replace_row
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import case, desc, func, or_, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, _rollback_quietly, get_db
from app.core.tenancy import tenant_filters
from app.core.ui_errors import ui_error
from app.models import AlertDelivery, AlertRule, Company, NewsEvent, Position, ResearchAlert
from app.models.entities import InsiderFiling, InsiderTransaction, ThesisWatchEvent, ThesisWatchItem
from app.schemas import (
    AlertAnalysisReadOut,
    AlertRuleOut,
    AlertsTelegramStatusOut,
    OpenAlertsCountOut,
    ResearchAlertAction,
    ResearchAlertChannels,
    ResearchAlertOut,
)
from app.services.alert_backlog import (
    ARCHIVE_MIN_AGE,
    ARCHIVE_STATUSES,
    backlog_summary,
    is_archive_candidate,
)
from app.services.alert_rule_service import AlertRuleService
from app.services.alert_triage import (
    CRITICAL_MAX_AGE,
    HIGH_MAX_AGE,
    LOW_MAX_AGE,
    OPPORTUNITY_PREFIXES,
    SEVERITIES,
    STALE_NOISE_MIN_AGE,
    STALE_NOISE_PREFIXES,
    TRIAGED_NEWS_TYPES,
    TriageRow,
    company_identity,
    dedup_keys,
    effective_severity,
    is_open,
    price_rule_event,
    triage,
)
from app.services.news_relevance import (
    is_generic_market_headline,
    is_promotional_noise,
    nonfinancial_noise_reason,
)

logger = logging.getLogger(__name__)
# Stock Uvicorn sends this hierarchy to stderr; it leaves root INFO disabled.
_projection_logger = logging.getLogger("uvicorn.error.gerarai.alerts")
from app.services.company_resolver import resolve_company
from app.services.notification_service import NotificationService
from app.services.review_alert_service import ReviewAlertService
from app.services.thesis_watch import watch_reading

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
    """Tras ALERTAS_COMBINADAS_ENABLED (encendido por defecto): apagado, 404."""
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
    #: Prioridad elegida en el formulario; viaja a la regla y de ahí a
    #: cada alerta disparada (bandeja y contadores leen esa severidad
    #: efectiva). Defecto «medium»: sin elección expresa no nace
    #: crítica/alta. Antes el campo no existía en la API y el servicio
    #: forzaba «medium» en silencio, también al recrear una regla.
    severity: Literal["critical", "high", "medium", "low"] = "medium"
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
    #: Nueva prioridad de la regla; ausente = conservar la guardada
    #: (silenciar o reactivar no la resetea).
    severity: Literal["critical", "high", "medium", "low"] | None = None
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
            severity=payload.severity,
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


class BulkSnoozeAutomaticIn(BaseModel):
    days: int = Field(default=30, ge=1, le=90)


def _rule_origin(rule: AlertRule) -> str:
    """Mismo criterio que lib/alerts/list-view: user / automática / sin origen."""
    source = (rule.metadata_ or {}).get("source")
    if isinstance(source, str) and source.strip():
        return "mine" if source.strip().lower() == "user" else "automatic"
    if rule.rule_type == "thesis_invalidation":
        return "automatic"
    return "unknown"


def _rule_snoozed_until(rule: AlertRule) -> datetime | None:
    raw = (rule.metadata_ or {}).get("snoozed_until")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


@router.post("/rules/bulk-snooze-automatic")
def bulk_snooze_automatic_rules(
    payload: BulkSnoozeAutomaticIn, db: Session = Depends(get_db)
) -> dict:
    """Pausa en bloque las reglas automáticas (738 de 741 en producción).

    Solo automáticas activas: las propias y las heredadas sin origen no
    se tocan. Es un silencio con fecha (no un borrado ni una
    desactivación): caduca solo y se puede deshacer en bloque con
    /rules/bulk-unsnooze-automatic, que solo retira silencios puestos
    por esta vía (marca ``bulk_snoozed_until``). Un silencio manual más
    largo que el del bloque se respeta y no se marca.
    """
    now = datetime.now(UTC)
    until = now + timedelta(days=payload.days)
    snoozed = already = skipped_mine = skipped_unknown = 0
    rules = db.scalars(select(AlertRule).where(AlertRule.active.is_(True))).all()
    for rule in rules:
        origin = _rule_origin(rule)
        if origin == "mine":
            skipped_mine += 1
            continue
        if origin == "unknown":
            skipped_unknown += 1
            continue
        existing = _rule_snoozed_until(rule)
        if existing is not None and existing > until:
            already += 1
            continue
        metadata = dict(rule.metadata_ or {})
        metadata["snoozed_until"] = until.isoformat()
        metadata["bulk_snoozed_until"] = until.isoformat()
        rule.metadata_ = metadata
        snoozed += 1
    db.commit()
    return {
        "snoozed": snoozed,
        "already_snoozed_longer": already,
        "skipped_mine": skipped_mine,
        "skipped_unknown_origin": skipped_unknown,
        "snoozed_until": until.isoformat(),
        "days": payload.days,
    }


@router.post("/rules/bulk-unsnooze-automatic")
def bulk_unsnooze_automatic_rules(db: Session = Depends(get_db)) -> dict:
    """Deshace la pausa en bloque sin tocar silencios manuales.

    Solo retira el silencio si sigue siendo exactamente el que puso el
    bloque; si el usuario lo alargó a mano, se respeta.
    """
    restored = kept_manual = 0
    rules = db.scalars(select(AlertRule).where(AlertRule.active.is_(True))).all()
    for rule in rules:
        metadata = dict(rule.metadata_ or {})
        marker = metadata.get("bulk_snoozed_until")
        if not isinstance(marker, str) or not marker:
            continue
        if metadata.get("snoozed_until") == marker:
            metadata.pop("snoozed_until", None)
            metadata.pop("bulk_snoozed_until", None)
            rule.metadata_ = metadata
            restored += 1
        else:
            kept_manual += 1
    db.commit()
    return {"restored": restored, "kept_manual_snooze": kept_manual}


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
            severity=payload.severity,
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


def _is_news_family(alert_type: str | None) -> bool:
    """Familia noticia del triaje: la invalidación de tesis nace de la
    misma noticia aunque su tipo no contenga «news»."""
    kind = (alert_type or "").lower()
    return "news" in kind or kind == "thesis_invalidation"


def _source_evidence(alert, event, source_url):
    """Triaje y tarjeta deben ver el mismo titular, enlace y formulario."""
    metadata = alert.metadata_ or {}
    event_metadata = (event.metadata_ or {}) if event else {}
    source_headline = event_metadata.get("source_headline")
    if not _is_news_family(alert.alert_type):
        # El formulario solo alimenta el triaje de noticias; buscarlo en
        # las ~38.000 abiertas de otras familias era regex tirada.
        return None, None, None
    form = None
    # Una noticia de un tercero puede citar un formulario antiguo. La
    # fecha de publicación del artículo no es la de presentación del
    # filing: solo usar la tarjeta de formulario si el enlace de la
    # alerta abre el propio documento SEC referenciado por el evento.
    if event and source_url and source_url == _safe_http_url(event.url) and isinstance(source_headline, str):
        host = (urlparse(source_url).hostname or "").lower()
        if host == "sec.gov" or host.endswith(".sec.gov"):
            match = re.search(r"\b(10-K|10-Q|8-K|20-F|6-K)\b", source_headline, re.IGNORECASE)
            form = match.group(1).upper() if match else None
    candidates = (
        event.title if event else None,
        metadata.get("event_headline"),
        metadata.get("headline"),
        metadata.get("source_headline"),
    )
    title = next((value.strip() for value in candidates if isinstance(value, str) and value.strip()), None)
    public = None
    if (
        event and event_metadata.get("public") is True
        and event_metadata.get("headline_from_source") is not False
        and source_url and source_url == _safe_http_url(event.url)
        and isinstance(source_headline, str) and source_headline.strip()
    ):
        public = source_headline.strip()
    return title, public, form


def _valuation_ratio(metadata):
    """Valor justo/precio declarado por el productor, si consta.

    Solo cifras del propio aviso (metadata.valuation de
    valuation_level_service: fair_value/close, o margin=(V-P)/V del que
    V/P = 1/(1-margin)); sin cifra no se estima ninguna.
    """
    nested = metadata.get("valuation") if isinstance(metadata.get("valuation"), dict) else {}
    fair = nested.get("fair_value", metadata.get("fair_value"))
    close = nested.get("close", metadata.get("close", metadata.get("price")))
    try:
        if fair is not None and close is not None and float(close) > 0:
            return float(fair) / float(close)
        margin = nested.get("margin")
        if margin is not None and float(margin) < 1:
            return 1.0 / (1.0 - float(margin))
        if margin is not None:
            return float("inf")  # margen >=100 %: extremo no plausible
    except (TypeError, ValueError):
        return None
    return None


def _alert_rule_origin(alert, rules=None):
    """Origen de la regla que disparó la alerta: mine/automatic/unknown.

    Tener ``alert_rule_id`` no hace la regla «del usuario»: en producción
    la mayoría de las ~734 reglas son automáticas (tesis, noticias,
    seguimiento) y tratarlas como explícitas eximía su ruido de la
    caducidad, el pliegue de estado y el cap de crítica sin lado adverso
    confirmado (re-test 2026-12-18: 2.211 abiertos, campana 74). Manda
    la fila de la regla si sigue existiendo (mismo ``_rule_origin`` que
    la lista y la pausa en bloque); si se borró, el sello
    ``rule_source`` que el productor deja en la alerta; una
    invalidación de tesis sin sello es automática por definición y el
    resto heredado sin origen se protege como desconocido, no se
    degrada por adivinación.
    """
    metadata = alert.metadata_ or {}
    rule_id = metadata.get("alert_rule_id")
    if not isinstance(rule_id, int) or isinstance(rule_id, bool):
        return None
    rule = (rules or {}).get(rule_id)
    if rule is not None:
        return _rule_origin(rule)
    source = metadata.get("rule_source")
    if isinstance(source, str) and source.strip():
        return "mine" if source.strip().lower() == "user" else "automatic"
    if (alert.alert_type or "").lower() == "thesis_invalidation":
        return "automatic"
    return "unknown"


def _promotional_evidence(headline: str, summary: str | None) -> bool:
    return bool(
        is_promotional_noise(headline=headline, text="")
        or is_generic_market_headline(headline)
        or nonfinancial_noise_reason(headline=headline, summary=summary)
    )


def _triage_row(alert, company, event, rules=None, promotional_check=_promotional_evidence):
    """Evidencia de una alerta para el triaje (ver services/alert_triage)."""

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
    source_url = _safe_http_url(metadata.get("source_url")) or (_safe_http_url(event.url) if event else None)
    headline, public_headline, event_form = _source_evidence(alert, event, source_url)
    if _is_news_family(alert.alert_type):
        headline = headline or public_headline
    else:
        headline = (
            metadata.get("event_headline") or metadata.get("headline")
            or metadata.get("source_headline")
        )
        if not (isinstance(headline, str) and headline.strip()) and event:
            headline = event.title
    # Ruido que nunca crea crítica/alta (auditoría 2026-12-15): no solo
    # clickbait — también genérica de mercado y lifestyle/suceso sin
    # señal financiera, aunque la fila traiga titular y URL. El triaje
    # aplica el mismo criterio sobre el titular; aquí se aporta además
    # el resumen del evento enlazado. Solo se evalúa si la severidad
    # guardada puede bajar desde critical/high: el cap a medium es un
    # no-op para medium/low/info, y correr tres regex por cada una de
    # las ~38.000 abiertas era parte de los 11 s de la campana.
    _headline_text = headline.strip() if isinstance(headline, str) else ""
    _summary_text = event.summary if event and isinstance(event.summary, str) else None
    return TriageRow(
        promotional=bool(
            _headline_text
            and alert.severity in ("critical", "high")
            and promotional_check(_headline_text, _summary_text)
        ),
        id=alert.id,
        severity=alert.severity or "info",
        status=alert.status or "open",
        alert_type=alert.alert_type or "",
        title=alert.title or "",
        company_id=alert.company_id,
        ticker=company.ticker if company else None,
        headline=headline if isinstance(headline, str) else None,
        event_form=event_form if _is_news_family(alert.alert_type) else None,
        source_url=source_url,
        # La fuente declarada puede venir como source o source_name según
        # el productor; la tarjeta ya leía source_name y el triaje no, así
        # que una alta con fuente visible se contaba como media.
        source_name=(
            metadata.get("source") or metadata.get("source_name")
            or (event.source if event else None)
        ),
        event_date=event.date if event and event_metadata.get("date_source") in ("source", "gdelt_first_seen") else None,
        triggered_at=alert.last_triggered_at,
        created_at=alert.created_at,
        snoozed_until=alert.snoozed_until,
        # Solo la regla propia (o heredada sin origen) conserva las
        # exenciones de «regla explícita del usuario» en el triaje; la
        # automática se capa, se pliega y caduca como cualquier aviso
        # del motor. Precio/tesis siguen protegidos por tipo en
        # is_stale_noise/state_key aunque la regla sea automática.
        user_rule=_alert_rule_origin(alert, rules) in ("mine", "unknown"),
        # Estado sin empresa: las entradas de un screener guardado se
        # pliegan por screener (el día es el valor, no la identidad);
        # sin id declarado no se adivina y cada aviso cuenta.
        state_identity=(
            ("screen", metadata["screen"]["saved_screen_id"])
            if alert.alert_type == "screen_new_matches"
            and isinstance(metadata.get("screen"), dict)
            and isinstance(metadata["screen"].get("saved_screen_id"), int)
            and not isinstance(metadata["screen"].get("saved_screen_id"), bool)
            else None
        ),
        price_rule_event=price_rule_event(alert.alert_type, alert.id, metadata, observation),
        observation_source=str(observation_source) if observation_source else None,
        observation_date=observation_date,
        news_event_id=metadata.get("news_event_id") if isinstance(metadata.get("news_event_id"), int) else None,
        # Dirección del hecho: sin ella el triaje no distinguía una
        # desestimación favorable (positiva) de una demanda nueva.
        impact_direction=(
            event.impact_direction if event and event.impact_direction
            else metadata.get("impact_direction")
            if isinstance(metadata.get("impact_direction"), str) else None
        ),
        valuation_ratio=_valuation_ratio(metadata),
    )


def _alert_relations(db, alerts, companies=None, events=None, rules=None, *, projection=False):
    # La proyección lee solo la evidencia usada en triaje. La página hidrata
    # sus entidades completas aparte; las filas ligeras nunca llegan al DTO.
    company_query, event_query, rule_query = select(Company), select(NewsEvent), select(AlertRule)
    read = db.scalars
    if projection:
        company_query = select(Company.id, Company.ticker, Company.name)
        event_query = select(
            NewsEvent.id, NewsEvent.title, NewsEvent.source, NewsEvent.url,
            NewsEvent.summary, NewsEvent.date, NewsEvent.impact_direction, NewsEvent.metadata_,
        )
        rule_query = select(AlertRule.id, AlertRule.rule_type, AlertRule.metadata_)
        read = db.execute
    # Cachés acotadas y solo durante esta lectura del tenant actual.
    companies = {} if companies is None or len(companies) > 2000 else companies
    events = {} if events is None or len(events) > 2000 else events
    rules = {} if rules is None or len(rules) > 2000 else rules
    company_ids = {a.company_id for a in alerts if a.company_id is not None} - companies.keys()
    if company_ids:
        companies.update(
            (c.id, c) for c in read(company_query.where(Company.id.in_(company_ids)))
        )
    news_ids = {
        (a.metadata_ or {}).get("news_event_id") for a in alerts
        if (a.metadata_ or {}).get("news_event_id")
    } - events.keys()
    if news_ids:
        events.update(
            (e.id, e) for e in read(event_query.where(NewsEvent.id.in_(news_ids)))
        )
    # Origen de la regla que disparó cada alerta (propia/automática):
    # sin él, toda alerta de regla contaba como «regla del usuario».
    rule_ids = {
        (a.metadata_ or {}).get("alert_rule_id") for a in alerts
        if isinstance((a.metadata_ or {}).get("alert_rule_id"), int)
        and not isinstance((a.metadata_ or {}).get("alert_rule_id"), bool)
    } - rules.keys()
    if rule_ids:
        rules.update(
            (r.id, r) for r in read(rule_query.where(AlertRule.id.in_(rule_ids)))
        )
    return companies, events, rules


def _triage_rows(
    alerts, companies, events, relevance=None, rules=None,
    promotional_check=_promotional_evidence,
):
    """Descartar noticias ajenas antes de contar y paginar."""

    relevance = {} if relevance is None else relevance
    rows = []
    is_off_topic = None
    for alert in alerts:
        company = companies.get(alert.company_id)
        event = events.get((alert.metadata_ or {}).get("news_event_id"))
        if event and company and alert.alert_type in TRIAGED_NEWS_TYPES:
            if is_off_topic is None:
                from app.api.routes.news import _is_off_topic as is_off_topic

            key = (event.id, company.id)
            if key not in relevance:
                relevance[key] = is_off_topic(event, company)
            if relevance[key]:
                continue
        rows.append(_triage_row(alert, company, event, rules, promotional_check))
    return rows


# Estados que escribe ReviewAlertService (y el «open» de alta). Un filtro con
# otro valor no puede casar nunca: antes devolvía 200 [] y un error de tecleo
# parecía «no hay alertas».
_ALERT_STATUSES = frozenset({"open", "acknowledged", "snoozed", "resolved"})


class AlertInboxPageOut(BaseModel):
    """Una página y el total de hechos de su misma lectura, antes del corte."""

    items: list[ResearchAlertOut]
    open_count: OpenAlertsCountOut
    total: int
    offset: int
    limit: int
    priority_only: bool
    # Fecha de la proyección que produjo totales y orden. Con la copia
    # SWR de proyecciones caras (ver _alert_projection_meta) puede ser
    # anterior a la petición: se declara con stale=True, nunca se
    # disfraza de lectura exacta.
    as_of: datetime | None = None
    stale: bool = False
    # Búsqueda por ticker aplicada en servidor sobre TODA la bandeja
    # (no solo la página cargada): `query` la declara y
    # `filtered_total` es el tamaño de la vista filtrada que pagina la
    # UI. `total` y `open_count` siguen siendo los globales sin
    # filtrar, para que buscar no encoja la campana ni el resumen.
    query: str | None = None
    filtered_total: int | None = None


def _visible_alerts(db, now, ticker=None, status=None, include_snoozed=False,
                    exclude_stale_noise=False):
    # Filtros de producto siempre antes de la proyección, también para la campana.
    statement = select(ResearchAlert).where(
        ResearchAlert.alert_type.notin_(INTERNAL_ALERT_TYPES),
        or_(
            ResearchAlert.metadata_["audience"].as_string().is_(None),
            ResearchAlert.metadata_["audience"].as_string() != "internal_ops",
        ),
    )
    if exclude_stale_noise:
        # La bandeja prioritaria y la campana no cuentan el ruido
        # informativo caducado (alert_triage.is_stale_noise), pero la
        # proyección lo cargaba y triaba entero en cada recálculo: con
        # miles de abiertas, gran parte del coste era filas que el
        # conteo iba a descartar. Se excluye en SQL solo el subconjunto
        # seguro y demostrable sin triaje: abierta, severidad guardada
        # baja/info (la efectiva nunca sube la guardada), familia
        # informativa caducable, último disparo de hace >=30 días y sin
        # regla que la originara (sin alert_rule_id el productor es
        # automático; con regla, el origen puede ser propio/heredado y
        # la fila se conserva para que decida el triaje). Precio y
        # tesis no están en las familias caducables. El historial y el
        # resumen de backlog NO usan este filtro: necesitan esas filas
        # para declarar caducadas/archivables, y la poda diaria las
        # archiva (resuelta con motivo, nunca borrado).
        kind = func.lower(ResearchAlert.alert_type)
        definitely_stale = (
            (ResearchAlert.status == "open")
            & func.lower(ResearchAlert.severity).in_(("low", "info"))
            & or_(*(kind.startswith(prefix, autoescape=True)
                    for prefix in STALE_NOISE_PREFIXES))
            & (func.coalesce(ResearchAlert.last_triggered_at,
                             ResearchAlert.created_at)
               <= now - STALE_NOISE_MIN_AGE)
            & ResearchAlert.metadata_["alert_rule_id"].as_string().is_(None)
        )
        statement = statement.where(~definitely_stale)
    if ticker:
        # Mismo criterio de identidad que /rules: SAN.MC resuelve SAN.
        company = resolve_company(db, ticker)
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        statement = statement.where(ResearchAlert.company_id == company.id)
    if status and status not in _ALERT_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid alert status")
    expired = (ResearchAlert.status == "snoozed") & (ResearchAlert.snoozed_until <= now)
    if status == "open":
        statement = statement.where(or_(ResearchAlert.status == "open", expired))
    elif status == "snoozed":
        statement = statement.where(
            ResearchAlert.status == "snoozed",
            or_(ResearchAlert.snoozed_until.is_(None), ResearchAlert.snoozed_until > now),
        )
    elif status:
        statement = statement.where(ResearchAlert.status == status)
    elif not include_snoozed:
        statement = statement.where(or_(ResearchAlert.status != "snoozed", expired))
    return statement


def _alert_sample(db, statement, now, limit):
    """Clientes de lista (p. ej. Inicio), sin prometer un total global.

    Evitar proyectar todo el historial por tres tarjetas. Si el primer
    recorte está lleno de copias se amplía una vez, siempre hasta el tope
    histórico de 2.000 filas. Los totales nunca leen de esta muestra.
    """
    expired = (ResearchAlert.status == "snoozed") & (ResearchAlert.snoozed_until <= now)
    # No gastar la muestra en oportunidades automáticas que el triaje
    # nunca considera prioritarias. Las reglas explícitas conservan su rango.
    kind = func.lower(ResearchAlert.alert_type)
    # Descartar en bloque el resto de familias sin evaluar cada LIKE.
    initial = min(map(len, OPPORTUNITY_PREFIXES))
    heads = sorted({prefix[:initial] for prefix in OPPORTUNITY_PREFIXES})
    automatic = (
        func.substr(kind, 1, initial).in_(heads)
        & or_(*(kind.startswith(prefix, autoescape=True) for prefix in OPPORTUNITY_PREFIXES))
        & ResearchAlert.metadata_["alert_rule_id"].as_string().is_(None)
    )
    # Una crítica/alta genérica (plantilla de revisión o noticia sin
    # titular/fuente/evento enlazado) se degrada a medium en el triaje:
    # si el recorte de la muestra la rankea por su severidad guardada,
    # llena las 200 filas, expulsa a la accionable con evidencia que sí
    # encabeza la bandeja y Inicio enseña genéricas sin titular. Mismo
    # criterio que alert_triage, aplicado antes del corte.
    title_lower = func.lower(ResearchAlert.title)
    generic_title = or_(*(
        title_lower.startswith(prefix, autoescape=True)
        for prefix in ("revisión necesaria", "revision necesaria", "review needed",
                       "noticia material", "material news", "sin titular", "untitled")
    ))
    # Sin titular en metadata ni evento enlazado que lo aporte no hay
    # crítica/alta accionable (alert_triage), aunque traiga enlace o
    # fuente declarada: un dominio no acredita el hecho. La
    # invalidación de tesis es familia noticia también aquí; sin esto
    # sus altas sin titular llenaban el recorte y expulsaban la
    # accionable que encabeza la bandeja.
    news_without_evidence = (
        (kind.contains("news", autoescape=True) | (kind == "thesis_invalidation"))
        & ResearchAlert.metadata_["headline"].as_string().is_(None)
        & ResearchAlert.metadata_["event_headline"].as_string().is_(None)
        & ResearchAlert.metadata_["source_headline"].as_string().is_(None)
        & ResearchAlert.metadata_["news_event_id"].as_string().is_(None)
    )
    no_evidence = generic_title | news_without_evidence
    # El corte de la muestra también es priorización: ordenar solo por la
    # severidad guardada dejaba que cientos de positivas «críticas» (que el
    # triaje capa a alta) y de valores sin posición llenaran las 200 filas
    # y expulsaran la alta de tu mayor posición o la crítica adversa, que
    # nunca llegaban al triaje ni al orden por peso de la bandeja. El
    # ranking previo al corte espeja ese orden final: banda de estado,
    # severidad ya capada por dirección declarada, peso y recencia.
    # La dirección del evento enlazado o inferida del titular
    # la sigue aplicando el triaje sobre lo que entra.
    weights = _portfolio_weights(db)
    weight_expr = case(
        *(
            (ResearchAlert.company_id == company_id, weight)
            for company_id, weight in weights.items()
        ),
        else_=0.0,
    ) if weights else case(
        (ResearchAlert.company_id.is_(None), 0.0), else_=0.0,
    )
    direction = func.lower(func.coalesce(
        ResearchAlert.metadata_["impact_direction"].as_string(), "",
    ))
    positive = or_(
        kind == "news_material_positive",
        direction.in_(("positive", "positivo", "positiva", "bullish",
                       "favorable", "alcista", "mixed", "mixto", "mixta")),
    )
    neutral = direction.in_(("neutral", "neutro", "neutra"))
    severity_rank = case(
        (
            ResearchAlert.severity.in_(("critical", "high"))
            & (automatic | no_evidence | neutral),
            2,
        ),
        ((ResearchAlert.severity == "critical") & positive, 1),
        (ResearchAlert.severity == "critical", 0),
        (ResearchAlert.severity == "high", 1),
        (ResearchAlert.severity == "medium", 2),
        (ResearchAlert.severity == "low", 3),
        else_=4,
    )
    # Mismo orden determinista que _ordered_inbox (la bandeja): banda
    # de estado —abiertas accionables, abiertas resto, reconocidas,
    # silenciadas, cerradas—, ámbito de cartera (tus posiciones y los
    # avisos generales separados de los valores fuera de cartera, que
    # se agrupan después), severidad, peso, recencia e id. Sin espejar
    # el ámbito en el recorte, la muestra de Inicio se llenaba de
    # críticas ajenas y expulsaba la alta de tu posición que encabeza
    # la bandeja: Inicio y bandeja no coincidían.
    open_band = or_(ResearchAlert.status == "open", expired)
    # Ámbito: peso positivo o aviso general (sin empresa; un insider
    # sin empresa enlazada es de un emisor concreto, no general).
    scope_rank = case(
        (weight_expr > 0, 0),
        (
            ResearchAlert.company_id.is_(None)
            & ~kind.startswith("insider", autoescape=True),
            0,
        ),
        else_=1,
    )
    ranked = statement.order_by(
        case(
            (open_band & (severity_rank <= 1), 0),
            (open_band, 1),
            (ResearchAlert.status == "acknowledged", 2),
            (ResearchAlert.status == "snoozed", 3),
            else_=4,
        ),
        scope_rank,
        severity_rank,
        desc(weight_expr),
        desc(func.coalesce(ResearchAlert.last_triggered_at, ResearchAlert.created_at)),
        desc(ResearchAlert.id),
    )
    scan_limit = min(2000, max(200, 20 * limit))
    batch = db.scalars(ranked.limit(scan_limit)).all()
    companies, events, rules = _alert_relations(db, batch)
    rows = _triage_rows(batch, companies, events, None, rules)
    representatives = triage(rows, now)
    if len(representatives) < limit and len(batch) == scan_limit < 2000:
        extra = db.scalars(ranked.offset(scan_limit).limit(2000 - scan_limit)).all()
        companies, events, rules = _alert_relations(db, extra, companies, events, rules)
        rows.extend(_triage_rows(extra, companies, events, None, rules))
        representatives = triage(rows, now)
        batch = [*batch, *extra]
    return representatives, {a.id: a for a in batch}, companies, events


# El histórico no sirve copias SWR. La clave lógica se aísla por motor y
# tenant; cada hit relee y compara exactamente el material del triaje.
_HISTORY_REUSE_MAX_ROWS = 30_000
_HISTORY_REUSE_MAX_BYTES = 16 * 1024 * 1024
_history_reuse_guard = threading.Lock()
_history_reuse: dict = {}


def _history_next_boundary(rows, now):
    # > para caducidad editorial y >= para silenciado/ruido. Invalidar
    # también en igualdad es conservador y evita depender del operador.
    cutoff = now + timedelta(seconds=60)
    for row in rows:
        timestamps = (
            (row.event_date, (timedelta(0), CRITICAL_MAX_AGE, HIGH_MAX_AGE, LOW_MAX_AGE)),
            (row.triggered_at, (timedelta(0), CRITICAL_MAX_AGE, HIGH_MAX_AGE,
                                    LOW_MAX_AGE, STALE_NOISE_MIN_AGE)),
            (row.created_at, (timedelta(0), CRITICAL_MAX_AGE, HIGH_MAX_AGE,
                              LOW_MAX_AGE, STALE_NOISE_MIN_AGE)),
            (row.snoozed_until, (timedelta(0),)),
        )
        for at, spans in timestamps:
            if at is None:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=UTC)
            for span in spans:
                try:
                    boundary = at + span
                except OverflowError:
                    continue
                if now <= boundary < cutoff:
                    cutoff = boundary
    return cutoff


def _history_source_bytes(batch, companies, events, rules):
    # Solo serializamos tipos ya leídos por SQLAlchemy, nunca deserializamos
    # bytes. Comparar el contenido completo distingue incluso tipos JSON
    # que Python considera iguales (por ejemplo True y 1).
    def encode_date(value):
        if isinstance(value, datetime):
            return value.isoformat()
        raise TypeError("Unexpected history projection value")
    return json.dumps((
        tuple(tuple(row) for row in batch),
        tuple(tuple(row) for _, row in sorted(companies.items())),
        tuple(tuple(row) for _, row in sorted(events.items())),
        tuple(tuple(row) for _, row in sorted(rules.items())),
    ), default=encode_date, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _compute_alert_projection(db, statement, now, *, history_key=None):
    """Triaje exacto de la campana y la bandeja, sin hidratar todo el histórico.

    Se proyectan solo las columnas necesarias. Se reutilizan las relaciones
    entre lotes y se hidratan únicamente los elementos de la página elegida.
    """
    rows = []
    companies, events, relevance, rules = {}, {}, {}, {}
    # Diferentes alertas pueden compartir el mismo titular y resumen. No
    # repetir el análisis de texto por copia ni guardar nada entre peticiones.
    promotional_check = lru_cache(maxsize=512)(_promotional_evidence)
    candidates = statement.with_only_columns(
        ResearchAlert.id, ResearchAlert.company_id, ResearchAlert.status,
        ResearchAlert.severity, ResearchAlert.alert_type, ResearchAlert.title,
        ResearchAlert.metadata_, ResearchAlert.snoozed_until,
        ResearchAlert.last_triggered_at, ResearchAlert.created_at,
    )
    # Lotes de 5.000: con 1.000, las ~38.000 abiertas visibles de producción
    # (medido 2026-12-15) pagaban ~76 consultas IN de relaciones por lectura;
    # la metadata media es de 139 B, así que el lote grande no tensiona RAM.
    # Materializar primero y triar despues SIN conexion: antes el triaje
    # Python de cada lote corria con la transaccion abierta y, bajo
    # saturacion CPU del host (18-dic-2026: backlog/open-count 202-206 s),
    # la sesion pasaba >30 s idle-in-transaction entre consultas, Postgres
    # la mataba y el rollback de limpieza explotaba reteniendo el pool.
    # El BFF puede vencer antes del log del DTO. Registrar por fase al
    # terminar o fallar, sin SQL, filas ni identificadores.
    durations = dict.fromkeys(("candidate", "relations", "editorial", "triage"), 0.0)
    started = phase_started = time.perf_counter()
    phase = "candidate"
    candidates_read = 0
    batch_count = 0
    outcome = "ok"

    def next_phase(name: str) -> None:
        nonlocal phase, phase_started
        tick = time.perf_counter()
        durations[phase] += tick - phase_started
        phase_started = tick
        phase = name

    try:
        batches = []
        for batch in db.execute(candidates.execution_options(yield_per=5000)).partitions():
            batches.append(list(batch))
            candidates_read += len(batches[-1])
            batch_count += 1
        use_history = history_key is not None and candidates_read <= _HISTORY_REUSE_MAX_ROWS
        frames = []
        source_parts = []
        source_size = 0
        source_valid = True
        with _history_reuse_guard:
            cached = _history_reuse.get(history_key) if use_history else None
        for batch in batches:
            next_phase("relations")
            companies, events, rules = _alert_relations(
                db, batch, companies, events, rules, projection=True,
            )
            # Soltar la conexión antes del triaje CPU de este lote.
            _rollback_quietly(db)
            next_phase("editorial")
            if use_history:
                frames.append((batch, companies.copy(), events.copy(), rules.copy()))
                if source_valid:
                    try:
                        part = _history_source_bytes(batch, companies, events, rules)
                        source_size += len(part)
                        if source_size <= _HISTORY_REUSE_MAX_BYTES:
                            source_parts.append(part)
                        else:
                            source_valid = False
                    except (TypeError, ValueError):
                        source_valid = False
                    if not source_valid:
                        source_parts.clear()
                continue
            if len(relevance) > 2000:
                relevance.clear()
            rows.extend(_triage_rows(batch, companies, events, relevance, rules, promotional_check))
        if use_history:
            source = tuple(source_parts) if source_valid else None
            if (source is not None and cached is not None and cached[0] <= now < cached[1]
                    and source == cached[2]):
                outcome = "history_reused"
                return list(cached[3]), {}, {}
            for batch, batch_companies, batch_events, batch_rules in frames:
                if len(relevance) > 2000:
                    relevance.clear()
                rows.extend(_triage_rows(
                    batch, batch_companies, batch_events, relevance, batch_rules, promotional_check,
                ))
        next_phase("triage")
        cutoff = _history_next_boundary(rows, now) if use_history and source is not None else now
        result = triage(rows, now)
        if cutoff > now:
            with _history_reuse_guard:
                # Dos snapshots por proceso; una carrera solo causa miss.
                _history_reuse.pop(history_key, None)
                if len(_history_reuse) >= 2:
                    _history_reuse.pop(next(iter(_history_reuse)))
                _history_reuse[history_key] = (now, cutoff, source, tuple(result))
        return result, {}, {}
    except Exception as exc:
        outcome = type(exc).__name__
        raise
    finally:
        ended = time.perf_counter()
        durations[phase] += ended - phase_started
        elapsed = ended - started
        if outcome not in ("ok", "history_reused") or elapsed >= 2.0 or os.environ.get("ALERTS_TIMING") == "1":
            _projection_logger.info(
                "alerts_projection outcome=%s stage=%s candidates=%d batches=%d "
                "candidate_ms=%.1f relations_ms=%.1f editorial_ms=%.1f "
                "triage_ms=%.1f total_ms=%.1f",
                outcome, phase, candidates_read, batch_count,
                1000 * durations["candidate"], 1000 * durations["relations"],
                1000 * durations["editorial"], 1000 * durations["triage"], 1000 * elapsed,
            )



# --- Proyección abierta cacheada con singleflight + SWR -------------------
# Medido en producción (2026-12-15): 51.685 alertas abiertas (~38.000
# visibles) y cada GET /alerts/open-count o bandeja prioritaria las triaba
# TODAS en Python: 11 s en vacío, 105 s bajo contención, con el único proceso
# uvicorn al 101 % de CPU y /health/ready tardando 9,3 s. La campana sondea
# en bucle y cada sondeo concurrente repetía el escaneo entero (stampede
# sobre el GIL y el pool). La campana ya cachea su conteo (SWR, ver abajo)
# (_SingleFlightTTLCache), pero la bandeja prioritaria seguía pagando el
# escaneo entero en cada carga y el recálculo de la campana no compartía
# nada con ella. Ahora la proyección canónica «open» se calcula
# una sola vez por tenant y se sirve de memoria:
# - Huella de pertenencia (count/max/sum de id y max de
#   last_triggered_at/created_at sobre el mismo statement, ~54 ms
#   medidos en prod frente a 11 s): cualquier alta/baja/ack/snooze
#   cambia la huella y la siguiente lectura recalcula; no hay ventana en la
#   que la campana cuente un conjunto ya distinto. El max de disparo
#   cubre el re-disparo EN LA MISMA FILA (el worker refresca severidad,
#   mensaje y last_triggered_at sin crear fila: con solo id, el total y
#   la severidad quedaban atascados en la copia hasta vencer el TTL).
# - TTL de 120 s solo acota lo que la huella no ve (severidad efectiva por
#   edad, titular editado en la noticia enlazada).
# - Singleflight: un hilo recalcula; el resto sirve la copia anterior
#   (stale-while-revalidate) o, en frío sin copia, espera soltando antes su
#   conexión del pool (rollback: en un GET no hay nada que perder) para no
#   convertir la espera en presión sobre el pool.
# Solo se cachean los representantes (dataclasses planas, sin sesión); las
# relaciones ORM de la página elegida se cargan frescas en cada lectura.
_PROJECTION_TTL_S = 120.0
# Presupuesto de pantalla <3 s: si triar la proyección costó más de esto
# (producción: ~11 s con 51.685 abiertas y churn constante de workers,
# así que la huella cambiaba entre lecturas y casi cada carga de la
# bandeja pagaba el escaneo entero en la request, ~15 s con reintento),
# la copia se sirve al instante FECHADA (as_of + stale) y un único hilo
# de fondo la refresca con sesión propia. Las proyecciones baratas
# conservan la semántica exacta por huella: recalcularlas no rompe el
# presupuesto y no hay motivo para servir una copia.
# Umbrales bajos a propósito: Inicio lee el resumen de backlog con un
# presupuesto auxiliar de 2 s, y una proyección de ~2.211 hechos que en
# caliente tria en <1,5 s se quedaba «barata», así que cada churn la
# re-triaba en la request y bajo contención pasaba de 2 s: Inicio
# recibía backlog=null y la tarjeta se leía como «sin alertas» con
# miles de eventos en la bandeja. Con copia cara, Inicio recibe los
# conteos fechados al instante y el refresco va en fondo.
_PROJECTION_SWR_MIN_COMPUTE_S = 0.5
# 1.000, no 2.000: el re-test 2026-12-20 contó 1.922 hechos abiertos
# (bajo el umbral anterior) y la bandeja seguía pagando el re-triaje
# en la request con cada churn si el cálculo en caliente bajaba de
# 0,5 s. Con miles de candidatas crudas tras los representantes, una
# proyección de >1.000 hechos ya es cara bajo contención: copia
# fechada al instante y refresco único en fondo.
_PROJECTION_SWR_MIN_ROWS = 1000
_PROJECTION_RETRY_S = 30.0
# Frescura declarada por EDAD de la copia, no por huella: con churn
# constante de workers la huella se mueve entre lecturas siempre, así
# que declarar stale por huella dejaba «Datos de las HH:MM;
# actualizando…» permanente en /alerts aunque la copia tuviera
# segundos y el refresco de fondo hubiera terminado. Una copia de
# menos de _PROJECTION_FRESH_S se declara vigente (la evaluación de
# reglas corre cada 5 min) y el refresco en fondo la mantiene
# convergiendo; solo una copia más vieja se declara fechada.
_PROJECTION_FRESH_S = 60.0
# Cadencia mínima del refresco en fondo por churn: sin ella, cada
# lectura tras un refresco de ~11 s relanzaba otro triaje entero
# (huella movida otra vez) y el motor triaba sin pausa. Con 30 s la
# copia converge en pasos y nunca envejece más allá de la ventana de
# frescura salvo que el refresco falle (entonces sí se declara stale
# y el front sondea hasta que converge). Una acción del usuario no
# reflejada en la copia (generación distinta) refresca al instante.
_PROJECTION_REFRESH_MIN_S = 30.0
# Entrada: (huella, computed_at_ts, representantes, compute_s, generación)
_projection_cache: dict = {}
_projection_locks: dict = {}
_projection_inflight: set = set()
_projection_retry_after: dict = {}
_projection_generations: dict = {}
_projection_guard = threading.Lock()


def _projection_fingerprint(db, statement) -> tuple:
    row = db.execute(
        statement.with_only_columns(
            func.count(), func.max(ResearchAlert.id), func.sum(ResearchAlert.id),
            func.max(ResearchAlert.last_triggered_at),
            func.max(ResearchAlert.created_at),
        ).order_by(None)
    ).one()
    return (row[0], row[1], row[2], row[3], row[4])


def _projection_expensive(entry) -> bool:
    return entry[3] > _PROJECTION_SWR_MIN_COMPUTE_S or len(entry[2]) > _PROJECTION_SWR_MIN_ROWS


def _projection_meta(entry, *, stale: bool) -> dict:
    return {
        "as_of": datetime.fromtimestamp(entry[1], tz=UTC),
        "stale": stale,
    }


def _projection_age_s(entry, now_ts: float) -> float:
    return max(0.0, now_ts - entry[1])


def _projection_is_stale(entry, now_ts: float) -> bool:
    """Fechada solo si la copia supera la ventana de frescura."""
    return _projection_age_s(entry, now_ts) > _PROJECTION_FRESH_S


def _store_projection(key, fingerprint, computed_at_ts, representatives, compute_s, generation):
    """Guarda la copia solo si la generacion sigue vigente (atomico).

    La comprobacion y la escritura van bajo el mismo guard: antes el
    refresco de fondo comprobaba la generacion, soltaba el guard y luego
    guardaba, y una accion del usuario en esa ventana (ack/resolve/snooze)
    quedaba resucitada por la copia vieja. Devuelve si guardo.

    La poda por tamano solo limpia copias y backoffs: limpiar locks o
    inflight con hilos dentro creaba dos locks para la misma clave
    (doble triaje) o permitia un segundo refresco concurrente.
    """
    with _projection_guard:
        if _projection_generations.get(key, 0) != generation:
            return False
        if len(_projection_cache) > 32 and key not in _projection_cache:
            _projection_cache.clear()
            _projection_retry_after.clear()
        _projection_cache[key] = (
            fingerprint, computed_at_ts, representatives, compute_s, generation,
        )
        return True


def _alerts_refresh_session(bind: Engine | Connection) -> Session:
    """Sesión del mismo motor; nunca reutiliza la conexión de la petición."""
    return SessionLocal(bind=bind.engine)


def _projection_spawn(target) -> None:
    threading.Thread(
        target=target, daemon=True, name="alerts-projection-refresh",
    ).start()


def _backlog_statement(db, now):
    """Statement canónico del resumen de backlog (ruta y refresco SWR).

    Abierto + reconocido (y aplazado ya vencido, que cuenta como abierto):
    la poda archiva open/acknowledged, así que con solo status="open" la
    rama acknowledged y las candidatas reconocidas no llegarían nunca al
    resumen.
    """
    expired = (ResearchAlert.status == "snoozed") & (ResearchAlert.snoozed_until <= now)
    return _visible_alerts(db, now, include_snoozed=True).where(
        or_(ResearchAlert.status.in_(("open", "acknowledged")), expired)
    )


# Alcances cuya copia cara puede refrescarse en fondo reconstruyendo su
# statement. Un alcance fuera de esta lista NUNCA entra en SWR: serviría su
# copia fechada para siempre, porque el refresco no sabría recalcularla
# (era el caso de "backlog": el refresco solo conocía "open" y el resumen
# quedaba congelado en la primera proyección cara hasta reiniciar).
_PROJECTION_REFRESHABLE_SCOPES = frozenset({"open", "backlog"})


def _projection_statement(db, now, cache_scope):
    if cache_scope == "open":
        # Mismo conjunto que piden campana y bandeja prioritaria,
        # incluido el prefiltrado SQL de caducados seguros: si el
        # refresco en fondo reconstruyera otro conjunto, la huella y
        # los representantes dejarían de corresponder a la lectura.
        return _visible_alerts(db, now, status="open", exclude_stale_noise=True)
    if cache_scope == "backlog":
        return _backlog_statement(db, now)
    return None


def _refresh_projection_background(key, tenant_id, cache_scope, generation) -> None:
    started = time.monotonic()
    try:
        if cache_scope not in _PROJECTION_REFRESHABLE_SCOPES:
            return
        now = datetime.now(UTC)
        with _alerts_refresh_session(key[0]) as session:
            session.info["tenant_id"] = tenant_id
            statement = _projection_statement(session, now, cache_scope)
            fingerprint = _projection_fingerprint(session, statement)
            compute_started = time.monotonic()
            representatives, _, _ = _compute_alert_projection(session, statement, now)
            compute_s = time.monotonic() - compute_started
        # Hubo una accion del usuario durante el refresco: su copia
        # quirurgica manda y la siguiente lectura relanza el refresco.
        # _store_projection comprueba la generacion y guarda bajo el
        # mismo guard; guardar esto podria resucitar la ya reconocida.
        if not _store_projection(
            key, fingerprint, now.timestamp(), representatives, compute_s, generation,
        ):
            return
        logger.info(
            "alerts projection refreshed in %.2fs (%d representatives)",
            time.monotonic() - started, len(representatives),
        )
    except BaseException:
        logger.warning("alerts projection refresh failed; serving dated copy", exc_info=True)
        with _projection_guard:
            _projection_retry_after[key] = time.monotonic() + _PROJECTION_RETRY_S
    finally:
        with _projection_guard:
            _projection_inflight.discard(key)


def _maybe_spawn_projection_refresh(key, tenant_id, cache_scope) -> None:
    with _projection_guard:
        if key in _projection_inflight:
            return
        if time.monotonic() < _projection_retry_after.get(key, 0.0):
            return
        _projection_inflight.add(key)
        generation = _projection_generations.get(key, 0)
    try:
        _projection_spawn(lambda: _refresh_projection_background(
            key, tenant_id, cache_scope, generation,
        ))
    except BaseException:
        logger.warning("alerts projection refresh spawn failed", exc_info=True)
        with _projection_guard:
            _projection_inflight.discard(key)
            _projection_retry_after[key] = time.monotonic() + _PROJECTION_RETRY_S


def _projection_note_user_action(db, affected_ids: set[int], action: str) -> None:
    """La acción del usuario se refleja ya en las copias, sin re-triar todo.

    Reconocer/resolver/silenciar retira el representante de la copia
    abierta (la acción cierra también las copias plegadas del mismo
    hecho, así que el refresco de fondo no promueve ninguna). La copia
    de backlog se actualiza igual: reconocer pasa el representante a
    reconocido (fuera del conteo abierto y de «por revisar», con la
    severidad efectiva capada a media como en el triaje) y
    resolver/silenciar lo retira. Sin esto el resumen de backlog
    (Inicio y panel «Qué cambió», que no declara fecha) seguía
    contando el hecho ya descartado como abierto y por revisar hasta
    que la cadencia de refresco lo convergía, mientras la campana y
    la bandeja ya lo habían bajado: las superficies no cuadraban.
    Reabrir no puede inventar su fila de triaje: marca generación en
    ambas copias y el refresco la trae (la generación distinta
    refresca al instante y la copia se declara por su edad, ver
    _PROJECTION_FRESH_S). La fecha as_of no se toca.
    """
    tenant_id = db.info.get("tenant_id") if hasattr(db, "info") else None
    if tenant_id is None:
        return
    refresh = []
    with _projection_guard:
        for scope in ("open", "backlog"):
            key = (db.get_bind(), tenant_id, scope)
            generation = _projection_generations.get(key, 0) + 1
            _projection_generations[key] = generation
            entry = _projection_cache.get(key)
            if entry is None:
                continue
            if action in ("acknowledge", "resolve", "snooze"):
                if scope == "backlog" and action == "acknowledge":
                    representatives = [
                        _replace_row(
                            row, status="acknowledged",
                            effective_severity=(
                                "medium"
                                if row.effective_severity in ("critical", "high")
                                else row.effective_severity
                            ),
                        ) if row.id in affected_ids else row
                        for row in entry[2]
                    ]
                else:
                    # La muestra de Inicio puede haber elegido otra copia
                    # del hecho antes del refresco: retirar también el
                    # representante anterior.
                    representatives = [
                        row for row in entry[2] if row.id not in affected_ids
                    ]
                entry = (
                    entry[0], entry[1], representatives, entry[3], generation,
                )
                _projection_cache[key] = entry
            if _projection_expensive(entry):
                refresh.append((key, scope))
    for key, scope in refresh:
        _maybe_spawn_projection_refresh(key, tenant_id, scope)


def _alert_projection_meta(db, statement, now, *, cache_scope=None):
    """Representantes + fecha de la proyección que los produjo.

    - Huella intacta y TTL vigente: copia exacta, stale=False.
    - Proyección cara con copia (huella movida por churn o TTL vencido):
      copia inmediata y refresco único en fondo con cadencia mínima;
      stale=True solo si la copia supera la ventana de frescura
      (_PROJECTION_FRESH_S), nunca por la huella sola. Ninguna
      request en caliente espera al triaje entero.
    - Proyección barata o frío sin copia: singleflight síncrono exacto;
      quien espera con copia la sirve fechada y quien espera en frío
      suelta su conexión del pool antes (rollback), sin pool_pressure.
    """
    tenant_id = db.info.get("tenant_id") if hasattr(db, "info") else None
    if cache_scope is None or tenant_id is None:
        representatives, companies, events = _compute_alert_projection(db, statement, now)
        return representatives, companies, events, {"as_of": now, "stale": False}
    # La clave incluye el bind: en producción es el único engine; en tests
    # cada sesión efímera tiene el suyo y nunca hereda la copia de otra BD.
    key = (db.get_bind(), tenant_id, cache_scope)
    fingerprint = _projection_fingerprint(db, statement)
    with _projection_guard:
        entry = _projection_cache.get(key)
        lock = _projection_locks.setdefault(key, threading.Lock())
    if entry is not None and entry[0] == fingerprint \
            and entry[1] + _PROJECTION_TTL_S > now.timestamp():
        return list(entry[2]), {}, {}, _projection_meta(entry, stale=False)
    if entry is not None and _projection_expensive(entry) \
            and cache_scope in _PROJECTION_REFRESHABLE_SCOPES:
        with _projection_guard:
            generation = _projection_generations.get(key, 0)
        # Refrescar en fondo si la copia ya no es joven o si una acción
        # del usuario aún no está reflejada en ella (generación
        # distinta: p. ej. reabrir, que la copia quirúrgica no puede
        # inventar). Una copia joven con la huella movida por churn se
        # sirve vigente sin relanzar el triaje entero en cada lectura.
        if _projection_age_s(entry, now.timestamp()) >= _PROJECTION_REFRESH_MIN_S \
                or entry[4] != generation:
            _maybe_spawn_projection_refresh(key, tenant_id, cache_scope)
        return list(entry[2]), {}, {}, _projection_meta(
            entry, stale=_projection_is_stale(entry, now.timestamp()),
        )
    if not lock.acquire(blocking=False):
        if entry is not None:
            # Otro hilo ya recalcula: servir la copia es mejor que
            # encolar otro escaneo tras el GIL; fechada solo si vieja.
            return list(entry[2]), {}, {}, _projection_meta(
                entry, stale=_projection_is_stale(entry, now.timestamp()),
            )
        # Frío sin copia: esperar sin retener conexión del pool.
        db.rollback()
        lock.acquire()
        try:
            with _projection_guard:
                entry = _projection_cache.get(key)
            if entry is not None:
                # El líder acaba de calcularla: joven aunque la huella
                # ya se haya movido por churn durante el cálculo.
                return list(entry[2]), {}, {}, _projection_meta(
                    entry, stale=_projection_is_stale(entry, now.timestamp()),
                )
        finally:
            lock.release()
        return _alert_projection_meta(db, statement, now, cache_scope=cache_scope)
    try:
        # Releer bajo el lock: otro hilo pudo refrescar entre la huella y aquí.
        with _projection_guard:
            entry = _projection_cache.get(key)
            generation = _projection_generations.get(key, 0)
        if entry is not None and entry[0] == fingerprint \
                and entry[1] + _PROJECTION_TTL_S > now.timestamp():
            return list(entry[2]), {}, {}, _projection_meta(entry, stale=False)
        compute_started = time.monotonic()
        representatives, companies, events = _compute_alert_projection(db, statement, now)
        compute_s = time.monotonic() - compute_started
        _store_projection(
            key, fingerprint, now.timestamp(), representatives, compute_s, generation,
        )
        with _projection_guard:
            _projection_locks[key] = lock
        return list(representatives), companies, events, {"as_of": now, "stale": False}
    finally:
        lock.release()


def _alert_projection(db, statement, now, *, cache_scope=None):
    representatives, companies, events, _meta = _alert_projection_meta(
        db, statement, now, cache_scope=cache_scope,
    )
    return representatives, companies, events


def _open_counts(representatives, now):
    counts = dict.fromkeys(SEVERITIES, 0)
    for row in representatives:
        # El ruido informativo caducado (baja/info 30+ días) ya no es un
        # abierto que contar: sigue en el historial y en el resumen del
        # backlog como caducado/archivable, no inflando el total.
        if is_open(row, now) and not row.stale_noise:
            counts[row.effective_severity] += 1
    return OpenAlertsCountOut(open=sum(counts.values()), **counts)


def _portfolio_weights(db) -> dict[int, float]:
    """Peso (%) de cada empresa en las posiciones del tenant.

    Una sola consulta agregada sobre posiciones (decenas de filas, no la
    proyección de alertas): valor en moneda base con fallback al nativo
    heredado, cortos por magnitud. Las posiciones con valoración en
    suspenso no son una cotización (ver Position.valuation_hold_reason):
    fuera de numerador y denominador, nunca un peso inventado. Sin
    posiciones valoradas devuelve {} y el orden es el de siempre.
    El ámbito es «todas las posiciones del tenant, sin caja», el mismo
    que declara la UI («% de tus posiciones»).
    """
    value = func.coalesce(Position.market_value_base, Position.market_value)
    rows = db.execute(
        select(Position.company_id, func.sum(func.abs(value)))
        .where(*tenant_filters(db, Position), Position.quantity != 0,
               Position.valuation_hold_reason.is_(None))
        .group_by(Position.company_id)
    ).all()
    total = sum(float(amount or 0) for _, amount in rows)
    if total <= 0:
        return {}
    by_company = {
        company_id: round(100.0 * float(amount or 0) / total, 2)
        for company_id, amount in rows
        if company_id is not None and float(amount or 0) > 0
    }
    # La misma empresa puede tener dos filas Company (SAN y SAN.MC):
    # la posición cuelga de una y la alerta de la otra, y el peso no
    # priorizaba la alerta de tu mayor posición (ni en la bandeja ni
    # en el ranking previo al corte de la muestra). Se agrega por
    # identidad sin sufijo de bolsa y se declara en todas sus filas.
    tickers = dict(db.execute(
        select(Company.id, Company.ticker)
        .where(Company.id.in_(by_company.keys()))
    ).all())
    by_identity: dict[str, float] = {}
    for company_id, weight in by_company.items():
        identity = company_identity(tickers.get(company_id))
        if identity:
            by_identity[identity] = round(by_identity.get(identity, 0.0) + weight, 2)
    if not by_identity:
        return by_company
    for company_id, ticker in db.execute(
        select(Company.id, Company.ticker).where(or_(*(
            func.upper(Company.ticker).like(
                identity.replace("\\", "\\\\").replace("%", "\\%")
                .replace("_", "\\_") + ".%", escape="\\")
            | (func.upper(Company.ticker) == identity)
            for identity in by_identity
        )))
    ).all():
        weight = by_identity.get(company_identity(ticker))
        if weight:
            by_company[company_id] = weight
    return by_company


def _ordered_inbox(representatives, now, ticker, weights=None):
    # Orden determinista y explicable en la UI: primero la banda de
    # estado (abiertas accionables, abiertas resto, reconocidas,
    # silenciadas, cerradas) y dentro de cada banda el ámbito de
    # cartera —tus posiciones y los avisos generales separados de los
    # valores fuera de cartera, agrupados después—; dentro de cada
    # ámbito, severidad efectiva, peso en posiciones descendente,
    # fecha de disparo descendente e id descendente como desempate
    # total. Una crítica de un valor que no tienes ya no desplaza de
    # la cabeza (ni del titular de Inicio) a la alta de tu posición:
    # sigue contando igual en campana/bandeja y conserva su severidad,
    # solo se lee en su grupo. El peso manda sobre la fecha dentro de
    # la misma severidad: con recencia primero, una alta de una
    # posición del 3,6 % encabezaba sobre otra del 61,3 % y el orden
    # no cumplía lo declarado. Sin posición el peso es 0 y entre esas
    # manda la fecha. `ticker` se conserva en la firma por los
    # llamantes; ya no altera el orden.
    weights = weights or {}
    rank = {name: index for index, name in enumerate(SEVERITIES)}

    def weight(row) -> float:
        return weights.get(row.company_id, 0.0) if row.company_id is not None else 0.0

    def scope(row) -> int:
        # 0 = posiciones y avisos generales (sin empresa); 1 = empresa
        # que no tienes. Un insider sin empresa enlazada es de un
        # emisor concreto, no un aviso general. Espejo de
        # alertPortfolioScope en lib/alerts/triggered-groups.ts.
        if weight(row) > 0:
            return 0
        if row.company_id is None and not (row.alert_type or "").lower().startswith("insider"):
            return 0
        return 1

    def band(row) -> int:
        if is_open(row, now):
            return 0 if row.effective_severity in ("critical", "high") else 1
        return {"acknowledged": 2, "snoozed": 3}.get(row.status, 4)

    def sort_key(row):
        at = row.triggered_at or row.created_at
        return (
            band(row),
            scope(row),
            rank.get(row.effective_severity, rank["medium"]),
            -weight(row),
            -(at.timestamp() if at else 0),
            -row.id,
        )

    return sorted(representatives, key=sort_key)


class _SingleFlightTTLCache:
    """Cache TTL stale-while-revalidate con un solo calculo en vuelo.

    Diagnostico 2026-12-15 (post #9184/#9188): la campana sondea cada
    ~60 s (n=5/300 s en logs) y el TTL era tambien 60 s, asi que casi
    cada sondeo llegaba con la entrada vencida: el lider pagaba la
    proyeccion entera (38.000 abiertas, 10,8-11,7 s) EN la request y
    los demas esperaban su evento. La huella count/max/sum(id) de la
    proyeccion cambia con cualquier alta/ack (churn constante de los
    workers), asi que tampoco habia reutilizacion entre TTLs: 15
    peticiones lentas en 28 min pese a singleflight+huella.

    Semantica declarada ahora:
    - Fresco 120 s (2x el sondeo): se sirve de memoria.
    - Vencido con copia: se sirve la copia AL INSTANTE y un unico hilo
      de fondo refresca con su propia sesion; ninguna request en
      caliente espera al triaje. La campana puede ir por detras de la
      bandeja (exacta al abrir, huella) como mucho TTL+refresco.
    - Frio sin copia (arranque): singleflight bloqueante, una vez.
    - invalidate() (accion del usuario) no borra: marca vencida y el
      siguiente sondeo sirve la copia mientras refresca en fondo; el
      badge converge al terminar el refresco, sin 11 s en request.
      Una generacion por clave impide que un refresco anterior a la
      accion marque fresco un conteo previo a ella.
    - Fallo de refresco: se conserva la copia y se reintenta tras
      ``retry_s``; nunca se sirve un cero inventado ni se envenena.
    """

    def __init__(self, ttl_s: float = 120.0, clock=time.monotonic,
                 retry_s: float = 30.0, spawn=None) -> None:
        self._ttl_s = ttl_s
        self._clock = clock
        self._retry_s = retry_s
        self._spawn = spawn or self._spawn_thread
        self._lock = threading.Lock()
        self._entries: dict = {}
        self._inflight: dict = {}
        self._retry_after: dict = {}
        self._generations: dict = {}

    @staticmethod
    def _spawn_thread(target) -> None:
        threading.Thread(
            target=target, daemon=True, name="alerts-open-count-refresh",
        ).start()

    def _store(self, key, value, generation) -> None:
        with self._lock:
            if len(self._entries) > 64 and key not in self._entries:
                self._entries.clear()
            # Si hubo invalidate() durante el calculo, el valor puede ser
            # previo a la accion: se guarda pero ya vencido, para que el
            # siguiente sondeo dispare otro refresco en fondo.
            fresh_until = (
                self._clock() + self._ttl_s
                if self._generations.get(key, 0) == generation
                else self._clock()
            )
            self._entries[key] = (fresh_until, value)
            self._retry_after.pop(key, None)

    def _refresh_in_background(self, key, event, generation, refresh) -> None:
        started = time.monotonic()
        try:
            value = refresh()
        except BaseException:
            logger.warning("open-count refresh failed; serving stale", exc_info=True)
            with self._lock:
                self._retry_after[key] = self._clock() + self._retry_s
        else:
            self._store(key, value, generation)
            logger.info(
                "open-count refreshed in %.2fs", time.monotonic() - started,
            )
        finally:
            with self._lock:
                if self._inflight.get(key) is event:
                    self._inflight.pop(key, None)
            event.set()

    def get_or_compute(self, key, compute, refresh=None):
        while True:
            pending_refresh = None
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None and entry[0] > self._clock():
                    return entry[1]
                event = self._inflight.get(key)
                if entry is not None:
                    # Stale-while-revalidate: servir ya, refrescar detras.
                    if event is None and self._clock() >= self._retry_after.get(key, 0.0):
                        event = threading.Event()
                        self._inflight[key] = event
                        generation = self._generations.get(key, 0)
                        pending_refresh = (event, generation)
                    stale = entry[1]
            if pending_refresh is not None:
                event, generation = pending_refresh
                # Fuera del lock: el hilo refresca y vuelve a tomarlo al
                # guardar; lanzarlo dentro lo bloquearia (o deadlock si
                # el spawn ejecutara en linea).
                try:
                    self._spawn(lambda: self._refresh_in_background(
                        key, event, generation, refresh or compute,
                    ))
                except BaseException:
                    logger.warning("open-count refresh spawn failed", exc_info=True)
                    with self._lock:
                        if self._inflight.get(key) is event:
                            self._inflight.pop(key, None)
                        self._retry_after[key] = self._clock() + self._retry_s
                    event.set()
            if entry is not None:
                return stale
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None:
                    continue
                event = self._inflight.get(key)
                if event is None:
                    event = threading.Event()
                    self._inflight[key] = event
                    generation = self._generations.get(key, 0)
                    leader = True
                else:
                    leader = False
            if not leader:
                event.wait()
                continue
            try:
                value = compute()
            except BaseException:
                with self._lock:
                    if self._inflight.get(key) is event:
                        self._inflight.pop(key, None)
                event.set()
                raise
            self._store(key, value, generation)
            with self._lock:
                if self._inflight.get(key) is event:
                    self._inflight.pop(key, None)
            event.set()
            return value

    def invalidate(self, key) -> None:
        with self._lock:
            self._generations[key] = self._generations.get(key, 0) + 1
            self._retry_after.pop(key, None)
            entry = self._entries.get(key)
            if entry is not None:
                self._entries[key] = (self._clock(), entry[1])


_OPEN_COUNT_CACHE = _SingleFlightTTLCache(ttl_s=120.0)


def _open_count_cache_key(db):
    """Clave de la campana: bind + tenant, como la proyección.

    Solo por tenant, una BD distinta con el mismo tenant heredaba el
    conteo fresco (120 s) de la anterior: en tests cada sesión efímera
    tiene su engine y el mismo «tenant-test», así que el segundo test
    leía el open=6 del primero con su BD vacía (21 fallos del gate
    2026-12-17). En producción hay un único engine, así que la clave
    no cambia el comportamiento; la invalidación usa esta misma clave.
    """
    return (db.get_bind(), db.info.get("tenant_id"))


@router.get("/open-count", response_model=OpenAlertsCountOut)
def open_alerts_count(db: Session = Depends(get_db)) -> OpenAlertsCountOut:
    """Abiertas por severidad efectiva antes de paginar la bandeja.

    Un hecho por empresa y documento; sin operativas internas ni copias
    resueltas. Los silencios caducados cuentan como abiertos. Mismo
    triaje que la bandeja (badge=lista), servido stale-while-revalidate:
    fresco 120 s, vencido se sirve la copia y se refresca en un hilo con
    sesion propia (ver _SingleFlightTTLCache); solo el primer sondeo en
    frio paga la proyeccion en la request.
    """

    def _count(session) -> OpenAlertsCountOut:
        now = datetime.now(UTC)
        statement = _visible_alerts(
            session, now, status="open", exclude_stale_noise=True)
        representatives, _, _ = _alert_projection(
            session, statement, now, cache_scope="open",
        )
        return _open_counts(representatives, now)

    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        # Sin tenant (dev/tests sin identidad) no se cachea: la clave
        # compartida mezclaria alcances distintos.
        return _count(db)

    key = _open_count_cache_key(db)

    def _refresh() -> OpenAlertsCountOut:
        # Sesion propia: la de la request muere al responder y una Session
        # no es thread-safe. El alcance de tenant viaja en info, igual que
        # lo pone get_db, asi que el triaje ve exactamente las mismas filas.
        with _alerts_refresh_session(key[0]) as session:
            session.info["tenant_id"] = tenant_id
            return _count(session)

    return _OPEN_COUNT_CACHE.get_or_compute(key, lambda: _count(db), refresh=_refresh)


@router.get("/inbox", response_model=AlertInboxPageOut)
def alert_inbox(
    limit: Annotated[int, Query(ge=1, le=100)] = 15,
    offset: Annotated[int, Query(ge=0)] = 0,
    priority_only: bool = True,
    q: Annotated[str | None, Query(max_length=20)] = None,
    db: Session = Depends(get_db),
) -> AlertInboxPageOut:
    """Bandeja de alertas con totales anteriores al corte y a la vista de prioridad.

    `q` busca por subcadena de ticker en toda la bandeja (mismo
    criterio que el buscador de reglas de la UI), antes de paginar:
    filtrar solo la página ya cargada escondía avisos del valor que
    vivían en otra página y el «sin coincidencias» era falso.
    """
    return _inbox_page(
        db, limit=limit, offset=offset, priority_only=priority_only, query=q,
    )


@router.get("", response_model=list[ResearchAlertOut])
def list_alerts(
    ticker: str | None = None,
    status: str | None = None,
    include_snoozed: bool = False,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[ResearchAlertOut]:
    # Se conserva el contrato de lista de Inicio y otros consumidores.
    return _inbox_page(
        db, limit=limit, ticker=ticker, status=status, include_snoozed=include_snoozed, sample=True,
    ).items


def _watch_alert_evidence(
    db: Session, alerts: list[ResearchAlert],
) -> dict[int, tuple[ThesisWatchEvent, ThesisWatchItem]]:
    """Solo una lectura para los hitos de la página, después del triaje."""
    selected = {row.id: row for row in alerts if row.alert_type == "thesis_watch"}
    if not selected:
        return {}
    rows = db.execute(
        select(ThesisWatchEvent, ThesisWatchItem)
        .join(ThesisWatchItem, ThesisWatchItem.id == ThesisWatchEvent.watch_item_id)
        .where(ThesisWatchEvent.alert_id.in_(selected.keys()))
    )
    result = {}
    for event, item in rows:
        if event.alert_id is None:
            continue
        alert = selected[event.alert_id]
        metadata = alert.metadata_ or {}
        if (
            event.tenant_id == item.tenant_id == alert.tenant_id
            and event.company_id == item.company_id == alert.company_id
            and metadata.get("watch_item_id", item.id) == item.id
            and metadata.get("evidence_identity", event.evidence_identity) == event.evidence_identity
            and metadata.get("quote", event.quote) == event.quote
            and metadata.get("state_before", event.state_before) == event.state_before
            and metadata.get("state_after", event.state_after) == event.state_after
        ):
            result[alert.id] = (event, item)
    return result


def _present_watch_alert(
    out: ResearchAlertOut, evidence: tuple[ThesisWatchEvent, ThesisWatchItem] | None,
) -> None:
    """Solo cambia el DTO. No tocar el aviso guardado, su triaje ni sus entregas."""
    label = ""
    quote = out.metadata.get("quote")
    reading = "unverified"
    details = []
    if evidence:
        event, item = evidence
        out.source_url = out.source_url or _safe_http_url(event.source_url)
        reading = watch_reading(item, event)
        if reading is None:
            return
        label, quote = item.label, event.quote
        if reading == "unchanged":
            details.append(f"Sin cambio de estado: {event.state_after}.")
        version = out.metadata.get("thesis_version")
        if type(version) is int and version > 0:
            details.append(f"Supuesto publicado (v{version}): «{item.source_quote}»")
        if event.observed_date:
            details.append(f"Fecha registrada: {event.observed_date.isoformat()}.")
    if reading == "unverified":
        details.insert(0, "No se puede verificar el cambio del hito.")
    out.metadata.update(watch_reading=reading, watch_label=label)
    qualifier = "Hito por revisar" if reading == "unverified" else "Hito sin cambio de estado"
    out.title = (f"{out.ticker}: " if out.ticker else "") + qualifier + (f" — {label}" if label else "")
    if isinstance(quote, str) and quote.strip():
        details.append(f"Cita: «{quote}»")
    position = out.metadata.get("position")
    if isinstance(position, dict) and position.get("label"):
        details.append(f"Posición: {position['label']}.")
    out.message = "\n".join(details)


def _inbox_insider_issuers(db, alerts):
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
    return insider_issuers


def _inbox_insider_identity(tenant_id, metadata, issuers):
    fingerprint = metadata.get("tx_fingerprint")
    if isinstance(fingerprint, str):
        issuer = issuers.get((tenant_id, fingerprint))
        if issuer is not None:
            return issuer
    ticker = metadata.get("issuer_ticker")
    return ((ticker.strip() or None) if isinstance(ticker, str) else None, None)


def _inbox_page(
    db, *, limit, offset=0, priority_only=False, ticker=None, status=None,
    include_snoozed=False, sample=False, query=None,
):
    _t0 = time.monotonic()
    now = datetime.now(UTC)
    # La vista «por revisar» (la que carga /alerts y la que debe cuadrar
    # con la campana) solo proyecta abiertas —el mismo conjunto que
    # /open-count—. Antes triaba también reconocidas, silenciadas y
    # resueltas de todo el historial solo para afirmar un total de
    # historial que esa vista ni pinta (el botón dice «Ver historial»,
    # sin cifra): con miles de abiertas el total tardaba y los botones
    # de la bandeja quedaban deshabilitados esperándolo. El total exacto
    # del historial se calcula cuando se pide el historial
    # (priority_only=False); en prioridad, total = hechos abiertos.
    priority_projection = priority_only and not sample and status is None and not ticker
    statement = _visible_alerts(
        db, now, ticker, "open" if priority_projection else status, include_snoozed,
        # Solo la vista prioritaria prefiltrada: el historial
        # (priority_only=False) sigue enseñando lo caducado con su marca.
        exclude_stale_noise=priority_projection,
    )
    projection_meta = {"as_of": now, "stale": False}
    if sample:
        representatives, by_id, companies, news_events = _alert_sample(db, statement, now, limit)
    else:
        tenant_id = db.info.get("tenant_id")
        if not priority_only and ticker is None and status is None and tenant_id is not None:
            representatives, companies, news_events = _compute_alert_projection(
                db, statement, now, history_key=(db.get_bind(), tenant_id, include_snoozed),
            )
        else:
            representatives, companies, news_events, projection_meta = _alert_projection_meta(
                db, statement, now,
                cache_scope="open" if priority_projection else None,
            )
    open_count = _open_counts(representatives, now)
    total = open_count.open if priority_projection else len(representatives)
    # Búsqueda en servidor sobre los representantes ya triados de toda
    # la bandeja: la proyección (y su caché) no cambia, solo el
    # conjunto que se ordena y pagina. Un aviso sin ticker no coincide
    # con ninguna búsqueda por ticker, igual que en la UI.
    needle = query.strip().upper() if isinstance(query, str) else ""
    pool = representatives
    filtered_total = None
    if needle:
        orphan_ids = [
            row.id for row in representatives
            if row.company_id is None and not row.ticker
            and row.alert_type.startswith("insider_")
        ]
        orphan_tickers = {}
        for start in range(0, len(orphan_ids), 500):
            identity_rows = db.execute(statement.with_only_columns(
                ResearchAlert.id, ResearchAlert.tenant_id, ResearchAlert.alert_type,
                ResearchAlert.metadata_,
            ).where(ResearchAlert.id.in_(orphan_ids[start:start + 500]))).all()
            issuers = _inbox_insider_issuers(db, identity_rows)
            orphan_tickers.update(
                (row.id, _inbox_insider_identity(row.tenant_id, row.metadata_ or {}, issuers)[0])
                for row in identity_rows
            )
        pool = [
            row for row in representatives
            if (symbol := (row.ticker or orphan_tickers.get(row.id)))
            and needle in symbol.strip().upper()
        ]
        filtered_total = (
            sum(
                1 for row in pool
                if is_open(row, now)
                and row.effective_severity in ("critical", "high")
            )
            if priority_only else len(pool)
        )
    # Cero pendientes termina la revisión; el historial requiere una petición
    # explícita. No ordenar ni hidratar sus filas al agotarse la prioridad.
    if filtered_total is not None:
        size = filtered_total
    else:
        size = open_count.critical + open_count.high if priority_only else total
    weights = _portfolio_weights(db) if size else {}
    ordered = _ordered_inbox(pool, now, ticker, weights) if size else []
    if offset >= size:
        offset = ((size - 1) // limit) * limit if size else 0
    # Totales y filas de la MISMA lectura: la proyeccion puede ser la copia
    # SWR fechada (as_of/stale) mientras la hidratacion lee la BD viva. Si
    # un representante ya se resolvio/reconocio/silencio tras la copia, su
    # fila no hidrata y la pagina llegaba corta frente a su total: el
    # cliente rechazaba la bandeja entera («Missing alert inbox page») y
    # los contadores no cuadraban (67 frente a 68). Se rellena la pagina
    # con los siguientes representantes de la ventana ordenada y los
    # totales se descuentan de los desaparecidos descubiertos, para que
    # pagina, total, campana y total filtrado cuadren entre si.
    selected_rows = []
    missing_rows = {}
    if sample:
        selected_rows = ordered[offset:size][:limit]
    else:
        by_id = {}
        visible_order = ordered[:size]
        while True:
            selected_rows = []
            cursor = offset
            while len(selected_rows) < limit and cursor < len(visible_order):
                chunk = visible_order[cursor:cursor + (limit - len(selected_rows))]
                cursor += len(chunk)
                unread_ids = [row.id for row in chunk if row.id not in by_id]
                if unread_ids:
                    selected = db.scalars(
                        statement.where(ResearchAlert.id.in_(unread_ids))
                    ).all()
                    by_id.update((alert.id, alert) for alert in selected)
                for row in chunk:
                    if row.id in by_id:
                        selected_rows.append(row)
                    else:
                        missing_rows[row.id] = row
            remaining = size - len(missing_rows)
            if offset == 0 or offset < remaining:
                break
            # If a stale tail disappeared, its offset is no longer valid.
            # Move strictly backwards to the last page of the same ordered
            # view, reusing hydrated rows and counting each missing id once.
            offset = ((remaining - 1) // limit) * limit if remaining else 0
            visible_order = [row for row in visible_order if row.id not in missing_rows]
        if selected_rows:
            companies, news_events, _rules = _alert_relations(
                db, [by_id[row.id] for row in selected_rows], companies, news_events,
            )
        if missing_rows:
            for row in missing_rows.values():
                if is_open(row, now) and not row.stale_noise:
                    open_count.open = max(0, open_count.open - 1)
                    severity = row.effective_severity
                    if severity in SEVERITIES:
                        setattr(
                            open_count, severity,
                            max(0, getattr(open_count, severity) - 1),
                        )
            total = (
                open_count.open if priority_projection
                else max(open_count.open, total - len(missing_rows))
            )
            if filtered_total is not None:
                filtered_total = max(0, filtered_total - len(missing_rows))
    triage_by_id = {row.id: row for row in selected_rows}
    alerts = [by_id[row.id] for row in selected_rows if row.id in by_id]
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
    insider_issuers = _inbox_insider_issuers(db, alerts)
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
    watch_evidence = _watch_alert_evidence(db, alerts)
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
            if triage_row.stale_noise:
                # Fuera del conteo abierto: la UI no debe descontarlo otra
                # vez al reconocer/descartar desde el historial.
                out.metadata["stale_noise"] = True
            # Peso en posiciones que ordenó la bandeja: la UI lo declara
            # en la cabecera del grupo; sin posición no se pinta nada.
            if alert.company_id in weights:
                out.metadata["portfolio_weight_pct"] = weights[alert.company_id]
            if alert.severity != triage_row.effective_severity:
                out.metadata["severity_original"] = alert.severity
            if triage_row.impact_direction:
                # La vista espeja el techo por dirección en copias
                # guardadas; sin declararla pintaría la severidad vieja.
                out.metadata["impact_direction"] = triage_row.impact_direction
            if triage_row.implausible:
                # Extremo fuera de la banda 0,2x-5x: se declara, no se
                # presenta como oportunidad (ver alert_triage).
                out.metadata["plausibility"] = "valor_no_plausible"
        channels = list(dict.fromkeys(
            [c for c in (alert.channels or []) if isinstance(c, str) and c]
            + [c for c in merged_deliveries if isinstance(c, str) and c]
        ))
        out.channels = channels or ["in_app"]
        if company is None and alert.alert_type.startswith("insider_"):
            out.ticker, out.company_name = _inbox_insider_identity(
                alert.tenant_id, metadata, insider_issuers,
            )
        event = news_events.get(metadata.get("news_event_id"))
        out.source_url = _safe_http_url(metadata.get("source_url")) or (
            _safe_http_url(event.url) if event else None
        )
        out.event_headline, out.public_source_headline, out.event_form = _source_evidence(
            alert, event, out.source_url,
        )
        if event:
            source = (event.metadata_ or {}).get("date_source")
            if source in ("source", "gdelt_first_seen"):
                out.event_date = event.date
                out.event_date_source = source
        # Fuente declarada (nombre, no solo dominio): la del evento
        # enlazado o la que el productor dejó en metadata. Sin ninguna
        # no se inventa; la UI cae al dominio de source_url o lo dice.
        declared_source = (
            (event.source if event else None)
            or metadata.get("source") or metadata.get("source_name")
        )
        if isinstance(declared_source, str) and declared_source.strip():
            out.metadata["source_name"] = declared_source.strip()[:80]
        if alert.alert_type == "thesis_watch":
            _present_watch_alert(out, watch_evidence.get(alert.id))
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
    return AlertInboxPageOut(
        items=result, open_count=open_count, total=total,
        offset=offset, limit=limit, priority_only=priority_only,
        as_of=projection_meta["as_of"], stale=projection_meta["stale"],
        query=needle or None, filtered_total=filtered_total,
    )


@router.get("/backlog/summary")
def alert_backlog_summary(db: Session = Depends(get_db)) -> dict:
    """«Qué cambió y si requiere acción», en una sola lectura.

    Hechos abiertos y reconocidos deduplicados por severidad efectiva,
    cuántos exigen acción hoy, cuántos son archivables seguros en bloque
    y el desglose de reglas por origen (propias frente a automáticas).
    Sin canal externo: el resumen es en la app; ningún canal se inventa.
    """
    now = datetime.now(UTC)
    # Caché con alcance propio: la huella es por filas, no por SQL, y
    # compartir "open" con la campana invalidaría ambas copias. El
    # statement sale de _backlog_statement para que el refresco SWR en
    # fondo recalcule exactamente el mismo conjunto (ver
    # _PROJECTION_REFRESHABLE_SCOPES).
    statement = _backlog_statement(db, now)
    representatives, _, _ = _alert_projection(
        db, statement, now, cache_scope="backlog",
    )
    summary = backlog_summary(representatives, now)
    rules = db.scalars(select(AlertRule).where(AlertRule.active.is_(True))).all()
    counts = {"mine": 0, "automatic": 0, "unknown": 0}
    bulk_snoozed = 0
    for rule in rules:
        counts[_rule_origin(rule)] += 1
        marker = (rule.metadata_ or {}).get("bulk_snoozed_until")
        until = _rule_snoozed_until(rule)
        if isinstance(marker, str) and marker and until is not None and until > now:
            bulk_snoozed += 1
    summary["rules"] = {
        "total": len(rules),
        **counts,
        "automatic_bulk_snoozed": bulk_snoozed,
    }
    return summary


class ArchiveBacklogIn(BaseModel):
    # Por defecto solo cuenta: archivar exige pedirlo explícitamente.
    dry_run: bool = True
    # Máximo de filas archivadas por llamada (el escaneo avanza por
    # lotes hasta encontrarlas o agotar las viejas).
    limit: int = Field(default=5000, ge=1, le=20000)


@router.post("/backlog/archive")
def archive_alert_backlog(
    payload: ArchiveBacklogIn, db: Session = Depends(get_db)
) -> dict:
    """Poda del backlog sin perder críticas reales.

    Candidatas: abiertas/reconocidas de más de 30 días cuya severidad
    *efectiva* (triaje editorial) ya es baja/info y de familia
    informativa. Nunca crítica/alta efectiva, nunca cruces de precio
    ni invalidaciones de tesis (ver services/alert_backlog). Archivar
    pasa la fila a resuelta con motivo y fecha: queda en el historial,
    no se borra. ``dry_run`` (defecto) solo cuenta.
    """
    now = datetime.now(UTC)
    cutoff = now - ARCHIVE_MIN_AGE
    # Escaneo por lotes SIN mutar hasta recoger las candidatas: con un
    # solo ``limit`` sobre las más viejas, las filas conservadas (precio,
    # tesis, interna visible…) ocupaban siempre la ventana y las
    # candidatas posteriores nunca se alcanzaban; el backlog no drenaba
    # aunque se pulsara archivar cada día. ``limit`` acota cuántas se
    # archivan por llamada, no cuántas se miran.
    base = _visible_alerts(db, now).where(
        ResearchAlert.status.in_(ARCHIVE_STATUSES),
        func.coalesce(
            ResearchAlert.last_triggered_at, ResearchAlert.created_at
        ) <= cutoff,
    ).order_by(
        func.coalesce(
            ResearchAlert.last_triggered_at, ResearchAlert.created_at
        ),
        ResearchAlert.id,
    )
    scanned = 0
    candidates: list[ResearchAlert] = []
    batch_size = 1000
    while len(candidates) < payload.limit:
        alerts = db.scalars(
            base.offset(scanned).limit(batch_size)
        ).all()
        if not alerts:
            break
        scanned += len(alerts)
        companies, events, rules = _alert_relations(db, alerts)
        # _triage_rows descarta noticias ajenas: se casa por id, nunca
        # por posición, o una descartada desalineaba el resto del lote.
        by_id = {alert.id: alert for alert in alerts}
        for row in _triage_rows(alerts, companies, events, None, rules):
            alert = by_id[row.id]
            row.effective_severity = effective_severity(row, now)
            if is_archive_candidate(row, now):
                candidates.append(alert)
                if len(candidates) >= payload.limit:
                    break
        if len(alerts) < batch_size:
            break
    archived = 0
    if not payload.dry_run and candidates:
        for alert in candidates:
            alert.status = "resolved"
            alert.metadata_ = {
                **(alert.metadata_ or {}),
                "archived_at": now.isoformat(),
                "archive_reason": "backlog_baja_info_30d",
            }
            archived += 1
        db.commit()
        _OPEN_COUNT_CACHE.invalidate(_open_count_cache_key(db))
        # Archivar es resolver en bloque: sin reflejarlo en las copias,
        # la bandeja y el resumen seguían contando los archivados como
        # abiertos (y como candidatos a archivar) hasta el refresco.
        _projection_note_user_action(
            db, {alert.id for alert in candidates}, "resolve",
        )
    return {
        "dry_run": payload.dry_run,
        "scanned": scanned,
        "candidates": len(candidates),
        "archived": archived,
        "kept": scanned - len(candidates),
        "cutoff": cutoff.isoformat(),
        "min_age_days": ARCHIVE_MIN_AGE.days,
    }


@router.get("/{alert_id}/analysis", response_model=AlertAnalysisReadOut,
                    response_model_exclude_unset=True)
def get_alert_analysis(alert_id: int, db: Session = Depends(get_db)) -> dict:
    from app.services.alert_analysis_service import read_analysis

    try:
        return read_analysis(db, alert_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _same_fact_copy_ids(db: Session, alert: ResearchAlert) -> list[int]:
    """Ids de las copias aún accionables del mismo hecho que ``alert``.

    La bandeja enseña un representante por hecho (``alert_triage.triage``
    pliega las copias y declara ``grouped_count``), pero la acción solo
    transicionaba esa fila: la siguiente copia abierta se promovía a
    representante y el mismo aviso resurgía tras «Alerta descartada»
    (61 copias del mismo hecho en producción, 2026-12-15). Descartar,
    reconocer o silenciar el hecho debe cerrar todas sus copias, con la
    misma identidad (``dedup_keys``, cierre transitivo) que las plegó.
    """
    if alert.company_id is not None:
        company = db.get(Company, alert.company_id)
        identity = company_identity(company.ticker if company else None)
        if identity:
            # Dos filas Company del mismo ticker (SAN y SAN.MC) son la
            # misma empresa para dedup: sus copias también se cierran.
            pattern = (
                identity.replace("\\", "\\\\").replace("%", "\\%")
                .replace("_", "\\_") + "%"
            )
            company_ids = [
                company_id
                for company_id, ticker in db.execute(
                    select(Company.id, Company.ticker).where(
                        func.upper(Company.ticker).like(pattern, escape="\\")
                    )
                )
                if company_identity(ticker) == identity
            ]
            if alert.company_id not in company_ids:
                company_ids.append(alert.company_id)
        else:
            company_ids = [alert.company_id]
        scope = ResearchAlert.company_id.in_(company_ids)
    else:
        scope = ResearchAlert.company_id.is_(None)
    # Acotar el escaneo a la familia del hecho: fuera de ella ninguna
    # clave de dedup puede coincidir (ver alert_triage.dedup_keys).
    kind = func.lower(ResearchAlert.alert_type)
    target_kind = (alert.alert_type or "").lower()
    if _is_news_family(alert.alert_type):
        family = or_(kind.contains("news", autoescape=True),
                     kind == "thesis_invalidation")
    elif target_kind.startswith("insider"):
        family = kind.startswith("insider", autoescape=True)
    elif "filing" in target_kind or target_kind in ("new_filing", "earnings_release"):
        family = or_(kind.contains("filing", autoescape=True),
                     kind.in_(("new_filing", "earnings_release")))
    else:
        family = kind == target_kind
    candidates = db.execute(
        select(
            ResearchAlert.id, ResearchAlert.company_id, ResearchAlert.status,
            ResearchAlert.severity, ResearchAlert.alert_type,
            ResearchAlert.title, ResearchAlert.metadata_,
            ResearchAlert.snoozed_until, ResearchAlert.last_triggered_at,
            ResearchAlert.created_at,
        ).where(
            scope,
            family,
            ResearchAlert.status.in_(("open", "acknowledged", "snoozed")),
            ResearchAlert.alert_type.notin_(INTERNAL_ALERT_TYPES),
            or_(
                ResearchAlert.metadata_["audience"].as_string().is_(None),
                ResearchAlert.metadata_["audience"].as_string() != "internal_ops",
            ),
        )
    ).all()
    companies, events, rules = _alert_relations(db, candidates)
    keys_by_id: dict[int, set] = {}
    for candidate in candidates:
        row = _triage_row(
            candidate,
            companies.get(candidate.company_id),
            events.get((candidate.metadata_ or {}).get("news_event_id")),
            rules,
        )
        keys_by_id[candidate.id] = set(dedup_keys(row))
    if alert.id not in keys_by_id:
        # El representante ya estaba resuelto: sus claves salen de su
        # propia fila, y las copias abiertas del hecho se cierran igual.
        companies, events, rules = _alert_relations(db, [alert], companies, events, rules)
        row = _triage_row(
            alert,
            companies.get(alert.company_id),
            events.get((alert.metadata_ or {}).get("news_event_id")),
            rules,
        )
        keys_by_id[alert.id] = set(dedup_keys(row))
    # Cierre transitivo, como el union-find del triaje: compartir
    # cualquier clave con un miembro del hecho es ser el mismo hecho.
    matched = {alert.id}
    known_keys = set(keys_by_id[alert.id])
    pending = {cid: keys for cid, keys in keys_by_id.items() if cid != alert.id}
    grew = True
    while grew:
        grew = False
        for candidate_id, keys in list(pending.items()):
            if keys & known_keys:
                matched.add(candidate_id)
                known_keys |= keys
                del pending[candidate_id]
                grew = True
    return sorted(matched - {alert.id})


@router.post("/{alert_id}/action", response_model=ResearchAlertOut)
def action_alert(
    alert_id: int,
    payload: ResearchAlertAction,
    db: Session = Depends(get_db),
) -> ResearchAlert:
    alert = db.get(ResearchAlert, alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    # Las copias se localizan antes de transicionar: el representante
    # aún abierto forma parte del grupo que las define.
    copy_ids = (
        _same_fact_copy_ids(db, alert)
        if payload.action in ("acknowledge", "resolve", "snooze")
        else []
    )
    service = ReviewAlertService()
    try:
        service.transition_alert(
            alert,
            action=payload.action,
            actor=payload.actor,
            snoozed_until=payload.snoozed_until,
        )
        # El hecho entero sale de la bandeja, no solo su representante:
        # si no, la siguiente copia abierta resurge como el mismo aviso.
        for copy in db.scalars(
            select(ResearchAlert).where(ResearchAlert.id.in_(copy_ids))
        ) if copy_ids else []:
            service.transition_alert(
                copy,
                action=payload.action,
                actor=payload.actor,
                snoozed_until=payload.snoozed_until,
            )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()
    db.refresh(alert)
    _OPEN_COUNT_CACHE.invalidate(_open_count_cache_key(db))
    _projection_note_user_action(db, {alert_id, *copy_ids}, payload.action)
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
    "community_activity",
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
    # Una preferencia antigua no prueba un vínculo vigente. Al desvincular
    # se conservan las filas desactivadas, pero no se debe devolver su chat
    # ni atribuir su consentimiento a un destino recién vinculado.
    bound_chat_id = db.scalar(select(TelegramChatBinding.chat_id).where(
        TelegramChatBinding.tenant_id == tenant,
        TelegramChatBinding.user_id == user,
    ))
    active = set()
    if bound_chat_id:
        active = set(db.scalars(select(AlertSubscription.event_type).where(
            AlertSubscription.tenant_id == tenant,
            AlertSubscription.user_id == user,
            AlertSubscription.chat_id == bound_chat_id,
            AlertSubscription.enabled.is_(True),
        )))
    return [
        {"event_type": kind, "enabled": kind in active, "chat_id": bound_chat_id}
        for kind in EVENT_TYPES
    ]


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
