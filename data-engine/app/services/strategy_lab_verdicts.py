"""Persistencia de veredictos del Strategy Lab (hook de cierre de run).

El Laboratorio calcula el veredicto en memoria (``deflated_sharpe``); esta
capa lo guarda en ``strategy_lab_verdicts`` al cerrar el run para que el
cerebro pueda leerlo después.

Reglas:
- Números no finitos (NaN/inf) o de tipo inesperado se guardan como NULL
  en bloque; nunca se materializa un 0 inventado. El ``raw`` conserva la
  salida verbatim del motor.
- Los avisos del motor (umbrales sin calibrar, independencia de pruebas,
  «no prueba que vaya a funcionar») se guardan verbatim en ``avisos``.
- Idempotente por ``dedupe_key`` = sha256(tenant | run_key): regrabar el
  mismo run devuelve la fila existente sin duplicar.
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.strategy_lab_verdict import StrategyLabVerdict

_VEREDICTOS = {
    "sin_senal_de_overfitting_detectada",
    "dudoso",
    "probablemente_ajustado_al_pasado",
    "no_calculable",
    "referencia",
}


def _finite_or_none(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _dedupe_key(tenant_id: int | None, run_key: str) -> str:
    return hashlib.sha256(f"{tenant_id}|{run_key}".encode()).hexdigest()


def record_lab_verdict(
    db: Session,
    tenant_id: int | None,
    *,
    run_key: str,
    strategy_key: str,
    result: dict,
    as_of: datetime | None = None,
    commit: bool = False,
) -> tuple[StrategyLabVerdict, bool]:
    """Guarda el veredicto de un run. Devuelve (fila, creada).

    ``result`` es la salida de ``deflated_sharpe`` (o equivalente); los
    campos ausentes se guardan como NULL declarado. Un ``run_key`` ya
    guardado devuelve la fila existente con ``creada=False``. Con
    ``commit=True`` confirma la fila y dispara ``export_hook(db, row)`` al
    cierre (misma convención hermana que ProPicks PR-I).
    """
    if not isinstance(run_key, str) or not run_key.strip():
        raise ValueError("run_key es obligatorio")
    if not isinstance(strategy_key, str) or not strategy_key.strip():
        raise ValueError("strategy_key es obligatorio")
    if not isinstance(result, dict):
        raise ValueError("result debe ser el dict del motor de overfitting")
    run_key = run_key.strip()
    strategy_key = strategy_key.strip()
    key = _dedupe_key(tenant_id, run_key)
    existing = db.scalar(
        select(StrategyLabVerdict).where(
            StrategyLabVerdict.tenant_id == tenant_id,
            StrategyLabVerdict.dedupe_key == key,
        )
    )
    if existing is not None:
        return existing, False

    veredicto = result.get("veredicto")
    if not isinstance(veredicto, str) or veredicto not in _VEREDICTOS:
        veredicto = None
    estado = result.get("estado")
    if not isinstance(estado, str) or not estado.strip():
        estado = "no_declarado"
    avisos = result.get("avisos")
    if not isinstance(avisos, list):
        avisos = []

    row = StrategyLabVerdict(
        run_key=run_key,
        strategy_key=strategy_key,
        as_of=as_of,
        n_trials=_int_or_none(result.get("n_trials")),
        n_obs=_int_or_none(result.get("n_obs")),
        sr_periodo=_finite_or_none(result.get("sr_periodo")),
        sr0_periodo=_finite_or_none(result.get("sr0_periodo")),
        dsr=_finite_or_none(result.get("dsr")),
        veredicto=veredicto,
        estado=estado.strip(),
        avisos=[str(a) for a in avisos],
        raw=result,
        dedupe_key=key,
    )
    if tenant_id is not None:
        row.tenant_id = tenant_id
    db.add(row)
    db.flush()
    if commit:
        db.commit()
        db.refresh(row)
        from app.services.strategy_lab_rag_export import export_hook

        export_hook(db, row)
    return row, True


def persist_lab_verdict(
    db: Session,
    tenant_id: int | None,
    *,
    run_key: str,
    strategy_key: str,
    result: dict,
    as_of: datetime | None = None,
) -> tuple[StrategyLabVerdict, bool]:
    """Cierre de run: persiste el veredicto con commit y lo exporta al RAG."""
    return record_lab_verdict(
        db,
        tenant_id,
        run_key=run_key,
        strategy_key=strategy_key,
        result=result,
        as_of=as_of,
        commit=True,
    )
