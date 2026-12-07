"""Revisión programada de tesis: caducidad por tiempo, no por eventos.

La tesis solo se revisaba cuando algo externo la tocaba (noticia material,
claim, regla de invalidación). Nada decía «esta tesis lleva meses sin
revisarse y han pasado resultados desde entonces». Este módulo es ese cálculo
determinista sobre fechas que ya existen:

- Ancla: ``created_at`` de la última ``ThesisVersion`` publicada o final de
  cada empresa. Publicar una versión nueva reinicia el reloj.
- Cadencia: 12 meses por defecto, 6 para empresas en fase temprana
  (``company_type`` en ``thesis_review_fast_company_types``). Decisión de
  producto en ``docs/REVISION_PROGRAMADA_TESIS.md``.
- Resultados sin revisar: ``EarningsDate`` del ticker con fecha posterior a
  la última revisión (y no futura). Un resultado publicado sin revisar sube
  la severidad a alta.
- Sin duplicados: una empresa con una revisión abierta (cualquier tipo) no
  genera elemento de caducidad; su revisión ya está en la bandeja y, si nace
  de un cambio, en «Requieren atención».

No crea alertas ni revisiones y no notifica nada (fase 2): es una fuente más
de «atención» en /inicio, junto a los cambios pendientes. Caducar no es
invalidar: la severidad nunca es ``critical`` y el texto lo dice.
"""
from __future__ import annotations

from datetime import UTC, datetime

from dateutil.relativedelta import relativedelta
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import tenant_filters
from app.models import (
    Company,
    EarningsDate,
    Position,
    ResearchReview,
    ThesisVersion,
    WatchItem,
)

# Solo una versión publicable marca la última revisión: un borrador (o una
# versión que no pasó la auditoría) nunca reinicia el reloj. Mismo conjunto
# que thesis_invalidation_rules.RULES_ALERT_STATUSES.
PUBLISHED_THESIS_STATUSES = frozenset({"final", "published"})
OPEN_REVIEW_STATUSES = ("open", "in_progress")

# Escala de ReviewAlertService._severity (8 = high, 5 = medium). La tarjeta
# de Inicio no usa «low» (suelo medium) y una revisión debida nunca es
# «critical»: caducar no es invalidar.
SEVERITY_SCORE = {"high": 8, "medium": 5}
_SEVERITY_RANK = {"critical": 3, "high": 2, "medium": 1, "low": 0}


def _as_aware(value: datetime) -> datetime:
    """Fechas de SQLite llegan sin zona; se escriben en UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def cadence_months_for(company_type: str | None, *, settings=None) -> int:
    """Meses entre revisiones programadas de una empresa.

    6 para empresas en fase temprana (sin ingresos: la tesis se mueve con
    cada hito y caduca antes), 12 para el resto. Configurable por entorno
    (``THESIS_REVIEW_CADENCE_MONTHS`` /
    ``THESIS_REVIEW_FAST_CADENCE_MONTHS`` /
    ``THESIS_REVIEW_FAST_COMPANY_TYPES``); ver
    ``docs/REVISION_PROGRAMADA_TESIS.md``.
    """
    settings = settings or get_settings()
    fast_types = {
        item.strip()
        for item in str(settings.thesis_review_fast_company_types or "").split(",")
        if item.strip()
    }
    if (company_type or "") in fast_types:
        return int(settings.thesis_review_fast_cadence_months)
    return int(settings.thesis_review_cadence_months)


def _full_months(start: datetime, end: datetime) -> int:
    delta = relativedelta(end, start)
    return delta.years * 12 + delta.months


def review_due_status(
    *,
    last_reviewed_at: datetime,
    now: datetime,
    cadence_months: int,
    earnings_since_review: int = 0,
) -> dict | None:
    """Regla pura de caducidad. ``None`` si la tesis aún no ha caducado.

    Severidad: alta si hay al menos un resultado publicado desde la última
    revisión sin revisar, o si la tesis lleva sin revisarse el doble de la
    cadencia; media si solo ha vencido el plazo.
    """
    last = _as_aware(last_reviewed_at)
    current = _as_aware(now)
    due_since = last + relativedelta(months=cadence_months)
    if current < due_since:
        return None
    severity = (
        "high"
        if earnings_since_review >= 1
        or current >= last + relativedelta(months=2 * cadence_months)
        else "medium"
    )
    return {
        "due_since": due_since,
        "severity": severity,
        "score": SEVERITY_SCORE[severity],
        "age_months": _full_months(last, current),
        "cadence_months": cadence_months,
        "earnings_since_review": earnings_since_review,
    }


def _summary(*, last_reviewed_at: datetime, status: dict) -> str:
    """Texto de la tarjeta: fecha, plazo vencido y resultados sin revisar.

    La última frase distingue el estado: una revisión debida no es una
    tesis invalidada.
    """
    reviewed = _as_aware(last_reviewed_at).strftime("%d/%m/%Y")
    age = status["age_months"]
    months = "mes" if age == 1 else "meses"
    text = (
        f"Tesis sin revisar desde el {reviewed}: han pasado {age} {months} "
        f"sin revisión (cadencia de {status['cadence_months']} meses)."
    )
    earnings = status["earnings_since_review"]
    if earnings == 1:
        text += " Desde entonces ha publicado 1 resultado sin revisar."
    elif earnings > 1:
        text += f" Desde entonces ha publicado {earnings} resultados sin revisar."
    text += " No es una invalidación: solo ha vencido el plazo de revisión programada."
    return text


def due_thesis_reviews(db: Session, *, now: datetime | None = None, limit: int = 100) -> list[dict]:
    """Tesis publicadas caducadas de empresas seguidas o en cartera.

    Un elemento por empresa (la última versión publicada), ordenado por
    severidad y, dentro de ella, por fecha de caducidad: la más vencida
    primero. Solo empresas seguidas o en cartera, como
    ``pending_thesis_changes``: con cientos de tesis publicadas, un umbral
    sin ámbito inundaría /inicio.
    """
    current = _as_aware(now or datetime.now(UTC))
    settings = get_settings()
    watched = select(WatchItem.symbol).where(*tenant_filters(db, WatchItem))
    held = select(Position.company_id).where(Position.quantity > 0, *tenant_filters(db, Position))
    companies = db.execute(
        select(Company)
        .where(
            Company.ticker.in_(watched) | Company.id.in_(held),
            Company.delisted_at.is_(None),
        )
        .order_by(Company.ticker)
    ).scalars().all()
    if not companies:
        return []
    by_id = {company.id: company for company in companies}
    tickers = {company.ticker for company in companies}

    # Última versión publicada por empresa (mayor versión; a igualdad, la más reciente).
    versions = db.execute(
        select(ThesisVersion)
        .where(
            ThesisVersion.company_id.in_(by_id),
            ThesisVersion.status.in_(PUBLISHED_THESIS_STATUSES),
            *tenant_filters(db, ThesisVersion),
        )
        .order_by(ThesisVersion.company_id, ThesisVersion.version.desc(), ThesisVersion.created_at.desc())
    ).scalars().all()
    latest: dict[int, ThesisVersion] = {}
    for version in versions:
        latest.setdefault(version.company_id, version)
    if not latest:
        return []

    # Empresas ya en revisión: su revisión está en la bandeja y no se duplica.
    under_review = {
        row[0]
        for row in db.execute(
            select(ResearchReview.company_id).where(
                ResearchReview.company_id.in_(by_id),
                ResearchReview.status.in_(OPEN_REVIEW_STATUSES),
                *tenant_filters(db, ResearchReview),
            )
        ).all()
    }

    # Resultados publicados desde la última revisión (EarningsDate es dato de
    # mercado global, sin tenant). Solo fechas pasadas: una fecha futura es
    # un resultado pendiente, no uno sin revisar.
    earnings_rows = db.execute(
        select(EarningsDate.ticker, EarningsDate.event_date).where(
            EarningsDate.ticker.in_(tickers),
            EarningsDate.event_date <= current.date(),
        )
    ).all()
    earnings_by_ticker: dict[str, list] = {}
    for ticker, event_date in earnings_rows:
        earnings_by_ticker.setdefault(ticker, []).append(event_date)

    items: list[dict] = []
    for company_id, version in latest.items():
        if company_id in under_review:
            continue
        company = by_id[company_id]
        last_reviewed = _as_aware(version.created_at)
        earnings = sum(
            1 for event_date in earnings_by_ticker.get(company.ticker, [])
            if event_date > last_reviewed.date()
        )
        status = review_due_status(
            last_reviewed_at=last_reviewed,
            now=current,
            cadence_months=cadence_months_for(company.company_type, settings=settings),
            earnings_since_review=earnings,
        )
        if status is None:
            continue
        items.append({
            # Sin ThesisChange: el id es el de la versión de tesis y la ficha
            # es /research/{symbol}?view=thesis (el frontend lo distingue por kind).
            "id": version.id,
            "symbol": company.ticker,
            "summary": _summary(last_reviewed_at=last_reviewed, status=status),
            "direction": "neutral",
            "createdAt": status["due_since"].isoformat(),
            "severity": status["severity"],
            "score": status["score"],
            "count": 1,
            "kind": "review_due",
            "thesisVersionId": version.id,
            "earningsSinceReview": earnings,
            "lastReviewedAt": last_reviewed.isoformat(),
        })
    # Severidad desc; dentro de ella, la más vencida (due_since menor) primero.
    items.sort(
        key=lambda item: (
            -_SEVERITY_RANK.get(item["severity"], 0),
            _as_aware(datetime.fromisoformat(item["createdAt"])),
        )
    )
    return items[: max(1, min(limit, 100))]


def merge_attention_items(
    change_items: list[dict], due_items: list[dict], *, limit: int = 100
) -> list[dict]:
    """Mezcla los cambios pendientes y las revisiones debidas en /inicio.

    Un elemento por empresa: si la empresa ya tiene un cambio pendiente
    (que implica revisión abierta), ese gana y la caducidad no se duplica.
    Orden: severidad y, dentro de ella, recencia — la misma convención que
    ``pending_thesis_changes(per_company=True)``.
    """
    seen = {item["symbol"] for item in change_items}
    merged = [*change_items, *(item for item in due_items if item["symbol"] not in seen)]
    merged.sort(
        key=lambda item: (
            _SEVERITY_RANK.get(item["severity"], 0),
            _as_aware(datetime.fromisoformat(item["createdAt"])),
            item["id"],
        ),
        reverse=True,
    )
    return merged[: max(1, min(limit, 100))]
