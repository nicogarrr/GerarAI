"""Validacion fuera de muestra del Laboratorio: walk-forward y holdout. Puro (sin BD ni red).

* ``walk_forward_windows``: ventanas train/test sin solape; con ``embargo``
  > 0 el test empieza ``embargo`` sesiones despues del fin del train (purga
  de fuga por horizonte de etiqueta/ejecucion, Lopez de Prado) y esas
  sesiones no entran ni en train ni en test.
* ``oos_stability``: Sharpe por segmentos contiguos del OOS y consistencia
  de signo; un Sharpe agregado sostenido por un solo tramo se declara.
* ``split_holdout``: reserva los ultimos ``HOLDOUT_SESSIONS`` para destaparlos UNA vez.
* ``HoldoutLedger``: registro de destapados (en memoria; la persistencia en
  servidor, no editable por el usuario, llega con la API).
* ``walk_forward``: elige parametros SOLO con el tramo de entrenamiento, evalua
  en el de prueba y une los tramos de prueba. Cuenta cada evaluacion hecha
  (``pruebas``), que alimentara el contador de overfitting.

Los umbrales son constantes declaradas, no calibradas con datos.

Lectura de la salida de ``walk_forward``: ``sharpe_is`` es la MEDIA de los
mejores Sharpe de train de cada ventana (optimista por construccion: es el
maximo de la rejilla); ``sharpe_oos`` es el Sharpe de los tramos de prueba
CONCATENADOS. No son la misma cantidad: ``brecha`` es un indicador, no una
estimacion del sobreajuste. ``evaluate`` debe devolver exactamente ``fin - ini``
retornos finitos; si no, esa evaluacion es ``None`` con motivo declarado.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from statistics import pstdev

from app.services.strategy_lab_engine import TRADING_DAYS

HOLDOUT_SESSIONS = 504  # ~2 anos
DEFAULT_TRAIN = 1260  # ~5 anos
DEFAULT_TEST = 252  # ~1 ano
GAP_WARN = 0.5  # brecha de Sharpe (anual) IS - OOS que dispara el aviso; sin calibrar
MIN_SESSIONS = 20  # por debajo, el Sharpe de un tramo no se calcula

Window = tuple[int, int, int, int]  # train_ini, train_fin (excl.) = test_ini, test_fin (excl.)
BAD_RETURNS = "retornos no válidos del evaluador (NaN, inf o longitud distinta de la ventana)"
Evaluate = Callable[[Mapping[str, object], int, int], Sequence[float]]


class HoldoutAlreadyRevealed(Exception):
    """El holdout de esa estrategia ya se destapo; no se vuelve a usar."""


def annual_sharpe(returns: Sequence[float]) -> float | None:
    """Sharpe anualizado (tipo 0). ``None`` con muestra corta o varianza nula; nunca 0."""
    if len(returns) < MIN_SESSIONS or not all(math.isfinite(x) for x in returns):
        return None
    sd = pstdev(returns)
    if sd <= 1e-12:
        return None
    return sum(returns) / len(returns) / sd * math.sqrt(TRADING_DAYS)


DEFAULT_EMBARGO = 5  # sesiones purgadas entre train y test en la bateria


def walk_forward_windows(n: int, *, train: int = DEFAULT_TRAIN, test: int = DEFAULT_TEST,
                         embargo: int = 0) -> list[Window]:
    """Ventanas deslizantes: train=[a,b), purga [b,b+embargo), test despues.

    Avanza ``test + embargo`` para que los tests no se pisen. Con embargo=0
    reproduce el comportamiento historico exacto.
    """
    if train < 1 or test < 1:
        raise ValueError("train y test deben ser >= 1")
    if embargo < 0:
        raise ValueError("embargo debe ser >= 0")
    windows: list[Window] = []
    start = 0
    while start + train + embargo + test <= n:
        test_start = start + train + embargo
        windows.append((start, start + train, test_start, test_start + test))
        start += test + embargo
    return windows


def oos_stability(returns: Sequence[float], *, segments: int = 4) -> dict:
    """Estabilidad del OOS por segmentos contiguos de igual tamano.

    Devuelve Sharpe por segmento (None si no calculable), peor segmento y
    fraccion de segmentos con Sharpe positivo. Sin segmentos calculables,
    todo None: no se fabrica consistencia.
    """
    if segments < 1:
        raise ValueError("segments debe ser >= 1")
    values = [float(x) for x in returns]
    if len(values) < segments * MIN_SESSIONS:
        return {"segmentos": [], "peor_sharpe": None, "fraccion_positiva": None,
                "motivo": "OOS insuficiente para segmentar"}
    size = len(values) // segments
    sharpes = [
        annual_sharpe(values[i * size:(i + 1) * size if i < segments - 1 else len(values)])
        for i in range(segments)
    ]
    calculable = [value for value in sharpes if value is not None]
    return {
        "segmentos": sharpes,
        "peor_sharpe": min(calculable) if calculable else None,
        "fraccion_positiva": (
            sum(1 for value in calculable if value > 0) / len(calculable) if calculable else None
        ),
        "motivo": None,
    }


def split_holdout(n: int, holdout: int = HOLDOUT_SESSIONS) -> tuple[int, int]:
    """(fin de exploracion, n): la exploracion usa [0, fin) y el holdout [fin, n)."""
    if holdout < 1 or holdout >= n:
        raise ValueError("El holdout debe tener al menos 1 sesion y dejar sesiones para explorar")
    return n - holdout, n


class HoldoutLedger:
    """Un destapado por estrategia (clave estable: plantilla + parametros + version de datos)."""

    def __init__(self) -> None:
        self._revealed: set[str] = set()

    def is_revealed(self, key: str) -> bool:
        return key in self._revealed

    def reveal(self, key: str) -> None:
        if key in self._revealed:
            raise HoldoutAlreadyRevealed(key)
        self._revealed.add(key)


def _returns(evaluate: Evaluate, params: Mapping[str, object], lo: int, hi: int) -> list[float] | None:
    """Retornos de [lo, hi) o ``None`` si la longitud no es ``hi - lo`` o hay valores no finitos."""
    values = list(evaluate(params, lo, hi))
    if len(values) != hi - lo or not all(math.isfinite(x) for x in values):
        return None
    return values


def walk_forward(grid: Sequence[Mapping[str, object]], evaluate: Evaluate, n: int, *, train: int = DEFAULT_TRAIN,
                 test: int = DEFAULT_TEST, embargo: int = 0) -> dict:
    """Optimiza en cada train, evalua en su test y une los tramos de prueba.

    ``evaluate(params, ini, fin)`` devuelve los retornos diarios de [ini, fin).
    """
    if not grid:
        raise ValueError("La rejilla de parametros no puede estar vacia")
    windows = walk_forward_windows(n, train=train, test=test, embargo=embargo)
    records: list[dict] = []
    oos: list[float] = []
    in_sample: list[float] = []
    trials = 0
    for t0, t1, s0, s1 in windows:
        scored = []
        invalid = 0
        for params in grid:
            trials += 1
            values = _returns(evaluate, params, t0, t1)
            if values is None:
                invalid += 1
                continue
            sharpe = annual_sharpe(values)
            if sharpe is not None:
                scored.append((sharpe, params))
        if not scored:
            reason = "ningun parametro con Sharpe calculable en el train"
            if invalid:
                reason += f"; {invalid} con {BAD_RETURNS}"
            records.append({"train": [t0, t1], "test": [s0, s1], "parametros": None, "sharpe_train": None,
                            "sharpe_test": None, "motivo": reason})
            continue
        best_sharpe, best = max(scored, key=lambda item: item[0])  # empate: el primero de la rejilla
        trials += 1
        returns = _returns(evaluate, best, s0, s1)
        in_sample.append(best_sharpe)
        if returns is None:
            records.append({"train": [t0, t1], "test": [s0, s1], "parametros": dict(best),
                            "sharpe_train": best_sharpe, "sharpe_test": None,
                            "motivo": f"test excluido del OOS: {BAD_RETURNS}"})
            continue
        oos.extend(returns)
        records.append({"train": [t0, t1], "test": [s0, s1], "parametros": dict(best), "sharpe_train": best_sharpe,
                        "sharpe_test": annual_sharpe(returns), "motivo": None})
    sharpe_is = sum(in_sample) / len(in_sample) if in_sample else None
    sharpe_oos = annual_sharpe(oos)
    gap = sharpe_is - sharpe_oos if sharpe_is is not None and sharpe_oos is not None else None
    avisos = ["Los umbrales de brecha son constantes sin calibrar con datos."]
    if not windows:
        avisos.append("Historia insuficiente para una ventana train + test.")
    if gap is not None and gap > GAP_WARN:
        avisos.append(f"Brecha grande entre Sharpe dentro y fuera de muestra ({gap:.2f}): posible sobreajuste.")
    if embargo:
        avisos.append(f"Embargo de {embargo} sesiones purgadas entre train y test.")
    return {"ventanas": records, "n_ventanas": len(windows), "pruebas": trials, "sharpe_is": sharpe_is,
            "sharpe_oos": sharpe_oos, "brecha": gap, "sesiones_oos": len(oos), "oos_retornos": oos,
            "embargo": embargo, "estabilidad_oos": oos_stability(oos),
            "avisos": avisos}
