"""Read-only home inbox: actual thesis changes with an unresolved review."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, NewsEvent, Position, ResearchReview, ThesisChange, WatchItem
from app.services.news_headline_translation import display_translation, original_headline

SEVERITY_CRITICAL_MIN = 9
SEVERITY_HIGH_MIN = 8
# Tope de filas leidas antes de agrupar por empresa (el LIMIT del SQL ya no
# acota el resultado: una empresa con cientos de cambios no debe tapar al resto).
# Limite conocido: `count` se calcula sobre las _COLLAPSE_SCAN_LIMIT filas mas
# recientes; con mas abiertos que eso queda subestimado (caso real medido: 605).
_COLLAPSE_SCAN_LIMIT = 2000


def severity_label(score: int | None, direction: str | None = None) -> str:
    """Severidad visible: la misma regla que la prioridad de la revisión.

    critical es >=9 SOLO con dirección negativa (una invalidación); un 9-10
    positivo o mixto es high, como en `ReviewAlertService._severity`. Antes
    la tarjeta de Inicio recalculaba la severidad sin la dirección y el mismo
    cambio se veía «critical» en Inicio y «high» en la bandeja de revisión y
    en el aviso (medido: score 9-10 positive/mixed/neutral).
    """
    value = score or 0
    if value >= SEVERITY_CRITICAL_MIN and direction == "negative":
        return "critical"
    if value >= SEVERITY_HIGH_MIN:
        return "high"
    return "medium"


def pending_thesis_changes(db: Session, limit: int = 100, *, per_company: bool = False) -> list[dict]:
    watched = select(WatchItem.symbol).where(*tenant_filters(db, WatchItem))
    held = select(Position.company_id).where(Position.quantity > 0, *tenant_filters(db, Position))
    # EXISTS keeps several open reviews of one change from duplicating the item.
    unresolved = select(ResearchReview.id).where(
        ResearchReview.thesis_change_id == ThesisChange.id,
        ResearchReview.company_id == ThesisChange.company_id,
        ResearchReview.status.in_(["open", "in_progress"]),
        *tenant_filters(db, ResearchReview),
    ).exists()
    rows = db.execute(
        select(ThesisChange, Company.ticker)
        .join(Company, Company.id == ThesisChange.company_id)
        .where(
            Company.ticker.in_(watched) | Company.id.in_(held),
            unresolved,
            *tenant_filters(db, ThesisChange),
        )
        .order_by(ThesisChange.created_at.desc(), ThesisChange.id.desc())
        .limit(_COLLAPSE_SCAN_LIMIT if per_company else max(1, min(limit, 100)))
    ).all()
    counts: dict[int | None, int] = {}
    if per_company:
        rows, counts = _one_per_company(rows, max(1, min(limit, 100)))
    events = _news_events_by_change(db, [change.id for change, _ in rows])
    return [{
        "id": change.id,
        "symbol": ticker,
        "summary": _summary_en_castellano(change, events.get(change.id)),
        "direction": change.impact_direction,
        "createdAt": change.created_at.isoformat(),
        "severity": severity_label(change.materiality_score, change.impact_direction),
        "score": int(change.materiality_score or 0),
        "count": counts.get(change.company_id, 1),
    } for change, ticker in rows]


def _news_events_by_change(db: Session, change_ids: list[int]) -> dict[int, NewsEvent]:
    """Evento de noticia origen de cada cambio, por el puente persistido.

    El ThesisChange no enlaza con su NewsEvent; la ResearchReview creada con
    él sí (mismo puente que company_changes_service._project_changes). Solo
    identidad atribuida, nunca similitud."""
    if not change_ids:
        return {}
    # Puente y evento en UNA pasada: antes eran dos consultas secuenciales
    # (review -> event_ids -> events), dos round-trips por request.
    review_rows = db.execute(
        select(ResearchReview.thesis_change_id, NewsEvent)
        .join(NewsEvent, NewsEvent.id == ResearchReview.news_event_id)
        .where(
            ResearchReview.thesis_change_id.in_(change_ids),
            ResearchReview.news_event_id.is_not(None),
            *tenant_filters(db, ResearchReview),
            *tenant_filters(db, NewsEvent),
        )
    ).all()
    events: dict[int, NewsEvent] = {}
    for change_id, event in review_rows:
        events.setdefault(change_id, event)
    return events


def _summary_en_castellano(change: ThesisChange, event: NewsEvent | None) -> str:
    """Summary con el titular en castellano cuando ya existe traducción.

    La plantilla del summary incrusta el titular original verbatim, a menudo
    en inglés («Noticia material que requiere revisión de la tesis: <titular
    EN>. …»), y la tarjeta de Inicio quedaba bilingüe mezclada. Si el evento
    origen tiene traducción cacheada válida y el titular original aparece
    verbatim en el summary, se sustituye por la traducción. Sin evento, sin
    traducción o sin coincidencia exacta el summary se devuelve tal cual:
    nunca se reescribe por similitud ni se traduce nada al vuelo (la caché la
    llena el carril de noticias con su presupuesto)."""
    if event is None:
        return change.summary
    translation = display_translation(event)
    if not isinstance(translation, dict):
        return change.summary
    text = translation.get("text")
    if not isinstance(text, str) or not text.strip():
        return change.summary
    original = original_headline(event).strip().rstrip(".")
    if original and original in change.summary:
        # Sin punto final: la plantilla ya pone «. » tras el titular.
        return change.summary.replace(original, text.strip().rstrip("."))
    return change.summary


def _one_per_company(rows, limit: int):
    """Un elemento por empresa: el cambio mas severo (a igualdad, el mas reciente).

    Devuelve (filas ordenadas por severidad y recencia, nº de cambios abiertos por
    empresa). Con 605 cambios de una sola empresa la bandeja dejaba de avisar de
    nada; ahora esa empresa es un elemento con contador."""
    best: dict[int | None, tuple] = {}
    counts: dict[int | None, int] = {}
    for row in rows:  # llegan ordenadas de mas reciente a mas antigua
        change = row[0]
        counts[change.company_id] = counts.get(change.company_id, 0) + 1
        current = best.get(change.company_id)
        if current is None or (change.materiality_score or 0) > (current[0].materiality_score or 0):
            best[change.company_id] = row
    ordered = sorted(
        best.values(),
        key=lambda r: (r[0].materiality_score or 0, r[0].created_at, r[0].id),
        reverse=True,
    )
    return ordered[:limit], counts
