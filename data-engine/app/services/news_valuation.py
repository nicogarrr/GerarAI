"""Pack de evidencia de noticias para la valoracion (W-G2).

La valoracion es determinista desde ``FinancialFact``; este modulo le
anade las noticias como ENTRADA de evidencia, sin tocar ningun numero:

- ``build_news_evidence_pack`` construye el pack: ultimas noticias de la
  empresa (primero del RAG de noticias si esta disponible, si no desde la
  BD), con titulo, fuente, URL, fecha y ``date_source`` por noticia, y
  recuentos deterministicos (materiales, negativas, que piden revision).
- ``attach_news_evidence`` lo cuelga en ``result["news_evidence"]`` y, si
  alguna noticia pide revision de tesis, marca
  ``result["trace"]["news_review_required"] = True``. Nada mas.
- Fail-closed: sin noticias el pack dice ``no_news``; si el RAG y la BD
  fallan dice ``unavailable``; en ambos casos la valoracion sigue intacta
  y el motivo queda registrado. No se inventa senal cuando no hay noticias:
  no hay ajuste de valor, de margen de seguridad ni de escenarios.

El pack lleva el aviso «No es asesoramiento financiero (Not financial
advice)»: las noticias son evidencia, no una recomendacion.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, NewsEvent
from app.services.news_rag import (
    NewsHit,
    decay_weight,
    has_verified_date,
    is_expired,
)

logger = logging.getLogger(__name__)

#: Umbral de materialidad que en news_service.py abre revision de tesis.
MATERIALITY_THRESHOLD = 7

DISCLAIMER = "No es asesoramiento financiero (Not financial advice): las noticias son evidencia para la valoración, no una recomendación."


def recent_company_news(
    db: Session,
    company_id: int,
    *,
    as_of: date | None = None,
    max_age_days: int = 90,
    limit: int = 20,
) -> list[NewsEvent]:
    """Ultimas noticias de la empresa en la ventana de TTL (BD)."""
    today = as_of or date.today()
    cutoff = datetime(today.year, today.month, today.day, tzinfo=UTC) - timedelta(days=max_age_days)
    stmt = (
        select(NewsEvent)
        .where(
            NewsEvent.company_id == company_id,
            NewsEvent.date >= cutoff,
            *tenant_filters(db, NewsEvent),
        )
        .order_by(NewsEvent.date.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def _item_from_event(event: NewsEvent, *, as_of: date, half_life_days: float) -> dict[str, Any]:
    from app.services.news_rag import date_source_of, embed_text_for

    published = event.date.date() if isinstance(event.date, datetime) else event.date
    verified = has_verified_date(event)
    age = (as_of - published).days if published else None
    return {
        "news_id": event.id,
        "title": event.title,
        "text": embed_text_for(event),
        "source": event.source,
        "url": event.url,
        "published_date": published.isoformat() if published else None,
        "date_source": date_source_of(event),
        # Peso de frescura solo con fecha verificada; sin ella, None honesto.
        "decay_weight": round(decay_weight(float(age), half_life_days), 4)
        if verified and age is not None and age >= 0
        else None,
        "score": None,
        "materiality_score": event.materiality_score,
        "impact_direction": event.impact_direction,
        "event_type": event.event_type,
        "requires_update": bool(event.requires_update),
        "affected_thesis": bool(event.affected_thesis),
    }


def _counts(items: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(items),
        "material": sum(1 for i in items if (i.get("materiality_score") or 0) >= MATERIALITY_THRESHOLD),
        "negative": sum(1 for i in items if str(i.get("impact_direction") or "").lower() == "negative"),
        "review_required": sum(1 for i in items if i.get("requires_update") or i.get("affected_thesis")),
    }


def build_news_evidence_pack(
    db: Session,
    company: Company,
    *,
    as_of: date | None = None,
    rag_search: Callable[[], list[NewsHit]] | None = None,
    top_k: int = 5,
    max_age_days: int = 90,
    half_life_days: float = 30.0,
) -> dict[str, Any]:
    """Pack de evidencia de noticias. Nunca lanza excepciones."""
    today = as_of or date.today()
    base: dict[str, Any] = {
        "as_of": today.isoformat(),
        "company_ticker": getattr(company, "ticker", None),
        "disclaimer": DISCLAIMER,
    }
    items: list[dict[str, Any]] = []
    source = "db"
    rag_status = "not_configured"
    try:
        if rag_search is not None:
            try:
                hits = rag_search()
                rag_status = "ok"
                items = [h.to_dict() for h in hits]
                if items:
                    source = "news_rag"
            except Exception:  # noqa: BLE001 - el RAG caido no rompe la valoracion
                rag_status = "unavailable"
                logger.warning(
                    "news_rag search failed company_id=%s", getattr(company, "id", None), exc_info=True
                )
        if not items:
            # Fallback a BD (o unica fuente si no hay RAG): la fuente de
            # verdad siempre esta disponible aunque Qdrant no lo este.
            events = recent_company_news(
                db, company.id, as_of=today, max_age_days=max_age_days, limit=top_k * 4
            )
            # En el pack de valoracion se muestran todas las recientes con
            # su date_source; el decay solo pesa si la fecha es verificada.
            items = [
                _item_from_event(e, as_of=today, half_life_days=half_life_days)
                for e in events
                if not is_expired(e.date, as_of=today, max_age_days=max_age_days)
            ][:top_k]
            source = "db"
    except Exception:  # noqa: BLE001 - sin BD tampoco se rompe la valoracion
        logger.warning("news evidence pack failed company_id=%s", getattr(company, "id", None), exc_info=True)
        return {
            **base,
            "status": "unavailable",
            "source": "unavailable",
            "rag_status": rag_status,
            "items": [],
            "counts": {"total": 0, "material": 0, "negative": 0, "review_required": 0},
            "review_required": False,
        }
    counts = _counts(items)
    return {
        **base,
        "status": "ok" if items else "no_news",
        "source": source if items else "none",
        "rag_status": rag_status,
        "items": items,
        "counts": counts,
        "review_required": counts["review_required"] > 0,
    }


def attach_news_evidence(result: dict[str, Any], pack: dict[str, Any]) -> dict[str, Any]:
    """Cuelga el pack en el resultado sin tocar ningun valor numerico."""
    result["news_evidence"] = pack
    if pack.get("review_required"):
        trace = result.get("trace")
        if not isinstance(trace, dict):
            trace = result["trace"] = {}
        trace["news_review_required"] = True
    return result


def build_and_attach_news_evidence(
    db: Session,
    company: Company,
    result: dict[str, Any],
    *,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Gancho completo para ``ValuationService``: construye y cuelga el pack.

    Con ``news_rag_enabled`` intenta el buscador RAG; sin el, o si Qdrant
    falla, el pack sale de la BD. Nunca lanza excepciones.
    """
    try:
        from app.core.config import get_settings

        settings = get_settings()
        rag_search = None
        if getattr(settings, "news_rag_enabled", False):
            try:
                from app.services.news_rag import (
                    _tenant_id_of,
                    make_news_embedder,
                    make_news_store,
                    make_rag_searcher,
                )

                store = make_news_store(settings)
                embedder = make_news_embedder(settings)
                rag_search = make_rag_searcher(
                    store,
                    embedder,
                    tenant_id=_tenant_id_of(db),
                    company=company,
                    max_age_days=int(getattr(settings, "news_rag_max_age_days", 90)),
                    half_life_days=float(getattr(settings, "news_rag_half_life_days", 30.0)),
                    top_k=int(getattr(settings, "news_rag_top_k", 5)),
                )
            except Exception:  # noqa: BLE001 - sin buscador RAG, pack desde BD
                logger.warning(
                    "news_rag searcher unavailable company_id=%s",
                    getattr(company, "id", None),
                    exc_info=True,
                )
                rag_search = None
        pack = build_news_evidence_pack(
            db,
            company,
            as_of=as_of,
            rag_search=rag_search,
            top_k=int(getattr(settings, "news_rag_top_k", 5)),
            max_age_days=int(getattr(settings, "news_rag_max_age_days", 90)),
            half_life_days=float(getattr(settings, "news_rag_half_life_days", 30.0)),
        )
        return attach_news_evidence(result, pack)
    except Exception:  # noqa: BLE001 - la evidencia nunca rompe la valoracion
        logger.warning(
            "news evidence attach failed company_id=%s", getattr(company, "id", None), exc_info=True
        )
        return attach_news_evidence(
            result,
            {
                "as_of": (as_of or date.today()).isoformat(),
                "company_ticker": getattr(company, "ticker", None),
                "disclaimer": DISCLAIMER,
                "status": "unavailable",
                "source": "unavailable",
                "rag_status": "unavailable",
                "items": [],
                "counts": {"total": 0, "material": 0, "negative": 0, "review_required": 0},
                "review_required": False,
            },
        )
