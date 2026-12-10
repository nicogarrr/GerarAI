"""Integracion GraphRAG en el flujo de noticias / segundo orden (interno).

Costura entre ``analyze_second_order`` y el core tipado de recuperacion de
grafo (#7733, ``app.services.graph_retrieval_service``). No es una ruta ni
un origen de retrieval generico: el unico llamador previsto es el flujo de
segundo orden de noticias.

Contrato (coordinado con el carril del core):
- el core puede no estar fusionado aun: import perezoso y, si falta, el
  resultado es "degraded" (nunca se simula disponibilidad);
- los candidatos de grafo son SOLO descubrimiento: una arista peer/tema es
  una posibilidad, nunca un beneficiario confirmado ni evidencia direccional;
- las aristas "inferred" no son vinculos economicos confirmados; las
  "observed" vienen de fuentes curadas/manuales del core;
- "no_evidence" (grafo consultado, nada relacionado) es siempre distinto de
  "degraded" (core ausente, tenant sin verificar, grafo no sincronizado o
  error): el llamador puede decidir reintentar solo en "degraded";
- cada candidato conserva el path dirigido con source/date/confidence y
  evidence_status por arista, tal y como lo devuelve el core.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company

logger = logging.getLogger(__name__)

_LIMITATIONS = [
    "Relaciones de grafo (peer/tema): solo descubrimiento; no son beneficiarios confirmados ni evidencia direccional.",
    "Procedencia manual/curada = comparable seleccionado a mano, no una relacion economica observada.",
    "Procedencia automatica = relacion inferida; nunca un vinculo economico confirmado.",
    "Las aristas posteriores a la fecha de la noticia nunca respaldan claims sobre ella (corte as-of del core).",
]


def _load_core() -> Any | None:
    """Import perezoso del core #7733; None si aun no esta fusionado."""
    try:
        from app.services import graph_retrieval_service as core
    except ImportError:
        return None
    return core


def _degraded(note: str, *, news_event_id: int | None) -> dict[str, Any]:
    return {
        "status": "degraded",
        "news_event_id": news_event_id,
        "discovery_only": True,
        "candidates": [],
        "notes": [note],
        "limitations": _LIMITATIONS,
    }


def graph_candidates_for_event(db: Session, news_event_id: int | None) -> dict[str, Any]:
    """Candidatos de grafo para la noticia, con fallo seguro a "degraded".

    Nunca propaga excepciones al flujo de segundo orden: cualquier fallo del
    core se reporta como "degraded" con nota (tipo de excepcion, sin texto
    del downstream), manteniendo "no_evidence" como estado separado.
    """
    core = _load_core()
    if core is None:
        return _degraded(
            "graph retrieval core not available in this build",
            news_event_id=news_event_id,
        )
    try:
        result = core.second_order_graph_candidates(db, news_event_id=news_event_id)
    except core.GraphRetrievalError as exc:
        # Contrato del core: tenant sin verificar o evento desconocido.
        return _degraded(
            f"graph lookup rejected: {type(exc).__name__}",
            news_event_id=news_event_id,
        )
    except Exception as exc:  # noqa: BLE001 - el flujo de noticias nunca se rompe por el grafo
        logger.warning(
            "second-order graph lookup failed: %s", type(exc).__name__
        )
        return _degraded(
            f"graph lookup failed: {type(exc).__name__}",
            news_event_id=news_event_id,
        )
    result["discovery_only"] = True
    result["limitations"] = _LIMITATIONS
    _annotate_tickers(db, result)
    return result


def _annotate_tickers(db: Session, result: dict[str, Any]) -> None:
    """Anade ``ticker`` a cada candidato (una sola consulta, universo Company).

    El contrato del core devuelve company_id/label; el ticker se resuelve
    aqui para que el consumidor pueda enlazar. Un company_id sin fila queda
    sin ticker (el label sigue disponible); nunca se inventa.
    """
    candidates = result.get("candidates") or []
    ids = [c.get("company_id") for c in candidates if isinstance(c.get("company_id"), int)]
    if not ids:
        return
    tickers = dict(
        db.execute(select(Company.id, Company.ticker).where(Company.id.in_(ids))).all()
    )
    for candidate in candidates:
        ticker = tickers.get(candidate.get("company_id"))
        if isinstance(ticker, str) and ticker.strip():
            candidate["ticker"] = ticker.strip()
