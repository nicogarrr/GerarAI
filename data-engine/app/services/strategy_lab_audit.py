"""Metricas de auditoria del Laboratorio (PR-B): drawdown con duracion, regimenes causales, mercado y retraso.
Puro (sin BD ni red). Todo es descriptivo del tramo de exploracion: no es una prediccion ni un consejo.

Reglas:
* Regimenes definidos SOLO con SPY y con informacion hasta t-1 (causales): tendencia = cierre de SPY en t-1 sobre
  su media de ``SMA_DIAS`` sesiones (alcista) o no (bajista); volatilidad = vol anual de SPY de las ultimas
  ``VOL_DIAS`` sesiones sobre/bajo ``VOL_UMBRAL`` (umbral declarado, SIN calibrar). Los dias sin historia
  suficiente no se etiquetan y se cuentan en ``n_sin_etiqueta``.
* Un regimen con menos de ``MIN_REGIMEN`` sesiones devuelve ``muestra_insuficiente`` y NINGUNA cifra: N/D, no 0.
* Las sesiones de un regimen no son contiguas: se da n, Sharpe y retorno, no drawdown.
* Mercado = SPY comprado y mantenido (cierre ajustado, sin costes, sin caja): el techo de lo facil. El benchmark a
  mismo riesgo es otra cosa y sigue siendo el del lote.
* ``dd_detalle`` mide la duracion en sesiones bajo el maximo previo; ``recuperado`` False si acaba bajo agua.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import pstdev
from typing import Any

from app.services.strategy_lab_engine import TRADING_DAYS
from app.services.strategy_lab_validation import annual_sharpe

SMA_DIAS = 200
VOL_DIAS = 63
VOL_UMBRAL = 0.20
MIN_REGIMEN = 126
MERCADO_NOMBRE = "SPY comprado y mantenido (cierre ajustado, sin costes, sin caja)"

Series = Sequence[float]


def dd_detalle(rets: Series) -> dict[str, Any]:
    """Drawdown maximo y duraciones (sesiones bajo el maximo previo). Vacio: todo None."""
    if not rets:
        return {"dd_max": None, "dur_max_sesiones": None, "dur_actual_sesiones": None, "recuperado": None}
    nivel = pico = 1.0
    dd = 0.0
    racha = dur_max = 0
    for r in rets:
        nivel *= 1 + r
        if nivel >= pico:
            pico = nivel
            racha = 0
        else:
            racha += 1
            dur_max = max(dur_max, racha)
        dd = min(dd, nivel / pico - 1)
    return {"dd_max": dd, "dur_max_sesiones": dur_max, "dur_actual_sesiones": racha, "recuperado": racha == 0}


def _met(rets: Series) -> dict[str, Any]:
    n = len(rets)
    return {
        "n": n,
        "sharpe": annual_sharpe(rets),
        "retorno_anual_aritmetico": sum(rets) / n * TRADING_DAYS if n else None,
    }


def etiqueta_regimen(spy: Series, t: int) -> tuple[str, str] | None:
    """(tendencia, vol) del dia ``t`` con SPY hasta t-1, o None sin historia suficiente."""
    if t < max(SMA_DIAS, VOL_DIAS + 1):
        return None
    sma = sum(spy[t - SMA_DIAS : t]) / SMA_DIAS
    r = [spy[i] / spy[i - 1] - 1 for i in range(t - VOL_DIAS, t)]
    vol = pstdev(r) * math.sqrt(TRADING_DAYS)
    return ("alcista" if spy[t - 1] > sma else "bajista", "vol_alta" if vol > VOL_UMBRAL else "vol_baja")


def _por_regimen(rets: Series, etiquetas: Sequence[str | None], nombres: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for nombre in nombres:
        sel = [r for r, e in zip(rets, etiquetas, strict=True) if e == nombre]
        if len(sel) < MIN_REGIMEN:
            out[nombre] = {"n": len(sel), "estado": "muestra_insuficiente"}
        else:
            out[nombre] = {**_met(sel), "estado": "ok"}
    return out


def regimenes(rets: Series, spy: Series, a: int) -> dict[str, Any]:
    """Resultados por regimen. ``rets[k]`` es la sesion ``a + k``."""
    etiq = [etiqueta_regimen(spy, a + k) for k in range(len(rets))]
    tend = [None if e is None else e[0] for e in etiq]
    vol = [None if e is None else e[1] for e in etiq]
    return {
        "definicion": f"SPY hasta t-1: tendencia = cierre sobre media {SMA_DIAS}d; "
        f"vol = {VOL_DIAS}d anualizada vs {VOL_UMBRAL:.0%} (umbral sin calibrar)",
        "tendencia": _por_regimen(rets, tend, ("alcista", "bajista")),
        "volatilidad": _por_regimen(rets, vol, ("vol_baja", "vol_alta")),
        "n_sin_etiqueta": sum(1 for e in etiq if e is None),
        "min_sesiones": MIN_REGIMEN,
    }


def mercado(spy: Series, a: int, fin: int) -> dict[str, Any]:
    """SPY comprado y mantenido en [a, fin): metricas y drawdown.

    El retorno de la sesion ``t`` usa el cierre de ``t - 1``; con ``a == 0`` no hay
    cierre previo, asi que la primera sesion se omite (sin ella el bucle leeria
    ``spy[-1]``: el ultimo cierre como base de la primera sesion).
    """
    rets = [spy[t] / spy[t - 1] - 1 for t in range(max(a, 1), fin)]
    return {"nombre": MERCADO_NOMBRE, **_met(rets), **dd_detalle(rets)}


def vs_mercado(rets: Series, spy: Series, a: int, fin: int) -> dict[str, Any]:
    """Compara una candidata con SPY comprado y mantenido en su mismo tramo ``[a, fin)``."""
    m = mercado(spy, a, fin)
    si = annual_sharpe(rets)
    delta = None if si is None or m["sharpe"] is None else si - m["sharpe"]
    return {"mercado": m, "delta_sharpe": delta, "bate_mercado": None if delta is None else delta > 0}


def retraso(base: Series, con_retraso: Series | None) -> dict[str, Any]:
    """Fragilidad al retraso: Sharpe con un dia extra entre senal y ejecucion frente al base."""
    if con_retraso is None:
        return {"estado": "no_declarado", "nota": "La candidata no declara variante con retraso."}
    sb, sr = annual_sharpe(base), annual_sharpe(con_retraso)
    delta = None if sb is None or sr is None else sr - sb
    return {
        "estado": "ok",
        "dias_extra": 1,
        "sharpe_base": sb,
        "sharpe_retraso": sr,
        "delta_sharpe": delta,
        "metricas": _met(con_retraso),
        **dd_detalle(con_retraso),
    }
