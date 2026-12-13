"""Resumen narrativo de cada run ProPicks al RAG de conocimiento (PR-I).

El cerebro responde «¿por qué salió X en ProPicks?» leyendo las tablas
(PR-H); el RAG cubre las preguntas ABIERTAS con cita. Para eso cada run
completado se exporta como documento de texto al pipeline de ingesta
existente (``register_source`` + actor ``ingest_knowledge_source``): esta
exportación no toca el índice vectorial, solo entrega un fichero al inbox
y lo registra como cualquier otra fuente.

Reglas:
- Texto narrativo, en español, con la fecha del run en el título y en el
  cuerpo: corpus ``dated`` (DocType.DATASET), nunca conocimiento atemporal.
- Cifras solo de las filas guardadas del run (mismos números que la
  respuesta del cerebro); nada se recalcula.
- ``rights="private_use"``: la salida del funnel es del tenant y no se
  comparte con otros.
- Idempotente: mismo run -> mismo texto -> mismo sha256 -> dedupe del
  pipeline (reexportar no duplica).
- El hook de cierre NUNCA rompe el funnel: cualquier fallo de exportación
  queda en el log y el run queda persistido igualmente.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company
from app.models.entities import ProPickCandidate, ProPickRun

logger = logging.getLogger(__name__)

_MAX_PICKS = 10


def render_run_summary(db: Session, run: ProPickRun) -> str:
    """Texto narrativo del run: determinista sobre las filas guardadas."""
    day = run.as_of.strftime("%d/%m/%Y")
    lines = [
        f"Resumen del run ProPicks del {day} (run #{run.id}).",
        "",
        f"Funnel {run.funnel_version} sobre {run.universe_size} valores: "
        f"{run.passed_count} pasan todos los filtros.",
        "",
    ]
    rows = db.execute(
        select(ProPickCandidate, Company)
        .join(Company, Company.id == ProPickCandidate.company_id)
        .where(
            ProPickCandidate.run_id == run.id,
            ProPickCandidate.passed.is_(True),
            ProPickCandidate.score.is_not(None),
        )
        .order_by(ProPickCandidate.rank.is_(None), ProPickCandidate.rank.asc())
        .limit(_MAX_PICKS)
    ).all()
    if rows:
        lines.append("Mejor puntuados (puesto, valor, score sobre 100):")
        for cand, comp in rows:
            rank = cand.rank if cand.rank is not None else "N/D"
            score = f"{float(cand.score):.1f}".replace(".", ",")
            lines.append(f"{rank}. {comp.ticker} ({comp.name}) - score {score}.")
    else:
        lines.append("Ningún valor pasó todos los filtros en este run.")
    lines.extend(
        [
            "",
            f"Salida guardada del funnel determinista de ProPicks a fecha {day}. "
            "No es una recomendación de compra.",
        ]
    )
    return "\n".join(lines)


def export_run_summary(
    db: Session,
    run: ProPickRun,
    *,
    settings: Any = None,
    dispatch: Any = None,
) -> dict[str, Any]:
    """Escribe el resumen en el inbox y lo registra en el pipeline de ingesta.

    Con el RAG desactivado no hace nada (``disabled``). Un fallo de
    despacho deja la fuente ``queued`` (reencolable) y se declara en el
    resultado; nunca lanza.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    if not settings.knowledge_rag_enabled:
        return {"status": "disabled"}

    from app.services.knowledge_rag.domain import DocType, SourceMetadata
    from app.services.knowledge_rag.ingest import register_source, resolve_inbox_path

    text = render_run_summary(db, run)
    relative = f"propicks/run-{run.id}.txt"
    inbox = settings.knowledge_rag_inbox_dir
    (inbox / "propicks").mkdir(parents=True, exist_ok=True)
    (inbox / relative).write_text(text, encoding="utf-8")
    path = resolve_inbox_path(inbox, relative, settings.knowledge_rag_max_file_mb)

    meta = SourceMetadata(
        title=f"Resumen run ProPicks {run.as_of:%d/%m/%Y}",
        source_uri=f"app://propicks/runs/{run.id}",
        language="es",
        doc_type=DocType.DATASET,
        rights="private_use",
        as_of=run.as_of.date(),
    )
    result = register_source(db, path=path, relative_path=relative, meta=meta, tenant_id=run.tenant_id)
    if not result.created:
        return {"status": "deduplicated", "source_id": result.source.id}

    source_id = result.source.id
    if dispatch is None:

        def _default_dispatch(sid: int, *, tenant_id: int | None) -> None:
            from app.workers.knowledge_rag_actors import ingest_knowledge_source

            ingest_knowledge_source.send(sid, tenant_id=tenant_id, user_id=None)

        dispatch = _default_dispatch

    try:
        dispatch(source_id, tenant_id=run.tenant_id)
    except Exception:  # noqa: BLE001 - la cola caída no rompe el run
        logger.warning("propicks rag dispatch failed", exc_info=True)
        return {"status": "queued", "source_id": source_id, "dispatched": False}
    return {"status": "queued", "source_id": source_id, "dispatched": True}


def export_hook(db: Session, run: ProPickRun) -> None:
    """Hook de cierre de run: exporta y NUNCA rompe el funnel."""
    try:
        export_run_summary(db, run)
    except Exception:  # noqa: BLE001 - la exportación no puede romper un run
        logger.warning("propicks rag export failed", exc_info=True)
