"""Informe SOLO LECTURA del seguimiento de catalizadores de las tesis publicadas.

``ThesisVersion.catalysts`` guarda eventos con fecha (``source``: calendario de
resultados, dividendos, anuncios IR, cadencias estimadas, catalizadores oficiales).
Nada los revisa tras vencer. Este informe clasifica cada item, sin LLM y sin
marcar nada como cumplido:

- ``sin_fecha`` / ``fecha_ilegible``: no hay fecha utilizable.
- ``futuro``: la fecha no ha llegado (``date >= hoy``).
- ``anuncio_oficial``: ``official_catalyst`` es un anuncio YA hecho (su fecha es la de
  publicacion), no un evento por cumplir: no puede "vencer".
- ``vencido_con_candidata``: la fecha pasó y hay un hecho publicado verificable en la
  ventana (informe periodico SEC o ``FinancialFact.filed`` para resultados; ``DividendRecord``
  para dividendos). Es una CANDIDATA con su cita, no una confirmacion.
- ``vencido_sin_evidencia``: la fecha pasó y no hay ningun hecho que citar.

No escribe nada. Documentos y hechos SEC son publicos (como en ``ThesisService._catalysts``).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, Document, FinancialFact, ThesisVersion
from app.models.entities import DividendRecord

RESULTS_SOURCES = frozenset({
    "earnings_calendar", "ir_announcement", "sec_filing_cadence",
    "financial_facts_filing_cadence", "earnings_cadence",
})
DIVIDEND_SOURCES = frozenset({"dividend_calendar", "dividend_cadence"})
ANNOUNCEMENT_SOURCES = frozenset({"official_catalyst"})

# Ventana alrededor de la fecha del item en la que un hecho publicado cuenta como candidata.
RESULTS_WINDOW_BEFORE = 3
RESULTS_WINDOW_AFTER = 14
DIVIDEND_WINDOW = 3
DIVIDEND_WINDOW_ESTIMATED = 7
FAR_FUTURE_DAYS = 800  # una fecha mas alla de ~2 anos se cuenta aparte: probable dato malo
PERIODIC_TITLES = ("10-Q", "10-K", "8-K", "20-F", "40-F", "6-K")
CLASSES = (
    "sin_fecha", "fecha_ilegible", "futuro", "anuncio_oficial",
    "vencido_con_candidata", "vencido_sin_evidencia",
)
SAMPLES_PER_CLASS = 5


def parse_item_date(raw: Any) -> tuple[date | None, str]:
    """(fecha, estado) con estado ``ok``, ``sin_fecha`` o ``fecha_ilegible``."""
    if raw is None or str(raw).strip() == "":
        return None, "sin_fecha"
    try:
        return date.fromisoformat(str(raw).strip()[:10]), "ok"
    except ValueError:
        return None, "fecha_ilegible"


def classify_item(item: Any, *, today: date, evidence: list[dict[str, Any]] | None = None) -> str:
    """Clase de un item; ``evidence`` son las candidatas ya halladas para su ventana."""
    if not isinstance(item, dict):
        return "sin_fecha"
    due, state = parse_item_date(item.get("date"))
    if due is None:
        return state
    if str(item.get("source") or "") in ANNOUNCEMENT_SOURCES:
        return "anuncio_oficial"
    if due >= today:
        return "futuro"
    return "vencido_con_candidata" if evidence else "vencido_sin_evidencia"


def _window(item: dict[str, Any], due: date) -> tuple[date, date]:
    source = str(item.get("source") or "")
    if source in DIVIDEND_SOURCES:
        span = DIVIDEND_WINDOW_ESTIMATED if item.get("estimated") else DIVIDEND_WINDOW
        return due - timedelta(days=span), due + timedelta(days=span)
    return due - timedelta(days=RESULTS_WINDOW_BEFORE), due + timedelta(days=RESULTS_WINDOW_AFTER)


def _company_evidence(db: Session, company_id: int, lo: date, hi: date) -> dict[str, list[dict[str, Any]]]:
    """Hechos publicados de la empresa entre ``lo`` y ``hi``: documentos/hechos SEC y dividendos."""
    docs = db.execute(
        select(Document.id, Document.title, Document.published_at, Document.source_url)
        .where(
            Document.company_id == company_id,
            Document.source_type == "SEC",
            Document.published_at.is_not(None),
            or_(*[Document.title.ilike(f"{prefix}%") for prefix in PERIODIC_TITLES]),
        )
        .execution_options(include_all_tenants=True)
    ).all()
    filed = db.scalars(
        select(FinancialFact.filed)
        .where(
            FinancialFact.company_id == company_id,
            FinancialFact.source_type == "SEC",
            FinancialFact.is_reported.is_(True),
            FinancialFact.filed.is_not(None),
            FinancialFact.filed >= lo,
            FinancialFact.filed <= hi,
        )
        .distinct()
        .execution_options(include_all_tenants=True)
    ).all()
    dividends = db.execute(
        select(DividendRecord.id, DividendRecord.ex_date, DividendRecord.amount)
        .where(
            DividendRecord.company_id == company_id,
            DividendRecord.ex_date >= lo,
            DividendRecord.ex_date <= hi,
            *tenant_filters(db, DividendRecord),
        )
    ).all()
    return {
        "documentos": [
            {"tipo": "documento_sec", "id": d.id, "titulo": (d.title or "")[:120],
             "fecha": d.published_at.date().isoformat(), "url": d.source_url}
            for d in docs if lo <= d.published_at.date() <= hi
        ],
        "hechos": [{"tipo": "financial_fact_filed", "fecha": f.isoformat()} for f in sorted(filed)],
        "dividendos": [
            {"tipo": "dividend_record", "id": r.id, "fecha": r.ex_date.isoformat(),
             "importe": str(r.amount) if r.amount is not None else None}
            for r in dividends
        ],
    }


def _candidates(item: dict[str, Any], due: date, pool: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    lo, hi = _window(item, due)
    if str(item.get("source") or "") in DIVIDEND_SOURCES:
        return [e for e in pool["dividendos"] if lo.isoformat() <= e["fecha"] <= hi.isoformat()]
    if str(item.get("source") or "") in RESULTS_SOURCES:
        return [e for e in [*pool["documentos"], *pool["hechos"]] if lo.isoformat() <= e["fecha"] <= hi.isoformat()]
    return []


def catalyst_followup_report(
    db: Session, *, today: date | None = None, status: str = "published"
) -> dict[str, Any]:
    """Solo lectura: clase de cada catalizador de las tesis ``status`` del tenant de la sesion."""
    today = today or date.today()
    versions = db.scalars(
        select(ThesisVersion).where(ThesisVersion.status == status, *tenant_filters(db, ThesisVersion))
        .order_by(ThesisVersion.id)
    ).all()
    tickers = dict(db.execute(
        select(Company.id, Company.ticker).where(Company.id.in_({v.company_id for v in versions}))
    ).all()) if versions else {}

    parsed: list[tuple[ThesisVersion, Any, date | None]] = []
    span: dict[int, list[date]] = defaultdict(list)
    with_items = 0
    for v in versions:
        items = v.catalysts if isinstance(v.catalysts, list) else []
        with_items += 1 if items else 0
        for item in items:
            due, _state = parse_item_date(item.get("date") if isinstance(item, dict) else None)
            parsed.append((v, item, due))
            if (due is not None and due < today and isinstance(item, dict)
                    and str(item.get("source") or "") not in ANNOUNCEMENT_SOURCES):
                lo, hi = _window(item, due)
                span[v.company_id] += [lo, hi]

    pools = {cid: _company_evidence(db, cid, min(ds), max(ds)) for cid, ds in span.items()}

    by_class = dict.fromkeys(CLASSES, 0)
    by_source: dict[str, dict[str, int]] = {}
    samples: dict[str, list[dict[str, Any]]] = {c: [] for c in CLASSES}
    unique: set[tuple[Any, ...]] = set()
    dates: list[date] = []
    far_future = 0
    for v, item, due in parsed:
        evidence = (_candidates(item, due, pools[v.company_id])
                    if isinstance(item, dict) and due is not None and due < today and v.company_id in pools else [])
        cls = classify_item(item, today=today, evidence=evidence)
        by_class[cls] += 1
        source = str(item.get("source") or "N/D") if isinstance(item, dict) else "N/D"
        by_source.setdefault(source, dict.fromkeys(CLASSES, 0))[cls] += 1
        if due is not None:
            dates.append(due)
            if (due - today).days > FAR_FUTURE_DAYS:
                far_future += 1
        unique.add((v.company_id, source, due))
        if len(samples[cls]) < SAMPLES_PER_CLASS:
            sample: dict[str, Any] = {
                "thesis_version_id": v.id, "ticker": tickers.get(v.company_id),
                "label": str(item.get("label") or "")[:140] if isinstance(item, dict) else None,
                "date": due.isoformat() if due else None, "source": source,
            }
            if evidence:
                sample["candidatas"] = evidence[:3]
            samples[cls].append(sample)

    return {
        "today": today.isoformat(),
        "status": status,
        "tesis": len(versions),
        "tesis_con_catalizadores": with_items,
        "items": len(parsed),
        "items_unicos_empresa_fuente_fecha": len(unique),
        "por_clase": by_class,
        "por_fuente": dict(sorted(by_source.items())),
        "fechas": {
            "min": min(dates).isoformat() if dates else None,
            "max": max(dates).isoformat() if dates else None,
            "a_mas_de_800_dias": far_future,
        },
        "ejemplos": samples,
        "nota": "vencido_con_candidata = hecho publicado citable en la ventana, NO confirmacion de cumplimiento",
    }
