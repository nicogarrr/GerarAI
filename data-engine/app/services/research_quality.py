"""Calidad de investigación: dispersión, expectativas, directivos y diffs.

Funciones puras (solo stdlib) que añaden contexto verificable a piezas ya
existentes sin cambiar ninguna señal ni inventar datos:

- Comparables: cuartiles/IQR, percentil del objetivo y alineación de
  periodos. Una mediana sin dispersión ni periodo mezcla ejercicios
  distintos y presenta como sólido un grupo heterogéneo.
- Expectativas implícitas: clasificación del hueco entre el crecimiento
  que descuenta el precio y el histórico, con guarda de finitud.
- Directivos: resumen de historial (dilución compuesta solo con años
  consecutivos y misma base, SBC/ingresos mediano, flujo insider) y
  completitud de la evidencia. No es una nota de calidad directiva.
- Cambios documentales: señales de triaje (cifras nuevas/retiradas,
  inversión de negación, similitud) para ordenar la lectura. Nunca es
  una afirmación de materialidad financiera.
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from statistics import median
from typing import Any

# ---------------------------------------------------------------- comparables


def _quantile(sorted_values: list[Decimal], q: float) -> Decimal:
    """Cuantil con interpolación lineal (método inclusivo, como numpy)."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[int(pos)]
    frac = Decimal(str(pos - lo))
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * frac


def _period_year(period: Any) -> int | None:
    match = re.match(r"\s*(\d{4})", str(period or ""))
    return int(match.group(1)) if match else None


def peer_benchmark_quality(
    peer_values: list[Decimal],
    target_value: Decimal | None,
    *,
    peer_periods: list[Any] | None = None,
    target_period: Any = None,
    min_sample: int = 3,
) -> dict[str, Any]:
    """Dispersión y alineación temporal de un benchmark de comparables.

    Con muestra insuficiente devuelve los campos a None y el motivo: la
    dispersión de n<3 es tan engañosa como la mediana de n<3.
    """
    values = sorted(v for v in peer_values if v.is_finite())
    years = sorted({y for y in (_period_year(p) for p in peer_periods or []) if y})
    target_year = _period_year(target_period)
    period_spread = (years[-1] - years[0]) if len(years) > 1 else (0 if years else None)
    warnings: list[str] = []
    if period_spread is not None and period_spread >= 2:
        warnings.append(
            "Los comparables mezclan ejercicios con "
            f"{period_spread} años de diferencia; la mediana no es de un mismo periodo."
        )
    if target_year is not None and years and not (years[0] <= target_year <= years[-1]):
        warnings.append("El ejercicio del objetivo queda fuera del rango de los comparables.")
    if len(values) < min_sample:
        return {
            "peer_q1": None,
            "peer_q3": None,
            "peer_iqr": None,
            "target_percentile": None,
            "dispersion": None,
            "peer_period_years": years,
            "period_spread_years": period_spread,
            "quality_warnings": warnings,
        }
    q1, q3 = _quantile(values, 0.25), _quantile(values, 0.75)
    iqr = q3 - q1
    med = _quantile(values, 0.5)
    # Dispersión relativa robusta; con mediana ~0 el IQR absoluto manda y
    # no se finge un ratio.
    relative = float(iqr / abs(med)) if med != 0 else None
    dispersion = (
        "sin_datos" if relative is None
        else "baja" if relative <= 0.5
        else "media" if relative <= 1.5
        else "alta"
    )
    if dispersion == "alta":
        warnings.append("Dispersión alta entre comparables: la mediana resume mal al grupo.")
    percentile = None
    if target_value is not None and target_value.is_finite():
        below = sum(1 for v in values if v < target_value)
        equal = sum(1 for v in values if v == target_value)
        percentile = round(100.0 * (below + 0.5 * equal) / len(values), 1)
    return {
        "peer_q1": str(q1),
        "peer_q3": str(q3),
        "peer_iqr": str(iqr),
        "target_percentile": percentile,
        "dispersion": dispersion,
        "peer_period_years": years,
        "period_spread_years": period_spread,
        "quality_warnings": warnings,
    }


# ------------------------------------------------------- expectativas implícitas


def implied_expectations_assessment(
    implied: float | None, historical: float | None
) -> dict[str, Any] | None:
    """Clasifica el hueco precio-vs-histórico sin convertirlo en señal.

    Bandas en puntos porcentuales de crecimiento anual: el precio exige
    mucho más que el histórico solo si el hueco es grande en absoluto;
    el múltiplo sobre el histórico se omite si este es ~0 o negativo
    (un ratio ahí no significa nada).
    """
    if implied is None or historical is None:
        return None
    if not (math.isfinite(implied) and math.isfinite(historical)):
        return None
    gap_pp = (implied - historical) * 100.0
    if gap_pp <= -5.0:
        band, label = "below_history", "El precio descuenta menos crecimiento que el histórico"
    elif gap_pp < 5.0:
        band, label = "in_line", "El precio descuenta un crecimiento en línea con el histórico"
    elif gap_pp < 15.0:
        band, label = "above_history", "El precio descuenta más crecimiento que el histórico"
    else:
        band, label = "far_above_history", "El precio descuenta mucho más crecimiento que el histórico"
    multiple = (
        round(implied / historical, 2)
        if historical > 0.01 and implied > 0
        else None
    )
    return {
        "band": band,
        "label_es": label,
        "gap_pp": round(gap_pp, 1),
        "implied_vs_historical_multiple": multiple,
        "note_es": (
            "Dato informativo sobre expectativas implícitas; no es una "
            "recomendación ni cambia la señal."
        ),
    }


# ------------------------------------------------------------------ directivos


def management_track_record(
    years: list[dict[str, Any]], insider_windows: list[dict[str, Any]]
) -> dict[str, Any]:
    """Resumen de historial directivo desde la evidencia ya persistida.

    La dilución compuesta solo se calcula con años consecutivos y cambio
    conocido en todos ellos; un hueco rompe la cadena y se declara, no
    se interpola. La completitud mide evidencia disponible, no calidad.
    """
    ordered = sorted(
        (y for y in years if isinstance(y.get("year"), int)),
        key=lambda y: y["year"],
    )
    changes = [
        (y["year"], (y.get("shares_change_pct") or {}).get("value"))
        for y in ordered
    ]
    known = [(yr, v) for yr, v in changes if isinstance(v, (int, float)) and math.isfinite(v)]
    compounded = None
    compounded_years: list[int] = []
    if len(known) >= 2:
        # Cadena consecutiva más larga terminando en el año conocido mayor.
        chain = [known[-1]]
        for yr, value in reversed(known[:-1]):
            if yr == chain[0][0] - 1:
                chain.insert(0, (yr, value))
            else:
                break
        if len(chain) >= 2:
            factor = 1.0
            for _, value in chain:
                factor *= 1.0 + value / 100.0
            compounded = round((factor - 1.0) * 100.0, 1)
            compounded_years = [yr for yr, _ in chain]
    sbc_ratios = [
        v
        for y in ordered
        for v in [(y.get("sbc_revenue_pct") or {}).get("value")]
        if isinstance(v, (int, float)) and math.isfinite(v)
    ]
    insider: dict[str, Any] = {}
    for window in insider_windows:
        months = window.get("months")
        if months in (6, 12):
            insider[f"net_{months}m"] = window.get("net_value")
            insider[f"status_{months}m"] = window.get("status")
    evidence_points = sum(
        [
            bool(ordered),
            compounded is not None,
            bool(sbc_ratios),
            any(v is not None for k, v in insider.items() if k.startswith("net_")),
        ]
    )
    return {
        "years_covered": [y["year"] for y in ordered],
        "compounded_share_change_pct": compounded,
        "compounded_years": compounded_years,
        "compounded_reason": (
            None
            if compounded is not None
            else "Sin dos años consecutivos con variación de acciones verificable; no se interpola."
        ),
        "sbc_revenue_median_pct": round(float(median(sbc_ratios)), 1) if sbc_ratios else None,
        "insider": insider,
        "evidence_completeness": f"{evidence_points}/4",
        "note_es": (
            "Historial con la evidencia persistida; la completitud mide "
            "datos disponibles, no la calidad de la dirección."
        ),
    }


# --------------------------------------------------------- cambios documentales

_NUMBER = re.compile(r"\d[\d.,]*\s?%?")
_NEGATIONS = {
    "no", "not", "never", "none", "without", "sin", "nunca", "ningún",
    "ningun", "ninguna", "tampoco",
}
# Palabras que suelen acompañar a un cambio que merece lectura prioritaria.
_ATTENTION = re.compile(
    r"\b(covenant|default|breach|waiver|going concern|restat\w+|impair\w+|"
    r"litigation|lawsuit|investigation|material weakness|liquidity|"
    r"incumplimiento|impago|deterioro|litigio|investigaci\w+|liquidez|"
    r"debilidad material|empresa en funcionamiento)\b",
    re.I,
)


def _numbers(texts: list[str]) -> list[str]:
    found: list[str] = []
    for text in texts:
        for match in _NUMBER.findall(text):
            found.append(match.replace(" ", "").rstrip(".,"))
    return found


def _negations(texts: list[str]) -> int:
    return sum(
        1
        for text in texts
        for word in re.findall(r"[a-záéíóúñ]+", text.casefold())
        if word in _NEGATIONS
    )


def document_change_signals(
    before_texts: list[str], after_texts: list[str]
) -> dict[str, Any]:
    """Señales de triaje de un cambio textual: ordenan lectura, no juzgan.

    ``priority`` alta exige una señal dura (inversión de negación o
    vocabulario de atención nuevo); cambiar solo la redacción con las
    mismas cifras queda en baja, que es donde el diff crudo más ruido
    genera.
    """
    before_numbers, after_numbers = _numbers(before_texts), _numbers(after_texts)
    new_numbers = sorted(set(after_numbers) - set(before_numbers))
    removed_numbers = sorted(set(before_numbers) - set(after_numbers))
    negation_flip = (_negations(before_texts) == 0) != (_negations(after_texts) == 0)
    attention_new = bool(
        _ATTENTION.search(" ".join(after_texts))
        and not _ATTENTION.search(" ".join(before_texts))
    )
    figures_changed = bool(new_numbers or removed_numbers)
    if negation_flip or attention_new:
        priority = "alta"
    elif figures_changed:
        priority = "media"
    else:
        priority = "baja"
    return {
        "priority": priority,
        "figures_changed": figures_changed,
        "new_figures": new_numbers[:10],
        "removed_figures": removed_numbers[:10],
        "negation_flip": negation_flip,
        "attention_terms_new": attention_new,
        "note_es": "Prioridad de lectura del cambio textual; no es materialidad financiera.",
    }
