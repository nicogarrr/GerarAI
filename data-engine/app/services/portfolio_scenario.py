"""Escenarios de riesgo sobre la cartera real, con atribución por posición.

Amplía el simulador what-if (vender/aportar) con choques que explican el
riesgo sin tocar la cartera: divisa, concentración y tipos. Cada escenario
separa qué aporta cada posición, qué queda sin datos y qué supuesto se usó.

Contratos de honestidad:
- Las contribuciones se redondean a céntimos y el impacto total ES la suma
  de las contribuciones redondeadas: el cuadre es exacto, no aproximado.
- Una posición sin valor en divisa base es SIN_DATOS: no se le inventa
  impacto ni se cuenta como cero; baja la cobertura declarada. Y el
  impacto TOTAL solo existe con cobertura completa: con SIN_DATOS el
  titular es None (la UI pinta SIN_DATOS), porque sumar solo lo estimable
  contaría lo desconocido como cero justo en la cifra que se lee primero.
  El subtotal estimable queda en reconciliation.sum_contributions_base.
- Tipos: no existe sensibilidad WACC/duración por posición en los datos
  guardados, así que ninguna posición es estimable. Se declara SIN_DATOS
  con su motivo en vez de aplicar una duración inventada. El efectivo sí
  es estimable a impacto cero: su nominal no se revaloriza con los tipos.
- El efectivo por divisa es una fila más de la atribución (antes quedaba
  fuera y la cobertura podía decir «completa» ignorando caja en divisa
  extranjera, justo la exposición que el choque de divisa debe explicar).
- La cobertura es una cuota de exposición, no un ratio sobre el neto:
  se mide sobre la base bruta Σ|valor| (la misma del reparto entre
  posiciones y de la concentración), así que vive en [0, 100 %] también
  con cortos y deuda de margen. Sobre el total firmado salía −100 %
  con deuda (largo 150, corto −50, caja −50 en tipos), 80 % cuando lo
  estimable era el 26,7 % del bruto, y N/D con cobertura completa si
  el neto era negativo. El impacto y su % siguen sobre el neto firmado:
  eso sí es variación del patrimonio.
- Investigación, no asesoramiento financiero: un choque es un supuesto
  del usuario, no una predicción.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.valuation.currency import normalize_currency

_CENT = Decimal("0.01")
_KINDS = {"currency", "concentration", "rates"}


class ScenarioError(ValueError):
    """El escenario no se puede simular (supuesto inválido)."""


@dataclass(frozen=True)
class ScenarioPosition:
    ticker: str
    currency: str
    value_base: Decimal | None
    # Efectivo por divisa (CashBalance agregado): entra en el total y en el
    # choque de divisa como una posicion mas, pero no es «la mayor posicion»
    # en concentracion ni tiene sensibilidad a tipos que estimar.
    is_cash: bool = False


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _validate(
    kind: str,
    *,
    base_currency: str,
    shock_pct: Decimal | None,
    currency: str | None,
    shock_pp: Decimal | None,
) -> None:
    if kind not in _KINDS:
        raise ScenarioError(f"Escenario no válido: {kind!r} (currency | concentration | rates).")
    if kind == "currency":
        if not currency:
            raise ScenarioError("El choque de divisa necesita la divisa que se mueve.")
        if currency.upper() == base_currency.upper():
            raise ScenarioError(
                "La divisa base no se choca contra sí misma: elige la divisa extranjera que se deprecia o aprecia frente a la base."
            )
        if shock_pct is None or shock_pct <= -100 or shock_pct > 200:
            raise ScenarioError("El choque de divisa debe estar entre -100 % (excluido) y +200 %.")
    elif kind == "concentration":
        if shock_pct is None or shock_pct >= 0 or shock_pct <= -100:
            raise ScenarioError("La caída de la mayor posición debe estar entre -100 % (excluido) y 0 %.")
    elif shock_pp is None or shock_pp == 0 or abs(shock_pp) > 10:
        raise ScenarioError("El choque de tipos debe ser distinto de cero y de como máximo 10 puntos porcentuales.")


def build_scenario(
    positions: list[ScenarioPosition],
    *,
    kind: str,
    base_currency: str,
    shock_pct: Decimal | None = None,
    currency: str | None = None,
    shock_pp: Decimal | None = None,
) -> dict[str, Any]:
    """Atribución por posición de un choque, comparada con el caso base.

    No lee ni escribe cartera: recibe la foto actual y devuelve el impacto
    estimado posición a posición. El caso base es la cartera tal cual; el
    escenario no la modifica.
    """
    kind = kind.strip().lower()
    base = base_currency.upper()
    shocked_currency, _ = normalize_currency(currency)
    _validate(
        kind,
        base_currency=base,
        shock_pct=shock_pct,
        currency=shocked_currency,
        shock_pp=shock_pp,
    )

    known = [p for p in positions if p.value_base is not None]
    base_total = sum((_cents(p.value_base) for p in known if p.value_base is not None), Decimal("0"))
    # Base bruta de la cobertura: Σ|valor conocido|. Con cortos o deuda
    # el firmado se cancela y la cuota estimable dejaba de ser una cuota.
    known_gross = sum(
        (abs(_cents(p.value_base)) for p in known if p.value_base is not None),
        Decimal("0"),
    )
    subject: str | None = None
    subject_index: int | None = None
    if kind == "concentration" and known:
        # La mayor exposicion, tambien si es un corto (valor negativo): si
        # su precio cae, el corto gana. Se identifica la FILA, no el ticker:
        # el mismo ticker en dos carteras son dos posiciones y solo cae una.
        # El efectivo no es una posicion: no puede ser el sujeto de la caida.
        candidates = [
            i for i, p in enumerate(positions)
            if p.value_base is not None and not p.is_cash
        ]
        if candidates:
            subject_index = max(
                candidates,
                key=lambda i: abs(positions[i].value_base or Decimal("0")),
            )
            subject = positions[subject_index].ticker

    contributions: list[dict[str, Any]] = []
    estimable_value = Decimal("0")
    estimable_gross = Decimal("0")
    total_impact_decimal = Decimal("0")
    has_estimable = False
    for index, position in enumerate(positions):
        # El valor ya está en base: GBp y GBX comparten riesgo GBP, sin volver a dividir.
        exposure_currency, _ = normalize_currency(position.currency)
        value = _cents(position.value_base) if position.value_base is not None else None
        impact: Decimal | None = None
        reason: str | None = None
        if value is None:
            reason = "sin_valor_en_divisa_base"
        elif kind == "rates" and position.is_cash:
            # El nominal del efectivo no se revaloriza con los tipos (cambia
            # el interes que genera, no su valor): impacto cero por supuesto.
            impact = Decimal("0.00")
        elif kind == "rates":
            reason = "sin_sensibilidad_a_tipos_por_posicion"
        elif kind == "currency":
            impact = (
                _cents(value * (shock_pct or Decimal("0")) / Decimal("100"))
                if exposure_currency == shocked_currency
                else Decimal("0.00")
            )
        else:  # concentration: solo cae la mayor posición; el resto no se mueve
            impact = (
                _cents(value * (shock_pct or Decimal("0")) / Decimal("100"))
                if index == subject_index
                else Decimal("0.00")
            )
        if impact is not None and value is not None:
            # Totales en Decimal desde el origen, sin pasar por float: el
            # cuadre al centimo no depende de la repr de un float grande.
            has_estimable = True
            estimable_value += value
            estimable_gross += abs(value)
            total_impact_decimal += impact
        contributions.append(
            {
                "ticker": position.ticker,
                "currency": exposure_currency or position.currency,
                "value_base": float(value) if value is not None else None,
                "weight": float(value / base_total) if value is not None and base_total > 0 else None,
                "impact_base": float(impact) if impact is not None else None,
                "impact_pct_of_portfolio": (
                    float(impact / base_total) if impact is not None and base_total > 0 else None
                ),
                "scenario_value_base": (
                    float(value + impact) if value is not None and impact is not None else None
                ),
                "estimable": impact is not None,
                "is_cash": position.is_cash,
                "label": "INFERIDO" if impact is not None else "SIN_DATOS",
                "reason": reason,
            }
        )
    # Lo que explica el impacto, primero; lo no estimable, al final.
    contributions.sort(
        key=lambda c: (not c["estimable"], -abs(c["impact_base"] or 0.0), c["ticker"])
    )

    estimable = [c for c in contributions if c["estimable"]]
    sin_datos = sorted({c["ticker"] for c in contributions if not c["estimable"]})
    complete = not sin_datos and bool(positions)
    estimable_impact = total_impact_decimal if has_estimable else None
    # Total solo si nada queda fuera: un parcial rotulado «total» es la
    # cifra falsa que la cobertura de al lado no desmiente al leerla.
    total_impact = estimable_impact if complete else None

    if kind == "currency":
        assumptions = [
            f"La divisa {shocked_currency} se mueve un {shock_pct} % frente a {base}; el precio en divisa nativa de cada posición no cambia.",
            "Las posiciones en otras divisas no se mueven en este escenario: su impacto es cero por supuesto, no por medición.",
        ]
    elif kind == "concentration":
        assumptions = [
            f"Solo cae la mayor posición valorada ({subject or 'sin posiciones valoradas'}) un {shock_pct} %; el resto no se mueve."
            + (" Hay posiciones sin valor en divisa base: podrían ser mayores, así que el sujeto no está probado." if sin_datos else ""),
            "Mide cuánto del riesgo es una sola posición: no es una caída de mercado ni incluye correlación con el resto.",
        ]
    else:
        assumptions = [
            f"Choque de tipos de {shock_pp} puntos porcentuales, sin aplicar: no hay sensibilidad WACC ni duración guardada por posición.",
            "Ninguna posición es estimable con los datos actuales; aplicar una duración genérica inventaría la cifra.",
        ]

    return {
        "kind": kind,
        "base_currency": base,
        "shock_pct": float(shock_pct) if shock_pct is not None else None,
        "shock_pp": float(shock_pp) if shock_pp is not None else None,
        "currency": shocked_currency if kind == "currency" else None,
        "subject_ticker": subject if kind == "concentration" else None,
        "not_persisted": True,
        "base_total_known_base": float(base_total),
        "estimable_value_base": float(estimable_value),
        "total_impact_base": float(total_impact) if total_impact is not None else None,
        "total_impact_pct": (
            float(total_impact / base_total)
            if total_impact is not None and base_total > 0
            else None
        ),
        "scenario_total_estimable_base": (
            float(estimable_value + estimable_impact) if estimable_impact is not None else None
        ),
        "coverage": {
            "estimable_value_base": float(estimable_value),
            "known_value_base": float(base_total),
            # Cuota sobre el bruto conocido (Σ|valor|), en [0, 1] siempre:
            # sobre el firmado, deuda/cortos la sacaban de ese rango o la
            # dejaban N/D con la cobertura completa (neto negativo).
            "pct_of_known_value": (
                float(estimable_gross / known_gross) if known_gross > 0 else None
            ),
            "estimable_positions": len(estimable),
            "total_positions": len(positions),
            "sin_datos": sin_datos,
            "complete": complete,
        },
        "reconciliation": {
            "sum_contributions_base": (
                float(estimable_impact) if estimable_impact is not None else None
            ),
            "total_impact_base": float(total_impact) if total_impact is not None else None,
            "difference_base": 0.0 if total_impact is not None else None,
        },
        "contributions": contributions,
        "assumptions": assumptions,
        "limitations": [
            "Escenario desechable sobre la cartera real: no modifica posiciones ni ningún dato guardado.",
            "El impacto es el del supuesto elegido, no una predicción; investigación, no asesoramiento financiero.",
            "El total conocido suma posiciones valoradas y efectivo por divisa convertido con FX guardado; lo que no tiene valor en divisa base queda SIN_DATOS y fuera del total.",
            "Sin impuestos ni costes de broker.",
        ],
    }
