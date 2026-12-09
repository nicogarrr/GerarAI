"""Evaluacion final sobre el holdout con el libro guardado (PR 6b). 0 EUR, sin red.

Reglas:
- La fila del libro se reserva y confirma ANTES de evaluar: si la evaluacion falla, no se devuelve el
  intento (igual que ``HoldoutLedger``). Un worker concurrente con la misma huella choca con la
  restriccion unica y recibe ``HoldoutYaUsado``.
- Sin los 8 ETFs y DTB3 (``datos_pendientes``) no se reserva nada: no se gasta holdout sin datos.
- Limite declarado: con ``tenant_id`` NULL las unicas (tenant, huella) y (tenant, orden) no se aplican en
  Postgres (NULL no colisiona): la proteccion contra carrera solo funciona con tenant. Hoy todo corre con tenant.
- La huella incluye los datos, la candidata y el holdout: otros datos son otra evaluacion.
"""
from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.strategy_lab_holdout_entry import StrategyLabHoldoutEntry as Entry
from app.services.strategy_lab_candidatas import (
    benchmark_spy_vol10,
    hmp04_erc_filtro12m,
    hmp09_erc_filtro12m_vol10,
)
from app.services.strategy_lab_holdout_ledger import HoldoutLedger, HoldoutYaUsado
from app.services.strategy_lab_runner import cargar_panel
from app.services.strategy_lab_validation import HOLDOUT_SESSIONS

CANDIDATAS = {
    "hmp04_erc_filtro12m": hmp04_erc_filtro12m,
    "hmp09_erc_filtro12m_vol10": hmp09_erc_filtro12m_vol10,
    "benchmark_spy_vol10": benchmark_spy_vol10,
}


def _huella(panel_huella: str, nombre: str, holdout: int) -> str:
    return hashlib.sha256(f"holdout_v1|{panel_huella}|{nombre}|h={holdout}".encode()).hexdigest()


def _filas(db: Session, tenant_id: int | None) -> list[Entry]:
    return list(db.scalars(select(Entry).where(Entry.tenant_id == tenant_id).order_by(Entry.orden)))


def estado_libro(db: Session, tenant_id: int | None) -> dict[str, Any]:
    filas = _filas(db, tenant_id)
    return {"evaluaciones": len(filas),
            "entradas": [{"nombre": f.nombre, "orden": f.orden, "estado": f.estado} for f in filas]}


def evaluar_holdout_persistido(db: Session, tenant_id: int | None, nombre: str, *,
                               holdout: int = HOLDOUT_SESSIONS) -> dict[str, Any]:
    if nombre not in CANDIDATAS:
        raise ValueError(f"candidata desconocida: {nombre}")
    panel = cargar_panel(db)
    if panel["estado"] != "ok":
        return {"estado": panel["estado"], "faltan": panel["faltan"], "avisos": panel["avisos"]}
    huella = _huella(panel["huella"], nombre, holdout)
    previas = _filas(db, tenant_id)
    if any(f.huella == huella for f in previas):
        raise HoldoutYaUsado(f"la huella {huella} ya consumio su evaluacion sobre el holdout")
    ledger = HoldoutLedger.from_dict({"version": 1, "entradas": [
        {"huella": f.huella, "nombre": f.nombre, "orden": f.orden, "estado": f.estado} for f in previas]})
    fila = Entry(tenant_id=tenant_id, huella=huella, nombre=nombre, orden=len(previas) + 1,
                 estado="en_curso", resultado={})
    db.add(fila)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HoldoutYaUsado("otra evaluacion reservo el holdout al mismo tiempo") from exc
    res = ledger.evaluar(CANDIDATAS[nombre](), huella, panel["fechas"], panel["precios"], panel["tipos"],
                         holdout=holdout)
    fila.estado = str(res.get("estado"))
    fila.resultado = {k: v for k, v in res.items()}
    db.commit()
    return {**res, "huella": huella, "avisos": [*panel["avisos"], *res["avisos"]]}
