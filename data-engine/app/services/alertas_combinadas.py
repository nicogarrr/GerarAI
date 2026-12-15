"""Alertas combinadas y cruce de medias: motor puro de evaluación.

Una alerta combinada dispara solo cuando se cumplen todas sus condiciones
(o alguna, según el modo) sobre datos ya traídos por el evaluador existente.
El cruce de medias detecta el paso de la media corta sobre la larga entre
las dos últimas sesiones; la igualdad no es cruce.

Encendido por defecto (2026-12-15, como ``alertas_combinadas_enabled`` en
config.py): solo ``0``/``false``/``off`` en ``ALERTAS_COMBINADAS_ENABLED``
lo apaga. Con el flag apagado el evaluador no debe consultar este motor.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

FLAG = "ALERTAS_COMBINADAS_ENABLED"
_OPERADORES = frozenset({">", "<", ">=", "<=", "==", "!="})


def enabled() -> bool:
    return os.environ.get(FLAG, "").strip().lower() not in ("0", "false", "off")


def _finito(valor: float, nombre: str) -> float:
    if isinstance(valor, bool) or not math.isfinite(valor):
        raise ValueError(f"{nombre} no finito: {valor!r}")
    return float(valor)


def media_movil(valores: list[float], ventana: int) -> float | None:
    """Media de las últimas ``ventana`` sesiones; ``None`` si no hay datos."""
    if ventana <= 0:
        raise ValueError("ventana debe ser positiva")
    if len(valores) < ventana:
        return None
    tramo = [_finito(v, "cierre") for v in valores[-ventana:]]
    return sum(tramo) / ventana


def cruce_medias(cierres: list[float], corta: int = 50, larga: int = 200) -> str | None:
    """``"alcista"``/``"bajista"`` si el cruce ocurrió en la última sesión.

    Exige ``larga + 1`` cierres (hoy y ayer con ambas medias). Sin datos
    suficientes devuelve ``None``, igual que si no hubo cruce: quien pinte
    debe distinguirlo por la longitud de la serie, no inventar señal.
    """
    if corta <= 0 or larga <= 0 or corta >= larga:
        raise ValueError("se requiere 0 < corta < larga")
    for cierre in cierres:
        if _finito(cierre, "cierre") <= 0:
            raise ValueError(f"cierre no positivo: {cierre!r}")
    if len(cierres) < larga + 1:
        return None
    corta_hoy = media_movil(cierres, corta)
    larga_hoy = media_movil(cierres, larga)
    corta_ayer = media_movil(cierres[:-1], corta)
    larga_ayer = media_movil(cierres[:-1], larga)
    assert corta_hoy is not None and larga_hoy is not None
    assert corta_ayer is not None and larga_ayer is not None
    if corta_ayer <= larga_ayer and corta_hoy > larga_hoy:
        return "alcista"
    if corta_ayer >= larga_ayer and corta_hoy < larga_hoy:
        return "bajista"
    return None


@dataclass(frozen=True)
class Condicion:
    campo: str
    operador: str
    umbral: float

    def __post_init__(self) -> None:
        if not self.campo.strip():
            raise ValueError("condición sin campo")
        if self.operador not in _OPERADORES:
            raise ValueError(f"operador no admitido: {self.operador!r}")
        _finito(self.umbral, "umbral")


def _cumple(valor: float, operador: str, umbral: float) -> bool:
    if operador == ">":
        return valor > umbral
    if operador == "<":
        return valor < umbral
    if operador == ">=":
        return valor >= umbral
    if operador == "<=":
        return valor <= umbral
    if operador == "==":
        return valor == umbral
    return valor != umbral


def evaluar_combinada(
    condiciones: list[Condicion],
    datos: dict[str, float | None],
    *,
    modo: str = "todas",
) -> dict:
    """Evalúa la combinación sin disparar nada: devuelve veredicto y detalle.

    Un campo ausente o ``None`` es «sin dato»: nunca cuenta como cumplido.
    En modo ``todas`` un sin-dato bloquea el disparo; en modo ``alguna``
    basta una condición cumplida con dato real. Sin condiciones no dispara.
    """
    if modo not in ("todas", "alguna"):
        raise ValueError(f"modo no admitido: {modo!r}")
    detalle = []
    for condicion in condiciones:
        valor = datos.get(condicion.campo)
        if valor is None or isinstance(valor, bool) or not math.isfinite(valor):
            detalle.append(
                {"campo": condicion.campo, "estado": "sin_dato", "valor": None}
            )
            continue
        detalle.append(
            {
                "campo": condicion.campo,
                "estado": "cumplida" if _cumple(valor, condicion.operador, condicion.umbral) else "no_cumplida",
                "valor": float(valor),
            }
        )
    if not condiciones:
        dispara = False
    elif modo == "todas":
        dispara = all(d["estado"] == "cumplida" for d in detalle)
    else:
        dispara = any(d["estado"] == "cumplida" for d in detalle)
    return {"dispara": dispara, "modo": modo, "detalle": detalle}
