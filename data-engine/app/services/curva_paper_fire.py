"""Curva de paper trading y objetivos FIRE con bandas de rebalanceo.

Motores puros: la curva encadena rentabilidades diarias netas de flujos
externos (aportar dinero no es ganar dinero) y el bloque FIRE calcula el
número objetivo, el progreso, los años estimados y qué posiciones se salen
de su banda. Nada de esto emite órdenes: el rebalanceo es un cálculo con
importes sugeridos para que decida la persona.

Tras flags apagados: ``CURVA_PAPER_ENABLED`` y ``OBJETIVOS_FIRE_ENABLED``
(solo ``1``/``true``). Sin flag, ninguna superficie debe pintarlos.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import date

FLAG_CURVA = "CURVA_PAPER_ENABLED"
FLAG_FIRE = "OBJETIVOS_FIRE_ENABLED"


def _encendido(flag: str) -> bool:
    return os.environ.get(flag, "").strip().lower() in ("1", "true")


def curva_enabled() -> bool:
    return _encendido(FLAG_CURVA)


def fire_enabled() -> bool:
    return _encendido(FLAG_FIRE)


def _finito(valor: float, nombre: str) -> float:
    if isinstance(valor, bool) or not math.isfinite(valor):
        raise ValueError(f"{nombre} no finito: {valor!r}")
    return float(valor)


@dataclass(frozen=True)
class PuntoCurva:
    fecha: date
    patrimonio: float
    # Flujo externo neto aportado durante el periodo que termina en fecha
    # (positivo = aportación, negativo = retirada). Se resta antes de
    # calcular la rentabilidad del periodo.
    flujo_externo: float = 0.0


def curva_paper(puntos: list[PuntoCurva]) -> dict:
    """Índice base 100, rentabilidad total y máxima caída, netos de flujos."""
    if not puntos:
        return {"indice": [], "rentabilidad_total_pct": None, "max_caida_pct": None,
                "mejor_dia_pct": None, "peor_dia_pct": None}
    ordenados = sorted(puntos, key=lambda p: p.fecha)
    fechas = [p.fecha for p in ordenados]
    if len(set(fechas)) != len(fechas):
        raise ValueError("fechas duplicadas en la curva")
    for punto in ordenados:
        if _finito(punto.patrimonio, "patrimonio") <= 0:
            raise ValueError(f"patrimonio no positivo el {punto.fecha}: {punto.patrimonio!r}")
        _finito(punto.flujo_externo, "flujo_externo")
    indice = [100.0]
    rentabilidades: list[float] = []
    for anterior, actual in zip(ordenados, ordenados[1:]):
        rentabilidad = (actual.patrimonio - actual.flujo_externo) / anterior.patrimonio - 1.0
        rentabilidades.append(rentabilidad * 100.0)
        indice.append(indice[-1] * (1.0 + rentabilidad))
    pico = indice[0]
    max_caida = 0.0
    for valor in indice:
        pico = max(pico, valor)
        max_caida = min(max_caida, (valor / pico - 1.0) * 100.0)
    return {
        "indice": [
            {"fecha": p.fecha.isoformat(), "valor": round(v, 4)}
            for p, v in zip(ordenados, indice)
        ],
        "rentabilidad_total_pct": (indice[-1] / 100.0 - 1.0) * 100.0,
        "max_caida_pct": max_caida,
        "mejor_dia_pct": max(rentabilidades) if rentabilidades else None,
        "peor_dia_pct": min(rentabilidades) if rentabilidades else None,
    }


def numero_fire(gasto_anual: float, tasa_retirada: float = 0.04) -> float:
    """Patrimonio objetivo: gasto anual dividido por la tasa de retirada."""
    if _finito(gasto_anual, "gasto_anual") <= 0:
        raise ValueError("gasto_anual debe ser positivo")
    if not (0 < _finito(tasa_retirada, "tasa_retirada") <= 0.10):
        raise ValueError("tasa_retirada fuera de (0, 0.10]")
    return gasto_anual / tasa_retirada


def progreso_fire(patrimonio: float, objetivo: float) -> dict:
    if _finito(objetivo, "objetivo") <= 0:
        raise ValueError("objetivo debe ser positivo")
    _finito(patrimonio, "patrimonio")
    pct = 100.0 * patrimonio / objetivo
    return {
        "pct": pct,
        "pct_para_barra": min(max(pct, 0.0), 100.0),
        "falta": max(objetivo - patrimonio, 0.0),
        "alcanzado": patrimonio >= objetivo,
    }


def anos_para_fire(
    patrimonio: float,
    objetivo: float,
    *,
    aportacion_anual: float,
    rentabilidad_anual: float,
    max_anos: int = 100,
) -> int | None:
    """Años hasta el objetivo aportando al final de cada año; ``None`` si no llega."""
    _finito(patrimonio, "patrimonio")
    if _finito(objetivo, "objetivo") <= 0:
        raise ValueError("objetivo debe ser positivo")
    if _finito(aportacion_anual, "aportacion_anual") < 0:
        raise ValueError("aportacion_anual negativa")
    if _finito(rentabilidad_anual, "rentabilidad_anual") <= -1:
        raise ValueError("rentabilidad_anual <= -100 %")
    if patrimonio >= objetivo:
        return 0
    saldo = patrimonio
    for ano in range(1, max_anos + 1):
        saldo = saldo * (1.0 + rentabilidad_anual) + aportacion_anual
        if saldo >= objetivo:
            return ano
    return None


def rebalanceo(
    posiciones: dict[str, float],
    pesos_objetivo: dict[str, float],
    *,
    banda_pp: float = 5.0,
) -> dict:
    """Desviaciones frente al peso objetivo y ajuste sugerido por activo.

    Solo sugiere para activos fuera de banda (``banda_pp`` puntos
    porcentuales). Un activo sin peso objetivo tiene objetivo 0; un peso
    objetivo sin posición sugiere comprar hasta su peso. No emite órdenes.
    """
    if _finito(banda_pp, "banda_pp") < 0:
        raise ValueError("banda_pp negativa")
    for activo, importe in posiciones.items():
        if _finito(importe, f"posición {activo}") < 0:
            raise ValueError(f"posición negativa: {activo}")
    for activo, peso in pesos_objetivo.items():
        if not (0 <= _finito(peso, f"peso {activo}") <= 1):
            raise ValueError(f"peso fuera de [0, 1]: {activo}={peso!r}")
    suma_pesos = sum(pesos_objetivo.values())
    if pesos_objetivo and abs(suma_pesos - 1.0) > 0.001:
        raise ValueError(f"los pesos objetivo suman {suma_pesos:.4f}, no 1")
    total = sum(posiciones.values())
    if total <= 0:
        raise ValueError("patrimonio total no positivo")
    filas = []
    for activo in sorted(set(posiciones) | set(pesos_objetivo)):
        importe = posiciones.get(activo, 0.0)
        peso_actual = importe / total
        peso_objetivo = pesos_objetivo.get(activo, 0.0)
        desviacion_pp = (peso_actual - peso_objetivo) * 100.0
        fuera = abs(desviacion_pp) > banda_pp
        filas.append(
            {
                "activo": activo,
                "peso_actual_pct": peso_actual * 100.0,
                "peso_objetivo_pct": peso_objetivo * 100.0,
                "desviacion_pp": desviacion_pp,
                "fuera_de_banda": fuera,
                "ajuste_sugerido": (peso_objetivo * total - importe) if fuera else 0.0,
            }
        )
    return {"total": total, "banda_pp": banda_pp, "filas": filas,
            "necesita_rebalanceo": any(f["fuera_de_banda"] for f in filas)}
