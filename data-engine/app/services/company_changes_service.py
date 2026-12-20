"""Que ha cambiado en una empresa desde la ultima visita del usuario.

Solo lee lo que ya esta guardado (documentos, hechos y cambios de tesis con su
``created_at``). No infiere nada: cuenta y lista. La fecha de "ultima visita"
la aporta el cliente (``since``); aqui no se guarda estado.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.source_urls import linkable_source_url
from app.core.tenancy import tenant_filters
from app.models import Document, FinancialFact, NewsEvent, ResearchReview, ThesisChange
from app.services.news_headline_translation import display_translation, original_headline
from app.services.thesis_change_identity import ChangeItem, group_change_items

MAX_ITEMS = 8

# «Desde tu ultima visita» solo lo reciente: una referencia de hace meses
# convertia el banner en un volcado historico (y un relleno antiguo
# ingerido ayer parecia novedad). Misma ventana que el frontend
# (visit-baseline) y que el decaimiento de alertas (>30 dias no es
# accionable).
RECENT_WINDOW = timedelta(days=30)

# Un hecho de un periodo terminado hace mas de dos anios que aparece por
# primera vez es relleno historico (backfill), no una novedad desde la
# ultima visita: ingerir hoy FY2019/FY2020 no lo convierte en dato nuevo.
# Excepciones: su filing se publico despues de ``since`` (reexpresion que el
# mercado conoce ahora, eje ``filed``) o ya existia ese metric+periodo antes
# y esto es una revision de una cifra conocida.
HISTORICAL_FACT_WINDOW = timedelta(days=730)

_PERIOD_FY = re.compile(r"^FY\s*(\d{4})$", re.IGNORECASE)
_PERIOD_Q = re.compile(r"^Q([1-4])\s*(\d{4})$", re.IGNORECASE)
_PERIOD_Q_STRICT = re.compile(r"Q[1-4]")

# Ventana del periodo anterior comparable: lo justo para el inmediatamente
# previo (un anio fiscal o hasta 4 trimestres), con holgura de calendario.
# FY se mide en dias sobre la fecha fin; Q en trimestres naturales.
_FY_GAP_MIN, _FY_GAP_MAX = 150, 550
_Q_GAP_MAX = 4


def _period_slot(period: str | None) -> tuple[str, int] | None:
    """(tipo, indice) comparable de un periodo.

    Formatos reales de produccion:
    - Ingesta SEC/XBRL: "<fecha fin>:FY" y "<fecha fin>:Qn" (money_flows.period_label).
      El indice sale de la fecha fin (anio*366+dia para FY; anio*4+trimestre
      natural para Q), nunca del n fiscal: el Q1 fiscal puede caer en cualquier
      trimestre natural, y lo que importa es la distancia temporal real.
    - sector_inputs / long_term_model: "FY2025" y "Q3 2026".

    Periodo que no se reconoce -> None: no se sabe a que distancia esta de otro.
    """
    text = (period or "").strip()
    if ":" in text:
        end, _, fp = text.rpartition(":")
        fp = fp.strip().upper()
        try:
            end_date = date.fromisoformat(end.strip())
        except ValueError:
            return None
        if fp == "FY":
            return "FY", end_date.year * 366 + end_date.timetuple().tm_yday
        if _PERIOD_Q_STRICT.fullmatch(fp):
            return "Q", end_date.year * 4 + (end_date.month - 1) // 3
        return None
    if m := _PERIOD_FY.match(text):
        return "FY", int(m.group(1)) * 366
    if m := _PERIOD_Q.match(text):
        return "Q", int(m.group(2)) * 4 + int(m.group(1)) - 1
    return None


def _previous_comparable(new_period: str, history: list[Any]) -> Any | None:
    """El periodo anterior comparable: mismo tipo y como mucho un anio antes.

    Antes se tomaba el ultimo dato guardado, fuese del periodo que fuese: si un
    relleno historico cargaba FY2013 despues, "desde tu ultima visita" comparaba
    FY2023 con FY2013. Ahora el anterior es el periodo inmediatamente previo
    (FY-1 o hasta 4 trimestres atras); si no existe, es dato nuevo (None), no
    un salto de decada.
    """
    new_slot = _period_slot(new_period)
    if new_slot is None:
        return None
    kind, idx = new_slot
    best: Any | None = None
    best_idx = -1
    for row in history:  # history viene del mas reciente al mas antiguo guardado
        slot = _period_slot(row.period)
        if slot is None or slot[0] != kind:
            continue
        gap = idx - slot[1]
        if kind == "FY":
            comparable = _FY_GAP_MIN <= gap <= _FY_GAP_MAX
        else:
            comparable = 1 <= gap <= _Q_GAP_MAX
        if comparable and slot[1] > best_idx:
            best, best_idx = row, slot[1]
    return best


def _period_end(period: str | None) -> date | None:
    """Fecha fin del periodo de un hecho, en los formatos reales de ingesta."""
    text = (period or "").strip()
    if ":" in text:
        end, _, _fp = text.rpartition(":")
        try:
            return date.fromisoformat(end.strip())
        except ValueError:
            return None
    if m := _PERIOD_FY.match(text):
        return date(int(m.group(1)), 12, 31)
    if m := _PERIOD_Q.match(text):
        quarter, year = int(m.group(1)), int(m.group(2))
        month = quarter * 3
        last_day = (31, 30, 30, 31)[quarter - 1]
        return date(year, month, last_day)
    return None


def _fact_is_new(
    metric: str,
    period: str | None,
    filed: date | datetime | None,
    since: datetime,
    existing_periods: set[tuple[str, str | None]],
) -> bool:
    """Novedad real desde ``since``, no relleno historico ingerido ahora."""
    if filed is not None:
        filed_day = filed.date() if isinstance(filed, datetime) else filed
        return filed_day > since.date()
    end = _period_end(period)
    if end is None or end >= since.date() - HISTORICAL_FACT_WINDOW:
        return True
    return (metric, period) in existing_periods


def _normalized(value: str | None) -> str:
    return " ".join(re.findall(r"\w+", (value or "").casefold()))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def changes_since(
    db: Session, company_id: int, since: datetime, now: datetime | None = None
) -> dict[str, Any]:
    since = _aware(since)
    now = _aware(now) if now is not None else datetime.now(UTC)
    # Solo recientes: ni referencia futura ni anterior a la ventana.
    since = min(max(since, now - RECENT_WINDOW), now)
    doc_rows = (
        db.execute(
            select(Document)
            .where(
                Document.company_id == company_id,
                Document.created_at > since,
                or_(Document.published_at.is_(None), Document.published_at > since),
                *tenant_filters(db, Document),
            )
            .order_by(Document.created_at.desc(), Document.id.desc())
        )
        .scalars()
        .all()
    )
    # El mismo documento ingerido dos veces (misma huella, URL o titular y
    # fecha) es un documento nuevo, no dos: el total cuenta lo que se pinta.
    docs: list[Document] = []
    seen_docs: set[str] = set()
    for doc in doc_rows:
        key = (
            f"checksum:{doc.checksum}"
            if doc.checksum
            else f"url:{doc.source_url.strip().casefold()}"
            if doc.source_url and doc.source_url.strip()
            else f"title:{_normalized(doc.title)}|{doc.published_at.date().isoformat() if doc.published_at else ''}"
        )
        if key in seen_docs:
            continue
        seen_docs.add(key)
        docs.append(doc)
    docs_total = len(docs)
    raw_facts = db.execute(
        select(
            FinancialFact.metric,
            FinancialFact.period,
            FinancialFact.value,
            FinancialFact.filed,
        )
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.created_at > since,
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.created_at.desc(), FinancialFact.id.desc())
    ).all()
    # Solo hace falta saber que periodos ya existian si algun candidato es
    # historico sin fecha de filing (revision frente a relleno).
    existing_periods: set[tuple[str, str | None]] = set()
    if any(
        row.filed is None
        and (_period_end(row.period) or since.date())
        < since.date() - HISTORICAL_FACT_WINDOW
        for row in raw_facts
    ):
        existing_periods = {
            (metric, period)
            for metric, period in db.execute(
                select(FinancialFact.metric, FinancialFact.period)
                .where(
                    FinancialFact.company_id == company_id,
                    FinancialFact.created_at <= since,
                    FinancialFact.metric.in_({row.metric for row in raw_facts}),
                    *tenant_filters(db, FinancialFact),
                )
                .distinct()
            ).all()
        }
    # Dedupe por cifra exacta: la misma metrica+periodo+valor llegada por
    # dos fuentes es un dato nuevo, no dos.
    seen_facts: set[tuple[str, str | None, str]] = set()
    counts: dict[str, int] = {}
    for row in raw_facts:
        if not _fact_is_new(row.metric, row.period, row.filed, since, existing_periods):
            continue
        key = (row.metric, row.period, str(row.value))
        if key in seen_facts:
            continue
        seen_facts.add(key)
        counts[row.metric] = counts.get(row.metric, 0) + 1
    facts_total = sum(counts.values())
    fact_rows = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:MAX_ITEMS]
    changes = (
        db.execute(
            select(ThesisChange)
            .where(
                ThesisChange.company_id == company_id,
                ThesisChange.created_at > since,
                *tenant_filters(db, ThesisChange),
            )
            .order_by(ThesisChange.created_at.desc(), ThesisChange.id.desc())
            # Margen para dedupe/agrupacion: el corte visible va despues.
            .limit(MAX_ITEMS * 4)
        )
        .scalars()
        .all()
    )
    return {
        "since": since.isoformat(),
        "documentos": {
            "total": docs_total,
            "items": [
                {
                    "titulo": d.title,
                    "tipo": d.source_type,
                    "url": linkable_source_url(d.source_url),
                    "fecha": d.published_at.date().isoformat() if d.published_at else None,
                }
                for d in docs[:MAX_ITEMS]
            ],
        },
        "hechos": {
            "total": facts_total,
            "por_metrica": [{"metric": metric, "n": n} for metric, n in fact_rows],
        },
        "cambios_tesis": _project_changes(db, changes, since),
        # «Qué ha cambiado» (idea Jera Value): valor anterior → nuevo por métrica, de los hechos ya guardados.
        "cambios_metricas": _metric_changes(db, company_id, since, [metric for metric, _n in fact_rows]),
    }


def _fact_value(fact: FinancialFact) -> dict[str, Any]:
    return {
        "valor": float(fact.value),
        "periodo": fact.period,
        "fecha": fact.created_at.isoformat() if fact.created_at else None,
    }


def _metric_changes(
    db: Session, company_id: int, since: datetime, metrics: list[str]
) -> list[dict[str, Any]]:
    """Por métrica: el último dato guardado después de ``since`` y el que había antes.

    Si antes existía el mismo periodo, ese es el anterior (una revisión); si no, el periodo inmediatamente
    anterior y comparable (mismo tipo, como mucho un año antes), nunca uno lejano. Sin dato previo, ``anterior`` es None (dato nuevo, no un cambio).
    """
    if not metrics:
        return []
    # Dos consultas en total (no 1+2 por metrica): una para los datos nuevos y
    # otra para el historico de solo esas metricas. El top-1 por metrica con
    # desempate por id se reproduce en Python sobre el mismo ORDER BY, asi la
    # salida es identica (medido: 40 metricas = 121 -> 2 consultas).
    order = (FinancialFact.created_at.desc(), FinancialFact.id.desc())
    new_rows = db.execute(
        select(
            FinancialFact.metric,
            FinancialFact.period,
            FinancialFact.value,
            FinancialFact.unit,
            FinancialFact.created_at,
            FinancialFact.source_type,
            FinancialFact.accession_number,
            FinancialFact.filed,
        )
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.metric.in_(metrics),
            FinancialFact.created_at > since,
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.metric, *order)
    ).all()
    candidates: dict[str, list[Any]] = {}
    for row in new_rows:
        candidates.setdefault(row.metric, []).append(row)
    if not candidates:
        return []
    old_rows = db.execute(
        select(
            FinancialFact.metric,
            FinancialFact.period,
            FinancialFact.value,
            FinancialFact.unit,
            FinancialFact.created_at,
        )
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.metric.in_(list(candidates)),
            FinancialFact.created_at <= since,
            *tenant_filters(db, FinancialFact),
        )
        .order_by(FinancialFact.metric, *order)
    ).all()
    history: dict[str, list[Any]] = {}
    for row in old_rows:
        history.setdefault(row.metric, []).append(row)
    existing_periods = {
        (row.metric, row.period) for row in old_rows
    }
    out: list[dict[str, Any]] = []
    for metric in metrics:
        hist = history.get(metric, [])
        # Top-1 entre las novedades reales: un relleno historico ingerido
        # despues no tapa el dato reciente de la misma metrica.
        new = next(
            (
                row
                for row in candidates.get(metric, [])
                if _fact_is_new(metric, row.period, row.filed, since, existing_periods)
            ),
            None,
        )
        if new is None:
            continue
        # Revision del mismo periodo si existe (primera en el orden); si no, el
        # periodo inmediatamente anterior y comparable, nunca uno lejano.
        old = next((r for r in hist if r.period == new.period), None) or _previous_comparable(
            new.period, hist
        )
        out.append(
            {
                "metric": metric,
                "unidad": new.unit,
                "anterior": _fact_value(old) if old is not None else None,
                "nuevo": _fact_value(new),
                "fuente": new.source_type,
                "accession": new.accession_number,
            }
        )
    return out


def _project_changes(
    db: Session, changes: list[ThesisChange], since: datetime
) -> list[dict[str, Any]]:
    """Proyección de presentación con identidad atribuida del evento origen.

    El ThesisChange no enlaza con su NewsEvent; la ResearchReview creada con
    él sí. Por ese puente se recuperan URL, titular original y traducción
    cacheada del evento y se agrupa el mismo cambio publicado en dos idiomas
    (QA ASTS 21-oct-2026: el par ES/EN de TradingView salía dos veces en
    «Desde tu última visita»). Solo identidad atribuida, nunca similitud;
    las fuentes absorbidas quedan en ``tambien_en`` con su URL revisable.
    Sin puente (cambios antiguos o sin evento) el cambio se muestra tal cual.
    """
    if not changes:
        return []
    review_rows = db.execute(
        select(ResearchReview.thesis_change_id, ResearchReview.news_event_id).where(
            ResearchReview.thesis_change_id.in_([c.id for c in changes]),
            ResearchReview.news_event_id.is_not(None),
            *tenant_filters(db, ResearchReview),
        )
    ).all()
    event_id_by_change: dict[int, int] = {}
    for change_id, event_id in review_rows:
        event_id_by_change.setdefault(change_id, event_id)
    event_ids = set(event_id_by_change.values())
    events = (
        {e.id: e for e in db.scalars(select(NewsEvent).where(NewsEvent.id.in_(event_ids))).all()}
        if event_ids
        else {}
    )
    items: list[ChangeItem] = []
    seen_changes: set[tuple[str, str, str]] = set()
    for orden, change in enumerate(changes):
        # Fila exacta repetida (misma fecha, direccion y resumen): una vez,
        # aunque no tenga puente a un evento que la agrupe.
        exact_key = (
            _aware(change.created_at).date().isoformat(),
            change.impact_direction or "",
            _normalized(change.summary),
        )
        if exact_key in seen_changes:
            continue
        seen_changes.add(exact_key)
        event = events.get(event_id_by_change.get(change.id))
        # Hecho antiguo ingerido ahora (relleno): no es un cambio reciente.
        if event is not None and _aware(event.date) <= since:
            continue
        translation = display_translation(event) if event is not None else None
        items.append(
            ChangeItem(
                resumen=change.summary,
                direccion=change.impact_direction,
                requiere_revision=bool(change.requires_review),
                fecha=_aware(change.created_at).date().isoformat(),
                orden=orden,
                news_event_id=event.id if event is not None else None,
                fuente_url=event.url if event is not None else None,
                fuente_nombre=event.source if event is not None else None,
                titular_original=original_headline(event) if event is not None else None,
                traduccion_titular=(
                    translation["text"]
                    if isinstance(translation, dict) and isinstance(translation.get("text"), str)
                    else None
                ),
            )
        )
    return [
        {
            "resumen": item.resumen,
            "direccion": item.direccion,
            "requiere_revision": item.requiere_revision,
            "fecha": item.fecha,
            "fuente_url": item.fuente_url,
            "fuente_nombre": item.fuente_nombre,
            "tambien_en": item.tambien_en or None,
        }
        for item in group_change_items(items)[:MAX_ITEMS]
    ]
