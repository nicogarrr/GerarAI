"""Pre-registro del Strategy Lab: congelar hipotesis, reglas, rejilla y huella de datos ANTES del backtest.

Reglas:
- La fila es inmutable (la ORM bloquea UPDATE y DELETE) y se identifica por un sha256 de su contenido
  canonico. Registrar lo mismo dos veces devuelve la fila existente (idempotente). Cambiar una regla es
  OTRA fila: la anterior queda como rastro. Limite declarado: la inmutabilidad es de APLICACION, no de base
  de datos: un UPDATE/DELETE por SQL directo o masivo (``query.update()``, ``delete()`` sin cargar la fila)
  no dispara los eventos de la ORM y no se bloquea.
- ``estado_prereg`` compara con el momento del RUN: solo cuenta un pre-registro creado ANTES (<=) del run,
  del mismo tenant y de la misma candidata. Sin el, el run es "exploratoria" y se etiqueta asi, visible.
- Los datos crecen cada dia: ``datos_nuevos`` indica si el panel del run llega mas alla de ``datos_hasta``.
  Las sesiones anteriores o iguales a ``datos_hasta`` YA las conocia quien registro; solo las posteriores
  son fuera de muestra de verdad. No se infiere nada mas que esa fecha.
- Un pre-registro tardio no reescribe veredictos ya guardados (su run_key no depende de el): un run hecho sin
  pre-registro sigue siendo exploratorio aunque luego se registre.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.strategy_lab_preregistration import StrategyLabPreregistration as Prereg

MIN_HIPOTESIS = 20
MAX_NOMBRE = 160
PREREGISTRADA = "preregistrada"
EXPLORATORIA = "exploratoria"
AVISO_EXPLORATORIA = "Sin pre-registro previo al run: resultado exploratorio, no confirmatorio."


class PreregInmutable(Exception):
    """Un pre-registro no se modifica ni se borra: se registra otro."""


@event.listens_for(Prereg, "before_update")
def _bloquear_update(*_: Any) -> None:
    raise PreregInmutable("un pre-registro es inmutable: registra otro")


@event.listens_for(Prereg, "before_delete")
def _bloquear_delete(*_: Any) -> None:
    raise PreregInmutable("un pre-registro es inmutable: no se borra")


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _sha(nombre: str, hipotesis: str, reglas: dict, grid: list, version: str, panel_huella: str) -> str:
    canon = json.dumps(
        {
            "nombre": nombre,
            "hipotesis": hipotesis,
            "reglas": reglas,
            "grid": grid,
            "version": version,
            "panel_huella": panel_huella,
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(("prereg_v1|" + canon).encode()).hexdigest()


def registrar(
    db: Session,
    tenant_id: int | None,
    panel: dict[str, Any],
    *,
    nombre: str,
    hipotesis: str,
    reglas: dict,
    version: str,
    grid: list | None = None,
) -> tuple[Prereg, bool]:
    """Congela (hipotesis, reglas, rejilla, huella de datos). ``version`` = version del motor del run.
    Devuelve (fila, creada)."""
    nombre = (nombre or "").strip()
    hipotesis = (hipotesis or "").strip()
    if not nombre or len(nombre) > MAX_NOMBRE:
        raise ValueError(f"nombre obligatorio (max {MAX_NOMBRE} caracteres)")
    if len(hipotesis) < MIN_HIPOTESIS:
        raise ValueError(f"la hipotesis necesita al menos {MIN_HIPOTESIS} caracteres: que esperas y por que")
    if not isinstance(reglas, dict) or not reglas:
        raise ValueError("las reglas deben ser un objeto no vacio")
    if panel.get("estado") != "ok":
        raise ValueError("sin datos suficientes no se congela una huella: datos_pendientes")
    grid = list(grid or [])
    sha = _sha(nombre, hipotesis, reglas, grid, version, panel["huella"])
    previa = db.scalar(select(Prereg).where(Prereg.tenant_id == tenant_id, Prereg.sha == sha))
    if previa is not None:
        return previa, False
    fila = Prereg(
        tenant_id=tenant_id,
        sha=sha,
        nombre=nombre,
        hipotesis=hipotesis,
        reglas=reglas,
        grid=grid,
        version=version,
        panel_huella=panel["huella"],
        datos_hasta=panel["fechas"][-1],
    )
    db.add(fila)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previa = db.scalar(select(Prereg).where(Prereg.tenant_id == tenant_id, Prereg.sha == sha))
        if previa is None:
            raise
        return previa, False
    return fila, True


def estado_prereg(
    db: Session, tenant_id: int | None, nombre: str, panel: dict[str, Any], run_at: datetime | None = None
) -> dict[str, Any]:
    """Etiqueta del run: ``preregistrada`` (con el sha mas antiguo previo al run) o ``exploratoria``."""
    momento = _utc(run_at or datetime.now(UTC))
    filas = db.scalars(
        select(Prereg)
        .where(Prereg.tenant_id == tenant_id, Prereg.nombre == nombre)
        .order_by(Prereg.created_at, Prereg.id)
    ).all()
    previas = [f for f in filas if _utc(f.created_at) <= momento]
    if not previas:
        return {"estado": EXPLORATORIA, "aviso": AVISO_EXPLORATORIA, "n_registros_posteriores": len(filas)}
    f = previas[0]
    return {
        "estado": PREREGISTRADA,
        "sha": f.sha,
        "registrada_en": _utc(f.created_at).isoformat(),
        "datos_hasta": f.datos_hasta.isoformat(),
        "version": f.version,
        "datos_nuevos": panel["fechas"][-1] > f.datos_hasta,
        "reglas_modificadas": len(previas) > 1,
        "n_registros_previos": len(previas),
    }
