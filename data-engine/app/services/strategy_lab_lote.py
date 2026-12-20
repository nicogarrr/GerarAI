"""Orquestador del lote de candidatas (PR 5): las corre sobre el tramo de exploracion con un solo
contador de pruebas, comprueba causalidad truncando el panel, calcula el PBO del lote y el DSR por
estrategia, y deja el holdout intacto para una evaluacion final aparte. Puro: sin BD ni red.

Contrato de cada candidata: ``funcion(fechas, precios, tipos, a, b) -> list[float]`` devuelve los
retornos diarios NETOS de sus costes declarados para las sesiones ``[a, b)`` usando solo informacion
disponible cada dia (causal). El orquestador lo comprueba: la misma llamada con el panel cortado en
``m < b`` debe dar un resultado identico en ``[a, m)``; si cambia, la candidata vio el futuro y se
descarta (sus pruebas cuentan igualmente en el contador).
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from statistics import pstdev
from typing import Any

from app.services import strategy_lab_audit as audit
from app.services.strategy_lab_engine import TRADING_DAYS
from app.services.strategy_lab_overfitting import TrialCounter, deflated_sharpe
from app.services.strategy_lab_pbo import pbo_cscv
from app.services.strategy_lab_validation import (
    HOLDOUT_SESSIONS,
    MIN_SESSIONS,
    annual_sharpe,
    oos_stability,
    split_holdout,
)

BASE_WARNINGS = [
    "Resultado historico: no es una prediccion ni un consejo de inversion.",
    "Holdout intacto: ninguna candidata lo ve durante la exploracion; se evalua una sola vez al final.",
    "Causalidad comprobada por truncado del panel; no sustituye a la revision del codigo.",
    "Las candidatas devuelven retornos netos de sus costes declarados: son su supuesto, no un dato.",
    "Sesgo de supervivencia del universo no medido (0 deslistadas registradas).",
    "Umbrales y veredictos sin calibrar con datos.",
]
Series = Sequence[float]
Panel = Mapping[str, Series]


@dataclass(frozen=True)
class Candidata:
    """Una estrategia del lote. ``n_pruebas`` incluye las variantes probadas y descartadas (declarado)."""

    nombre: str
    funcion: Callable[[Series, Panel, Panel | None, int, int], list[float]]
    n_pruebas: int = 1
    warmup: int = 0
    es_benchmark: bool = False
    avisos: tuple = ()
    turnover_fn: Callable[[Series, Panel, Panel | None, int, int], float] | None = None
    coste_lado: float = 0.001
    funcion_retraso: Callable[[Series, Panel, Panel | None, int, int], list[float]] | None = None


def _max_dd(rets: Series) -> float:
    peak = level = 1.0
    dd = 0.0
    for r in rets:
        level *= 1 + r
        peak = max(peak, level)
        dd = min(dd, level / peak - 1)
    return dd


def _metricas(rets: Series, fechas: Sequence | None = None) -> dict:
    n = len(rets)
    out = {"n": n, "sharpe": annual_sharpe(rets),
           "retorno_anual_aritmetico": sum(rets) / n * TRADING_DAYS if n else None,
           "vol_anual": pstdev(rets) * math.sqrt(TRADING_DAYS) if n >= 2 else None,
           "dd_max": _max_dd(rets) if n else None,
           # Consistencia: sin fechas alineadas es N/D, nunca 0.
           "meses_positivos_pct": None, "peor_mes": None, "meses": 0}
    if fechas is not None and len(fechas) == n and n and all(hasattr(d, 'year') for d in fechas):
        meses: dict[tuple[int, int], float] = {}
        for dia, r in zip(fechas, rets):
            clave = (dia.year, dia.month)
            meses[clave] = meses.get(clave, 1.0) * (1 + r)
        mensuales = [v - 1 for v in meses.values()]
        out["meses"] = len(mensuales)
        out["meses_positivos_pct"] = sum(m > 0 for m in mensuales) / len(mensuales)
        out["peor_mes"] = min(mensuales)
    return out


def _sr_diario(rets: Series) -> float | None:
    sd = pstdev(rets)
    return None if sd <= 1e-12 else sum(rets) / len(rets) / sd


def _check_panel(fechas: Series, precios: Panel, tipos: Panel | None) -> int:
    n = len(fechas)
    if n < 1:
        raise ValueError("fechas no puede estar vacio")
    if not precios:
        raise ValueError("precios no puede estar vacio")
    for sym, serie in precios.items():
        if len(serie) != n or not all(math.isfinite(x) and x > 0 for x in serie):
            raise ValueError(f"precios[{sym}] debe tener una entrada finita y positiva por fecha")
    for sym, serie in (tipos or {}).items():
        if len(serie) != n or not all(math.isfinite(x) for x in serie):
            raise ValueError(f"tipos[{sym}] debe tener una entrada finita por fecha")
    return n


def _check_candidata(c: Candidata) -> None:
    if not isinstance(c.nombre, str) or not c.nombre:
        raise ValueError("nombre no puede estar vacio")
    if not callable(c.funcion):
        raise ValueError("funcion debe ser callable")
    if isinstance(c.n_pruebas, bool) or not isinstance(c.n_pruebas, int) or c.n_pruebas < 1:
        raise ValueError("n_pruebas debe ser un entero >= 1")
    if isinstance(c.warmup, bool) or not isinstance(c.warmup, int) or c.warmup < 0:
        raise ValueError("warmup debe ser un entero >= 0")
    if c.turnover_fn is not None and not callable(c.turnover_fn):
        raise ValueError("turnover_fn debe ser callable o None")
    if isinstance(c.coste_lado, bool) or not isinstance(c.coste_lado, (int, float)) \
            or not math.isfinite(c.coste_lado) or c.coste_lado < 0:
        raise ValueError("coste_lado debe ser un numero finito >= 0")


def _llamar(c: Candidata, fechas: Series, precios: Panel, tipos: Panel | None, corte: int, a: int, b: int
            ) -> list[float]:
    return list(c.funcion(fechas[:corte], {s: v[:corte] for s, v in precios.items()},
                          None if tipos is None else {s: v[:corte] for s, v in tipos.items()}, a, b))


CORTE_STRIDE = 63  # ~un trimestre: rejilla de cortes de la prueba de causalidad


def _cortes_causalidad(a: int, fin: int) -> list[int]:
    """Rejilla de cortes cada CORTE_STRIDE sesiones mas fin-1. Un solo corte central dejaba pasar a
    una candidata causal al principio que mira datos futuros solo al final; limite declarado: una
    trampa puntual entre dos cortes de la rejilla puede no detectarse."""
    cortes = set(range(a + CORTE_STRIDE, fin - 1, CORTE_STRIDE)) | {fin - 1}
    return sorted(c for c in cortes if c > a + 1)


def _es_causal(c: Candidata, fechas: Series, precios: Panel, tipos: Panel | None, a: int, fin: int,
               rets_completos: Sequence[float]) -> bool:
    """Compara [a, corte) con el panel truncado contra el prefijo de la corrida completa.

    Antes cada corte re-ejecutaba la candidata dos veces (truncada y con el
    panel completo hasta el corte) y despues otra vez la corrida real: con
    ~4.700 sesiones eran 126 ejecuciones por candidata ERC y el lote pasaba
    del presupuesto manual de 55 s («el motor no esta respondiendo», sin
    veredicto). El prefijo de la corrida completa es exactamente lo que
    devolvia la segunda llamada de cada corte, asi que basta una ejecucion
    truncada por corte. Si la truncada devuelve algo inutilizable (error,
    longitud incorrecta o NaN/inf), se difiere al resto de cortes y, en
    ultimo termino, a la llamada real, que ya se hizo y se etiqueta con
    honestidad (error o retornos_no_validos) en vez de no_causal."""
    for corte in _cortes_causalidad(a, fin):
        try:
            corto = _llamar(c, fechas, precios, tipos, corte, a, corte)
        except Exception:
            continue  # el error se reporta en la llamada real
        if len(corto) != corte - a:
            continue
        if not all(math.isfinite(x) for x in corto):
            continue
        if corto != list(rets_completos[:corte - a]):
            return False
    return True


def run_lote(candidatas: Sequence[Candidata], fechas: Series, precios: Panel, tipos: Panel | None = None,
             *, holdout: int = HOLDOUT_SESSIONS, seed: int = 0) -> dict:
    """Corre el lote en exploracion [0, fin) y devuelve metricas, DSR por estrategia y PBO del lote."""
    if not candidatas:
        raise ValueError("El lote necesita al menos una candidata")
    nombres = [c.nombre for c in candidatas]
    if len(set(nombres)) != len(nombres):
        raise ValueError("nombres de candidata duplicados")
    if sum(1 for c in candidatas if c.es_benchmark) > 1:
        raise ValueError("a lo sumo una candidata puede ser benchmark")
    for c in candidatas:
        _check_candidata(c)
    n = _check_panel(fechas, precios, tipos)
    fin, _ = split_holdout(n, holdout)
    contador = TrialCounter()
    out: dict[str, Any] = {"metodo": "lote_v1", "estado": "ok", "n_sesiones": n, "fin_exploracion": fin,
                           "contador_total": 0, "candidatas": [], "pbo": None, "avisos": list(BASE_WARNINGS)}
    pool: list[float] = []
    viable: dict[str, list[float]] = {}
    warmups: dict[str, int] = {}
    for c in candidatas:
        contador.add(c.nombre, c.n_pruebas)
        row: dict[str, Any] = {"nombre": c.nombre, "es_benchmark": c.es_benchmark, "n_pruebas": c.n_pruebas,
                               "warmup": c.warmup, "estado": "ok", "metricas": None, "dsr": None,
                               "delta_sharpe_vs_benchmark": None, "bate_benchmark": None,
                               "avisos": list(c.avisos), "rotacion_anual": None,
                               "estabilidad_tramos": None,
                               "coste_equilibrio_bp_lado": None, "auditoria": None}
        out["candidatas"].append(row)
        a = c.warmup
        if fin - a < MIN_SESSIONS:
            row["estado"] = "muestra_insuficiente"
            continue
        # Corrida real primero: su prefijo es la referencia de la prueba de
        # causalidad (ver _es_causal) y su error/invalidez manda sobre la
        # etiqueta no_causal, como ya hacia el diferido de cortes inutilizables.
        try:
            rets = _llamar(c, fechas, precios, tipos, fin, a, fin)
        except Exception as exc:
            row["estado"] = "error"
            row["avisos"].append(f"{type(exc).__name__}: {exc}")
            continue
        if len(rets) != fin - a or not all(math.isfinite(x) for x in rets):
            row["estado"] = "retornos_no_validos"
            continue
        if not _es_causal(c, fechas, precios, tipos, a, fin, rets):
            row["estado"] = "no_causal"
            row["avisos"].append("Cambia sus retornos al ver datos futuros: descartada; sus pruebas cuentan.")
            continue
        row["metricas"] = _metricas(rets, fechas[a:fin])
        # Estabilidad por tramos contiguos de la EXPLORACIÓN (descriptiva):
        # reutiliza el segmentador del OOS de la batería, pero estos
        # retornos son de exploración, así que no se etiqueta como fuera
        # de muestra. El holdout sigue intacto.
        row["estabilidad_tramos"] = oos_stability(rets)
        row["_rets"] = rets
        row["auditoria"] = _auditoria(c, rets, fechas, precios, tipos, a, fin)
        if c.turnover_fn is not None:
            rot = c.turnover_fn(fechas[:fin], {s: v[:fin] for s, v in precios.items()},
                                None if tipos is None else {s: v[:fin] for s, v in tipos.items()},
                                a, fin)
            if not isinstance(rot, (int, float)) or isinstance(rot, bool) or not math.isfinite(rot) or rot < 0:
                row["avisos"].append("turnover_fn no devolvio un numero finito >= 0: sin coste de equilibrio.")
            else:
                row["rotacion_anual"] = rot
                row["_rot"] = rot
        sr = _sr_diario(rets)
        if sr is not None:
            pool.append(sr)
        viable[c.nombre] = rets
        warmups[c.nombre] = a
    total = contador.total
    out["contador_total"] = total
    bench = next((c for c in candidatas if c.es_benchmark), None)
    if bench is None:
        out["avisos"].append("Sin benchmark: anade SPY escalado a la misma vol como candidata es_benchmark.")
    w_comun = max(warmups.values(), default=0)
    comunes = {k: v[w_comun - warmups[k]:] for k, v in viable.items()} if viable else {}
    # fin - w_comun >= MIN_SESSIONS siempre: la candidata con ese warmup tuvo que ser viable
    if bench is not None and bench.nombre in comunes:
        sb = annual_sharpe(comunes[bench.nombre])
        for row in out["candidatas"]:
            name = row["nombre"]
            if name == bench.nombre or name not in comunes:
                continue
            si = annual_sharpe(comunes[name])
            row["delta_sharpe_vs_benchmark"] = None if si is None or sb is None else si - sb
            row["bate_benchmark"] = None if si is None or sb is None else si > sb
    _costes_equilibrio(out, candidatas, viable, bench)
    cand = {k: v for k, v in comunes.items() if bench is None or k != bench.nombre}
    if len(cand) >= 2:
        out["pbo"] = pbo_cscv(cand, seed=seed)
    elif viable:
        out["avisos"].append("PBO no calculable: hacen falta al menos 2 candidatas viables en el tramo comun.")
    for row in out["candidatas"]:
        if row["metricas"] is not None and not row["es_benchmark"]:
            row["dsr"] = deflated_sharpe(row["_rets"], pool, total)
        elif row["es_benchmark"] and row["metricas"] is not None:
            # El benchmark es la referencia contra la que se juzga, no una
            # candidata elegida entre variantes: darle el mismo veredicto
            # DSR que a las estrategias lo presentaba como una mas.
            row["avisos"].append("Benchmark de referencia: sin veredicto DSR propio.")
        row.pop("_rets", None)
        row.pop("_rot", None)
    return out


def _auditoria(c: Candidata, rets: list[float], fechas: Series, precios: Panel, tipos: Panel | None,
               a: int, fin: int) -> dict[str, Any]:
    """Drawdown con duracion, regimenes, mercado y retraso extra de una candidata viable (PR-B).

    Son controles DESCRIPTIVOS: no suman al contador de pruebas (no eligen nada) ni cambian el DSR."""
    spy = precios.get("SPY")
    out: dict[str, Any] = {"drawdown": audit.dd_detalle(rets), "regimenes": None, "vs_mercado": None,
                           "retraso": audit.retraso(rets, None)}
    if spy is None:
        out["nota"] = "Sin SPY en el panel: regimenes y mercado no calculables."
    else:
        out["regimenes"] = audit.regimenes(rets, spy, a)
        out["vs_mercado"] = audit.vs_mercado(rets, spy, a, fin)
    if c.funcion_retraso is not None:
        try:
            rr = list(c.funcion_retraso(fechas[:fin], {s: v[:fin] for s, v in precios.items()},
                                        None if tipos is None else {s: v[:fin] for s, v in tipos.items()}, a, fin))
        except Exception as exc:
            out["retraso"] = {"estado": "error", "nota": f"{type(exc).__name__}: {exc}"}
        else:
            if len(rr) != fin - a or not all(math.isfinite(x) for x in rr):
                out["retraso"] = {"estado": "retornos_no_validos",
                                  "nota": "La variante con retraso devolvio longitud o valores no validos."}
            else:
                out["retraso"] = audit.retraso(rets, rr)
    return out


def _costes_equilibrio(out: dict, candidatas: Sequence[Candidata], viable: dict[str, list[float]],
                       bench: Candidata | None) -> None:
    """Coste de equilibrio por candidata: c* = c0 + (ret_i - ret_b) / (T_i - T_b), en pb por lado.

    Lineal en el coste (declarado, aproximacion): con retornos netos anuales aritmeticos y rotacion
    anual, el neto de i empata al del benchmark cuando el coste por lado sube de c0 a c*. None cuando
    no hay benchmark viable, la candidata no declara rotacion, o su rotacion no supera a la del
    benchmark (la ventaja no depende del coste: c* no es finito).
    """
    if bench is None or bench.nombre not in viable:
        for row in out["candidatas"]:
            if row["metricas"] is not None:
                row["avisos"].append("Sin benchmark viable: coste de equilibrio no calculable.")
        return
    rb = sum(viable[bench.nombre]) / len(viable[bench.nombre]) * TRADING_DAYS
    filas = {row["nombre"]: row for row in out["candidatas"]}
    tb = filas[bench.nombre].get("_rot")
    por_nombre = {c.nombre: c for c in candidatas}
    for nombre, rets in viable.items():
        if nombre == bench.nombre:
            continue
        row = filas[nombre]
        ti = row.get("_rot")
        if tb is None:
            row["avisos"].append("El benchmark no declara rotacion: coste de equilibrio no calculable.")
            continue
        if ti is None:
            row["avisos"].append("Sin rotacion declarada: coste de equilibrio no calculable.")
            continue
        if ti <= tb + 1e-12:
            row["avisos"].append(
                "La rotacion no supera a la del benchmark: no hay coste de equilibrio finito.")
            continue
        ri = sum(rets) / len(rets) * TRADING_DAYS
        c0 = por_nombre[nombre].coste_lado
        row["coste_equilibrio_bp_lado"] = (c0 + (ri - rb) / (ti - tb)) * 10000


def evaluar_holdout(c: Candidata, fechas: Series, precios: Panel, tipos: Panel | None = None, *,
                    holdout: int = HOLDOUT_SESSIONS) -> dict:
    """Paso FINAL y una sola vez: metricas de una candidata ya elegida sobre el holdout [fin, n)."""
    _check_candidata(c)
    n = _check_panel(fechas, precios, tipos)
    fin, _ = split_holdout(n, holdout)
    out: dict[str, Any] = {"metodo": "holdout_final_v1", "estado": "ok", "nombre": c.nombre, "metricas": None,
                           "avisos": ["Paso final: ejecutar una sola vez, con la candidata ya elegida.",
                                      "Resultado historico: no es una prediccion ni un consejo de inversion."]}
    if n - fin < MIN_SESSIONS:
        out["estado"] = "muestra_insuficiente"
        return out
    rets = _llamar(c, fechas, precios, tipos, n, fin, n)
    if len(rets) != n - fin or not all(math.isfinite(x) for x in rets):
        out["estado"] = "retornos_no_validos"
        return out
    out["metricas"] = _metricas(rets, fechas[fin:n])
    return out
