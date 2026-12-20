"""Candidatas del lote con reglas publicas reescritas con codigo propio (sin copiar texto de las fuentes).

Convencion honesta: la senal se calcula al cierre del ultimo dia del mes y se ejecuta al dia siguiente;
los retornos son diarios y netos del coste declarado (10 pb por lado sobre el turnover, editable); la caja
remunera al T-bill (``tipos["TBILL"]`` anual en tanto por uno; 0 si falta) y el prestamo cuesta
T-bill + spread. Un activo sin historia suficiente deja su peso en caja; nada se inventa.

Las cifras de los autores (Sharpe 0,52 de #4 v2, etc.) son suyas y estan sin verificar; su recuento de
variantes (86, 213) es sesgo de seleccion previo y ENTRA en el contador de pruebas del DSR:
dejarlo fuera inflaba el DSR hasta 1,00 con solo 3 variantes en cabecera.
"""
from __future__ import annotations

import hashlib
import math
from array import array
from collections.abc import Callable, Mapping, Sequence

from app.services.strategy_lab_engine import TRADING_DAYS
from app.services.strategy_lab_lote import Candidata

ETFS_8 = ("SPY", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD", "DBC")
COSTE_LADO = 0.001  # 10 pb por lado, supuesto editable (casa: 5+5 pb)
SPREAD_PRESTAMO = 0.005  # prestamo = T-bill + 0,5 %, supuesto editable
N_COV = 252
N_FILTRO = 252
N_VOL = 126
WARMUP_ERC = 253
WARMUP_VOL = 127
RETRASO_EXTRA = 1  # sesiones extra entre senal y ejecucion en la prueba de fragilidad (ademas del t+1)

AVISO_SUPERVIVENCIA = (
    "Sesgo de supervivencia NO_MEDIDO: universo actual de ETFs sin bajas ni delistings "
    "registrados; puede inflar los resultados."
)
AVISO_SELECCION_PREVIA = (
    "Sesgo de seleccion previo: el autor declara {n} variantes probadas en esta familia; "
    "estan incluidas en el contador de pruebas del DSR."
)


def _fines_de_mes(fechas: Sequence, b: int) -> list[int]:
    """Indices del ultimo dia de cada mes dentro de [0, b); el ultimo indice cuenta como cierre."""
    return [i for i in range(b) if i == b - 1 or fechas[i + 1].month != fechas[i].month]


def _retornos(serie: Sequence[float], lo: int, hi: int) -> list[float]:
    return [serie[t] / serie[t - 1] - 1 for t in range(lo, hi)]


def _cov_diaria(ret_por_activo: list[list[float]]) -> list[list[float]]:
    """Covarianza poblacional (1/n) de retornos diarios."""
    n = len(ret_por_activo[0])
    medias = [sum(r) / n for r in ret_por_activo]
    return [[sum((ret_por_activo[i][k] - medias[i]) * (ret_por_activo[j][k] - medias[j]) for k in range(n)) / n
             for j in range(len(ret_por_activo))] for i in range(len(ret_por_activo))]


def _erc(cov: list[list[float]], *, sweeps: int = 200, tol: float = 1e-12) -> list[float]:
    """Pesos de igual contribucion al riesgo (long-only) por descenso ciclico de coordenadas."""
    n = len(cov)
    w = [1.0 / math.sqrt(max(cov[i][i], 1e-24)) for i in range(n)]  # varianza nula no rompe
    for _ in range(sweeps):
        prev = list(w)
        sw = [sum(cov[i][j] * w[j] for j in range(n)) for i in range(n)]
        var_p = sum(w[i] * sw[i] for i in range(n))
        for i in range(n):
            var_i = max(cov[i][i], 1e-24)
            b_i = sw[i] - cov[i][i] * w[i]
            w[i] = (-b_i + math.sqrt(b_i * b_i + 4 * var_i * var_p / n)) / (2 * var_i)
            sw = [sw[j] + cov[j][i] * (w[i] - prev[i]) for j in range(n)]
        if max(abs(w[i] - prev[i]) for i in range(n)) < tol:
            break
    total = sum(w)
    if total <= 0:  # covarianza exactamente nula (serie plana): reparto uniforme de emergencia
        return [1.0 / n] * n
    return [x / total for x in w]


def _tbill_dia(tipos: Mapping[str, Sequence[float]] | None, t: int) -> float:
    return 0.0 if tipos is None or "TBILL" not in tipos else tipos["TBILL"][t] / TRADING_DAYS


# Pesos ERC ya calculados, por huella exacta de la ventana que los determina.
# La prueba de causalidad del lote re-simula cada candidata en ~63 cortes y
# cada simulacion recalculaba los mismos pesos mensuales desde cero: el lote
# completo pasaba de 60 s y la corrida manual moria en su timeout de 55 s sin
# guardar veredicto. La huella cubre todos los precios y tipos que entran en
# el calculo (cov 252, filtro 12m, vol 6m), asi que un acierto devuelve
# exactamente los mismos pesos; datos corregidos cambian la huella. Acotado:
# al llenarse se vacia (solo cuesta recalcular).
_CACHE_PESOS_ERC: dict[tuple, list[float]] = {}
_CACHE_PESOS_ERC_MAX = 2048


def _huella_ventana_erc(precios: Mapping[str, Sequence[float]], tipos,
                        universo: Sequence[str], m: int) -> bytes:
    h = hashlib.blake2b(digest_size=16)
    for s in universo:
        h.update(array("d", precios[s][m - N_COV:m + 1]).tobytes())
    tbill = tipos.get("TBILL") if tipos else None
    if tbill is not None:
        h.update(array("d", tbill[m - N_FILTRO + 1:m + 1]).tobytes())
    return h.digest()


def _pesos_erc_filtro(precios: Mapping[str, Sequence[float]], tipos, universo: Sequence[str], m: int,
                      vol_objetivo: float | None, apalancamiento_max: float) -> list[float]:
    """Pesos objetivo con senal al cierre del dia ``m`` (ejecutables desde m+1).

    ERC sobre los ultimos 252 retornos; el activo cuyo retorno de 12 meses no bate al T-bill deja su
    porcion en caja (no se reparte). Con ``vol_objetivo``, escala todo por k = objetivo / vol_6m del
    portafolio filtrado, con tope ``apalancamiento_max``.
    """
    clave = (tuple(universo), vol_objetivo, apalancamiento_max,
             _huella_ventana_erc(precios, tipos, universo, m))
    cacheados = _CACHE_PESOS_ERC.get(clave)
    if cacheados is not None:
        return list(cacheados)
    cov = _cov_diaria([_retornos(precios[s], m - N_COV + 1, m + 1) for s in universo])
    w = _erc(cov)
    r_tb_12m = sum(_tbill_dia(tipos, s) for s in range(m - N_FILTRO + 1, m + 1))
    for i, s in enumerate(universo):
        if precios[s][m] / precios[s][m - N_FILTRO] - 1 <= r_tb_12m:
            w[i] = 0.0
    if vol_objetivo is not None:
        cov6 = _cov_diaria([_retornos(precios[s], m - N_VOL + 1, m + 1) for s in universo])
        var = sum(w[i] * cov6[i][j] * w[j] for i in range(len(w)) for j in range(len(w)))
        sigma = math.sqrt(var * TRADING_DAYS)
        k = min(apalancamiento_max, vol_objetivo / sigma) if sigma > 1e-12 else 1.0
        w = [k * x for x in w]
    if len(_CACHE_PESOS_ERC) >= _CACHE_PESOS_ERC_MAX:
        _CACHE_PESOS_ERC.clear()
    _CACHE_PESOS_ERC[clave] = list(w)
    return w


def _pesos_spy_vol(precios, tipos, m: int, vol_objetivo: float) -> list[float]:
    """Benchmark: SPY escalado a la vol objetivo con la vol de 6 meses, tope 1x (sin prestamo)."""
    r = _retornos(precios["SPY"], m - N_VOL + 1, m + 1)
    media = sum(r) / len(r)
    sigma = math.sqrt(sum((x - media) ** 2 for x in r) / len(r) * TRADING_DAYS)
    k = min(1.0, vol_objetivo / sigma) if sigma > 1e-12 else 1.0
    return [k]


def _motor_mensual(fechas: Sequence, precios: Mapping[str, Sequence[float]], tipos, a: int, b: int,
                   universo: Sequence[str], pesos_fn: Callable, coste: float, spread: float,
                   min_hist: int, turnover_acum: list | None = None, retraso: int = 0) -> list[float]:
    """Simula desde el dia 0 (V=1, todo caja) y devuelve los retornos diarios netos de [a, b).

    Rebalancea al dia siguiente de cada cierre de mes con historia suficiente; entre rebalanceos las
    porciones derrapan a precio de mercado; el coste es ``coste`` por unidad de turnover; la caja
    positiva remunera al T-bill y la negativa (prestamo) paga T-bill + spread.
    """
    fines = {m + retraso for m in _fines_de_mes(fechas, b) if m >= min_hist}
    valor = 1.0
    porciones = [0.0] * len(universo)
    caja = 1.0
    out: list[float] = []
    for t in range(1, b):
        valor_inicio = valor
        if t - 1 in fines:
            w = pesos_fn(precios, tipos, t - 1 - retraso)
            turnover = sum(abs(w[i] - porciones[i] / valor) for i in range(len(universo)))
            if turnover_acum is not None and t >= a:
                turnover_acum.append(turnover)
            valor *= 1 - coste * turnover
            porciones = [wi * valor for wi in w]
            caja = valor - sum(porciones)
        r_caja = _tbill_dia(tipos, t) + (spread / TRADING_DAYS if caja < 0 else 0.0)
        for i, s in enumerate(universo):
            porciones[i] *= precios[s][t] / precios[s][t - 1]
        caja *= 1 + r_caja
        nuevo = sum(porciones) + caja
        if t >= a:
            out.append(nuevo / valor_inicio - 1)  # el coste del rebalanceo cae en el dia de ejecucion
        valor = nuevo
    return out


def _turnover_anual(fechas, precios, tipos, a, b, universo, pesos_fn, coste, spread,
                    min_hist) -> float:
    """Rotacion anualizada en [a, b): suma del turnover de los rebalanceos ejecutados en la ventana."""
    acum: list = []
    _motor_mensual(fechas, precios, tipos, a, b, universo, pesos_fn, coste, spread, min_hist,
                   turnover_acum=acum)
    return sum(acum) * TRADING_DAYS / (b - a)


def hmp04_erc_filtro12m(coste: float = COSTE_LADO) -> Candidata:
    """#4 v2: ERC (cov 252d) + filtro de tendencia 12m contra T-bill, caja por activo. 8 ETFs."""
    pf = lambda p, tp, m: _pesos_erc_filtro(p, tp, ETFS_8, m, None, 1.0)  # noqa: E731

    def f(fechas, precios, tipos, a, b):
        return _motor_mensual(fechas, precios, tipos, a, b, ETFS_8, pf, coste, SPREAD_PRESTAMO, N_COV)

    def fr(fechas, precios, tipos, a, b):
        return _motor_mensual(fechas, precios, tipos, a, b, ETFS_8, pf, coste, SPREAD_PRESTAMO, N_COV,
                              retraso=RETRASO_EXTRA)

    def tf(fechas, precios, tipos, a, b):
        return _turnover_anual(fechas, precios, tipos, a, b, ETFS_8, pf, coste, SPREAD_PRESTAMO, N_COV)

    return Candidata("hmp04_erc_filtro12m", f, n_pruebas=86, warmup=WARMUP_ERC,
                     avisos=(AVISO_SUPERVIVENCIA, AVISO_SELECCION_PREVIA.format(n=86)),
                     turnover_fn=tf, coste_lado=coste, funcion_retraso=fr)


def hmp09_erc_filtro12m_vol10(coste: float = COSTE_LADO) -> Candidata:
    """#9: la #4 v2 escalada a 10 % de vol (vol 6m), tope 2x; el prestamo paga T-bill + 0,5 %."""
    pf = lambda p, tp, m: _pesos_erc_filtro(p, tp, ETFS_8, m, 0.10, 2.0)  # noqa: E731

    def f(fechas, precios, tipos, a, b):
        return _motor_mensual(fechas, precios, tipos, a, b, ETFS_8, pf, coste, SPREAD_PRESTAMO, N_COV)

    def fr(fechas, precios, tipos, a, b):
        return _motor_mensual(fechas, precios, tipos, a, b, ETFS_8, pf, coste, SPREAD_PRESTAMO, N_COV,
                              retraso=RETRASO_EXTRA)

    def tf(fechas, precios, tipos, a, b):
        return _turnover_anual(fechas, precios, tipos, a, b, ETFS_8, pf, coste, SPREAD_PRESTAMO, N_COV)

    return Candidata("hmp09_erc_filtro12m_vol10", f, n_pruebas=213, warmup=WARMUP_ERC,
                     avisos=(AVISO_SUPERVIVENCIA, AVISO_SELECCION_PREVIA.format(n=213)),
                     turnover_fn=tf, coste_lado=coste, funcion_retraso=fr)


def benchmark_spy_vol10(coste: float = COSTE_LADO) -> Candidata:
    """Benchmark obligatorio: SPY a 10 % de vol (vol 6m), tope 1x, resto en T-bill."""
    pf = lambda p, tp, m: _pesos_spy_vol(p, tp, m, 0.10)  # noqa: E731

    def f(fechas, precios, tipos, a, b):
        return _motor_mensual(fechas, precios, tipos, a, b, ("SPY",), pf, coste, SPREAD_PRESTAMO,
                              N_VOL)

    def fr(fechas, precios, tipos, a, b):
        return _motor_mensual(fechas, precios, tipos, a, b, ("SPY",), pf, coste, SPREAD_PRESTAMO,
                              N_VOL, retraso=RETRASO_EXTRA)

    def tf(fechas, precios, tipos, a, b):
        return _turnover_anual(fechas, precios, tipos, a, b, ("SPY",), pf, coste, SPREAD_PRESTAMO,
                               N_VOL)

    return Candidata("benchmark_spy_vol10", f, n_pruebas=1, warmup=WARMUP_VOL,
                     es_benchmark=True, avisos=(AVISO_SUPERVIVENCIA,),
                     turnover_fn=tf, coste_lado=coste, funcion_retraso=fr)
