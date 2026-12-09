"""Resumen narrativo de cada veredicto del Strategy Lab al RAG (PR-C).

El cerebro lee los veredictos de la tabla (PR-B); el RAG cubre las
preguntas ABIERTAS con cita. Mismo patrón que PR-I (ProPicks): se entrega
un .txt al inbox y se registra con el pipeline de ingesta existente; el
índice vectorial no se toca.

PUNTO DE LLAMADA (decisión documentada): ``record_lab_verdict`` hace flush
y deja el commit al llamador, y ``register_source`` COMMITE la sesión al
registrar la fuente. Por eso la exportación se engancha en el límite de
persistencia con commit (``persist_lab_verdict`` o
``record_lab_verdict(..., commit=True)``) DESPUÉS del commit de la fila,
siguiendo el mismo patrón hermano que ProPicks (PR-I).

Reglas:
- Texto narrativo en español con la fecha del run; si el run no tiene
  fecha se declara «N/D» y el ``as_of`` del documento usa el created_at
  de la fila (cuándo lo supimos, que es real).
- Veredicto traducido con el MISMO mapa que el cerebro; uno no reconocido
  no se traduce (se muestra el estado crudo, como hace el cerebro).
- DSR/pruebas ausentes = N/D; nunca un 0 inventado. Avisos del motor
  verbatim.
- ``rights="private_use"``: el veredicto es del tenant, no se comparte.
- Idempotente: misma fila -> mismo texto -> mismo sha256 -> dedupe.
- El hook NUNCA rompe al llamador: cualquier fallo queda en el log.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models.strategy_lab_verdict import StrategyLabVerdict
from app.services.brain_strategy_lab_tool import _VERDICT_ES

logger = logging.getLogger(__name__)


def render_verdict_summary(verdict: StrategyLabVerdict) -> str:
    """Texto narrativo del veredicto: determinista sobre la fila guardada."""
    day = verdict.as_of.strftime("%d/%m/%Y") if verdict.as_of is not None else "N/D"
    traducido = _VERDICT_ES.get(verdict.veredicto or "")
    lines = [
        f"Veredicto del Strategy Lab: {verdict.strategy_key} (run {verdict.run_key}).",
        "",
        f"Fecha del run: {day}.",
    ]
    if traducido is None:
        lines.append(f"El motor devolvió un estado no reconocido ({verdict.estado}); no se traduce.")
    else:
        dsr = f"{verdict.dsr:.2f}".replace(".", ",") if verdict.dsr is not None else "N/D"
        trials = f", {verdict.n_trials} pruebas" if verdict.n_trials is not None else ""
        lines.append(f"Veredicto guardado: {traducido}, DSR {dsr}{trials}.")
    if verdict.avisos:
        lines.append("")
        lines.append("Avisos del motor (verbatim):")
        lines.extend(f"- {a}" for a in verdict.avisos)
    lines.extend(
        [
            "",
            "Salida guardada del Laboratorio de Estrategias. Los umbrales del "
            "veredicto son constantes sin calibrar (declarado por el motor) y "
            "un veredicto favorable no prueba que la estrategia vaya a funcionar.",
        ]
    )
    return "\n".join(lines)


def export_verdict_summary(
    db: Session,
    verdict: StrategyLabVerdict,
    *,
    settings: Any = None,
    dispatch: Any = None,
) -> dict[str, Any]:
    """Escribe el resumen en el inbox y lo registra en el pipeline de ingesta.

    LLAMAR DESPUÉS del commit del veredicto (register_source commitea la
    sesión al registrar). Con el RAG desactivado no hace nada. Un fallo de
    despacho deja la fuente ``queued`` (reencolable); nunca lanza.
    """
    if settings is None:
        from app.core.config import get_settings

        settings = get_settings()
    if not settings.knowledge_rag_enabled:
        return {"status": "disabled"}

    from app.services.knowledge_rag.domain import DocType, SourceMetadata
    from app.services.knowledge_rag.ingest import register_source, resolve_inbox_path

    text = render_verdict_summary(verdict)
    relative = f"strategy-lab/verdict-{verdict.id}.txt"
    inbox = settings.knowledge_rag_inbox_dir
    (inbox / "strategy-lab").mkdir(parents=True, exist_ok=True)
    (inbox / relative).write_text(text, encoding="utf-8")
    path = resolve_inbox_path(inbox, relative, settings.knowledge_rag_max_file_mb)

    # Corpus dated exige as_of: si el run no tiene fecha, vale el created_at
    # de la fila (cuándo lo supimos); el texto declara la fecha del run N/D.
    as_of = (verdict.as_of or verdict.created_at).date()
    meta = SourceMetadata(
        title=f"Veredicto Strategy Lab {verdict.strategy_key} {as_of:%d/%m/%Y}",
        source_uri=f"app://strategy-lab/verdicts/{verdict.id}",
        language="es",
        doc_type=DocType.DATASET,
        rights="private_use",
        as_of=as_of,
    )
    result = register_source(db, path=path, relative_path=relative, meta=meta, tenant_id=verdict.tenant_id)
    if not result.created:
        return {"status": "deduplicated", "source_id": result.source.id}

    source_id = result.source.id
    if dispatch is None:

        def _default_dispatch(sid: int, *, tenant_id: int | None) -> None:
            from app.workers.knowledge_rag_actors import ingest_knowledge_source

            ingest_knowledge_source.send(sid, tenant_id=tenant_id, user_id=None)

        dispatch_fn = _default_dispatch
    else:
        dispatch_fn = dispatch

    try:
        dispatch_fn(source_id, tenant_id=verdict.tenant_id)
    except Exception:  # noqa: BLE001 - la cola caída no rompe al llamador
        logger.warning("strategy lab rag dispatch failed", exc_info=True)
        return {"status": "queued", "source_id": source_id, "dispatched": False}
    return {"status": "queued", "source_id": source_id, "dispatched": True}


def export_hook(db: Session, verdict: StrategyLabVerdict) -> None:
    """Hook de cierre: exporta y NUNCA rompe al llamador ni deja sesión sucia."""
    try:
        export_verdict_summary(db, verdict)
    except Exception:  # noqa: BLE001 - la exportación no puede romper un cierre
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("strategy lab rag export failed", exc_info=True)
