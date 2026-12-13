"""Catálogo de índices de referencia personalizables de la cartera.

Hasta ahora la comparativa de ``/portfolio/intelligence`` era SPY a fuego:
quien invierte en MSCI World, en Europa o con renta fija se medía contra
el S&P 500 en USD sin poder elegir. Este módulo es el catálogo cerrado de
referencias elegibles y la validación de combinaciones a medida:

- **MSCI**: World (URTH), ACWI (ACWI), emergentes (EEM), Europa (IEUR) y
  eurozona (EZU), vía ETF cotizados en USD con cierre ajustado (retorno
  total con dividendos reinvertidos, antes de gastos del ETF).
- **Europeos**: EuroStoxx 50 (``^STOXX50E``) e IBEX 35 (``^IBEX``) en EUR.
  Son índices de PRECIOS: no incluyen dividendos, y eso se declara en
  ``total_return=False`` para que la UI lo diga, no se disimule.
- **Renta fija**: agregada euro (IEAG.AS, EUR), agregada global con divisa
  cubierta a EUR (AGGH.AS), agregada EE. UU. (AGG), Tesoro largo (TLT),
  corporativa (LQD) y alto rendimiento (HYG), vía ETF de retorno total.
- **Combinaciones**: presets 60/40, 80/20, 40/60, europeo 60/40,
  conservador 20/80, World+emergentes, cartera permanente y all-weather,
  más combinaciones a medida ``custom:SIMBOLO:PESO,...`` con hasta 5
  componentes del catálogo y pesos que suman 100.

Reglas honestas, sin excepciones:

- Solo símbolos del catálogo: un símbolo libre nunca llega a la fuente de
  precios (sin inyección de tickers arbitrarios).
- Pesos > 0 y suma 100 (±0,01): no se renormaliza en silencio; una
  combinación que no suma 100 se rechaza, no se «arregla».
- La mezcla se rebalancea a diario a los pesos objetivo sobre las fechas
  comunes a TODOS los componentes; si falta la serie de un componente, la
  comparativa entera queda sin datos y se nombra el componente que falta.
  Nunca se sustituye por otro ni se reparte su peso entre los demás.
- Cada componente declara su divisa de cotización: la mezcla no convierte
  divisas, y la UI avisa cuando difieren de la divisa base.

El espejo en TypeScript vive en ``lib/portfolio/benchmark-catalog.ts``;
ambos deben listar los mismos símbolos, presets y pesos.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

#: Tope de la especificación guardada en el perfil (campo de 64 caracteres).
MAX_SPEC_LENGTH = 64
#: Componentes máximos en una combinación a medida.
MAX_COMPONENTS = 5
#: Tolerancia al sumar pesos (60 + 39,995 vale; 60 + 30 no).
WEIGHT_SUM_TOLERANCE = 0.01

DEFAULT_BENCHMARK_ID = "sp500"


@dataclass(frozen=True, slots=True)
class BenchmarkComponent:
    """Un instrumento del catálogo: ETF de retorno total o índice de precios."""

    symbol: str
    label: str
    currency: str
    asset_class: str  # equity | bonds | gold | commodities | reit | cash
    region: str  # us | world | emerging | europe | eurozone | spain | global
    #: False solo en índices de precios (^STOXX50E, ^IBEX): sin dividendos.
    total_return: bool = True


COMPONENTS: dict[str, BenchmarkComponent] = {
    c.symbol: c
    for c in (
        BenchmarkComponent("SPY", "S&P 500 (SPY)", "USD", "equity", "us"),
        BenchmarkComponent("QQQ", "Nasdaq 100 (QQQ)", "USD", "equity", "us"),
        BenchmarkComponent("URTH", "MSCI World (URTH)", "USD", "equity", "world"),
        BenchmarkComponent("ACWI", "MSCI ACWI (ACWI)", "USD", "equity", "world"),
        BenchmarkComponent("EEM", "MSCI Emerging Markets (EEM)", "USD", "equity", "emerging"),
        BenchmarkComponent("IEUR", "MSCI Europe (IEUR)", "USD", "equity", "europe"),
        BenchmarkComponent("EZU", "MSCI Eurozone (EZU)", "USD", "equity", "eurozone"),
        BenchmarkComponent("VGK", "FTSE Europe (VGK)", "USD", "equity", "europe"),
        BenchmarkComponent("EFA", "MSCI EAFE (EFA)", "USD", "equity", "world"),
        BenchmarkComponent("^STOXX50E", "EuroStoxx 50", "EUR", "equity", "eurozone", False),
        BenchmarkComponent("^IBEX", "IBEX 35", "EUR", "equity", "spain", False),
        BenchmarkComponent("IEAG.AS", "Renta fija agregada euro (IEAG)", "EUR", "bonds", "eurozone"),
        BenchmarkComponent(
            "AGGH.AS", "Renta fija global cubierta a EUR (AGGH)", "EUR", "bonds", "global"
        ),
        BenchmarkComponent("AGG", "Renta fija agregada EE. UU. (AGG)", "USD", "bonds", "us"),
        BenchmarkComponent("TLT", "Tesoro EE. UU. 20+ años (TLT)", "USD", "bonds", "us"),
        BenchmarkComponent("IEF", "Tesoro EE. UU. 7-10 años (IEF)", "USD", "bonds", "us"),
        BenchmarkComponent("LQD", "Corporativa grado inversión EE. UU. (LQD)", "USD", "bonds", "us"),
        BenchmarkComponent("HYG", "Alto rendimiento EE. UU. (HYG)", "USD", "bonds", "us"),
        BenchmarkComponent("TIP", "Bonos ligados a inflación EE. UU. (TIP)", "USD", "bonds", "us"),
        BenchmarkComponent("EMB", "Deuda emergente en USD (EMB)", "USD", "bonds", "emerging"),
        BenchmarkComponent("BIL", "Letras del Tesoro 1-3 meses (BIL)", "USD", "cash", "us"),
        BenchmarkComponent("GLD", "Oro (GLD)", "USD", "gold", "global"),
        BenchmarkComponent("DBC", "Materias primas (DBC)", "USD", "commodities", "global"),
        BenchmarkComponent("VNQ", "Inmobiliario cotizado EE. UU. (VNQ)", "USD", "reit", "us"),
    )
}


@dataclass(frozen=True, slots=True)
class BenchmarkPreset:
    """Referencia elegible: un componente solo o una combinación con pesos."""

    id: str
    label: str
    #: (símbolo, peso en %) — suma 100 siempre.
    weights: tuple[tuple[str, float], ...]

    @property
    def kind(self) -> str:
        return "single" if len(self.weights) == 1 else "blend"


PRESETS: dict[str, BenchmarkPreset] = {
    p.id: p
    for p in (
        BenchmarkPreset("sp500", "S&P 500", (("SPY", 100.0),)),
        BenchmarkPreset("nasdaq100", "Nasdaq 100", (("QQQ", 100.0),)),
        BenchmarkPreset("msci_world", "MSCI World", (("URTH", 100.0),)),
        BenchmarkPreset("msci_acwi", "MSCI ACWI", (("ACWI", 100.0),)),
        BenchmarkPreset("msci_emerging", "MSCI Emerging Markets", (("EEM", 100.0),)),
        BenchmarkPreset("msci_europe", "MSCI Europe", (("IEUR", 100.0),)),
        BenchmarkPreset("msci_eurozone", "MSCI Eurozone", (("EZU", 100.0),)),
        BenchmarkPreset("eurostoxx50", "EuroStoxx 50 (precios, sin dividendos)", (("^STOXX50E", 100.0),)),
        BenchmarkPreset("ibex35", "IBEX 35 (precios, sin dividendos)", (("^IBEX", 100.0),)),
        BenchmarkPreset("renta_fija_euro", "Renta fija agregada euro", (("IEAG.AS", 100.0),)),
        BenchmarkPreset(
            "renta_fija_global_eur",
            "Renta fija global cubierta a EUR",
            (("AGGH.AS", 100.0),),
        ),
        BenchmarkPreset("renta_fija_eeuu", "Renta fija agregada EE. UU.", (("AGG", 100.0),)),
        BenchmarkPreset("tesoro_largo", "Tesoro EE. UU. largo plazo", (("TLT", 100.0),)),
        BenchmarkPreset("corporativa_eeuu", "Corporativa EE. UU.", (("LQD", 100.0),)),
        BenchmarkPreset("alto_rendimiento", "Alto rendimiento EE. UU.", (("HYG", 100.0),)),
        BenchmarkPreset("oro", "Oro", (("GLD", 100.0),)),
        BenchmarkPreset(
            "global_60_40", "Global 60/40", (("URTH", 60.0), ("IEAG.AS", 40.0))
        ),
        BenchmarkPreset(
            "global_80_20", "Global 80/20", (("URTH", 80.0), ("IEAG.AS", 20.0))
        ),
        BenchmarkPreset(
            "global_40_60", "Global 40/60", (("URTH", 40.0), ("IEAG.AS", 60.0))
        ),
        BenchmarkPreset(
            "europeo_60_40", "Europeo 60/40", (("IEUR", 60.0), ("IEAG.AS", 40.0))
        ),
        BenchmarkPreset(
            "conservador_20_80", "Conservador 20/80", (("URTH", 20.0), ("IEAG.AS", 80.0))
        ),
        BenchmarkPreset(
            "mundo_emergentes", "MSCI World + emergentes 90/10", (("URTH", 90.0), ("EEM", 10.0))
        ),
        BenchmarkPreset(
            "permanente",
            "Cartera permanente 25/25/25/25",
            (("SPY", 25.0), ("TLT", 25.0), ("GLD", 25.0), ("BIL", 25.0)),
        ),
        BenchmarkPreset(
            "all_weather",
            "All-weather 30/40/15/7,5/7,5",
            (("SPY", 30.0), ("TLT", 40.0), ("IEF", 15.0), ("GLD", 7.5), ("DBC", 7.5)),
        ),
    )
}


@dataclass(frozen=True, slots=True)
class BenchmarkSpec:
    """Referencia ya validada, lista para calcular."""

    id: str  # id del preset, o "custom"
    label: str
    kind: str  # single | blend | custom
    weights: tuple[tuple[str, float], ...]

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(symbol for symbol, _ in self.weights)

    @property
    def display_symbol(self) -> str:
        """Símbolo corto para títulos: «SPY» o «URTH 60 % + IEAG.AS 40 %»."""
        if len(self.weights) == 1:
            return self.weights[0][0]
        return " + ".join(f"{symbol} {_format_weight(weight)} %" for symbol, weight in self.weights)

    def components_payload(self) -> list[dict[str, object]]:
        out: list[dict[str, object]] = []
        for symbol, weight in self.weights:
            component = COMPONENTS[symbol]
            out.append(
                {
                    "symbol": symbol,
                    "label": component.label,
                    "weight": weight / 100.0,
                    "currency": component.currency,
                    "asset_class": component.asset_class,
                    "region": component.region,
                    "total_return": component.total_return,
                }
            )
        return out


def _format_weight(weight: float) -> str:
    return str(int(weight)) if float(weight).is_integer() else str(weight).replace(".", ",")


class BenchmarkSpecError(ValueError):
    """Especificación de referencia inválida (preset desconocido o pesos mal)."""


def parse_benchmark_spec(raw: str | None) -> BenchmarkSpec:
    """Valida ``raw`` y devuelve la referencia; ``None``/vacío = S&P 500.

    Formas aceptadas: id de preset (``msci_world``, ``global_60_40``…) o
    combinación a medida ``custom:URTH:70,IEAG.AS:30``. Todo lo demás es
    ``BenchmarkSpecError``: nunca se cae a otra referencia en silencio,
    porque medir contra un índice distinto del pedido sin decirlo es peor
    que no medir.
    """
    if raw is None or not raw.strip():
        preset = PRESETS[DEFAULT_BENCHMARK_ID]
        return BenchmarkSpec(preset.id, preset.label, preset.kind, preset.weights)
    spec = raw.strip()
    if len(spec) > MAX_SPEC_LENGTH:
        raise BenchmarkSpecError(f"referencia demasiado larga (máx. {MAX_SPEC_LENGTH})")
    preset = PRESETS.get(spec.lower())
    if preset is not None:
        return BenchmarkSpec(preset.id, preset.label, preset.kind, preset.weights)
    if not spec.lower().startswith("custom:"):
        raise BenchmarkSpecError(f"referencia desconocida: {spec}")
    weights = _parse_custom_weights(spec[len("custom:") :])
    label = "Combinación a medida (" + " + ".join(
        f"{symbol} {_format_weight(weight)} %" for symbol, weight in weights
    ) + ")"
    return BenchmarkSpec("custom", label, "custom", weights)


def _parse_custom_weights(body: str) -> tuple[tuple[str, float], ...]:
    parts = [part.strip() for part in body.split(",") if part.strip()]
    if not parts:
        raise BenchmarkSpecError("combinación a medida vacía")
    if len(parts) > MAX_COMPONENTS:
        raise BenchmarkSpecError(f"máximo {MAX_COMPONENTS} componentes")
    seen: set[str] = set()
    weights: list[tuple[str, float]] = []
    for part in parts:
        symbol, sep, weight_raw = part.rpartition(":")
        symbol = symbol.strip().upper()
        if not sep or symbol not in COMPONENTS:
            raise BenchmarkSpecError(f"componente no permitido: {symbol or part}")
        if symbol in seen:
            raise BenchmarkSpecError(f"componente repetido: {symbol}")
        seen.add(symbol)
        try:
            weight = float(weight_raw.strip().replace(",", "."))
        except ValueError as exc:
            raise BenchmarkSpecError(f"peso no numérico en {symbol}") from exc
        if not math.isfinite(weight) or weight <= 0 or weight > 100:
            raise BenchmarkSpecError(f"peso fuera de rango en {symbol}: debe ser > 0 y ≤ 100")
        weights.append((symbol, weight))
    total = sum(weight for _, weight in weights)
    if abs(total - 100.0) > WEIGHT_SUM_TOLERANCE:
        raise BenchmarkSpecError(f"los pesos suman {_format_weight(round(total, 2))} %, deben sumar 100 %")
    return tuple(weights)


def blend_daily_returns(
    spec: BenchmarkSpec, returns_by_symbol: dict[str, dict[date, float]]
) -> dict[date, float] | None:
    """Retorno diario de la mezcla, rebalanceada a diario a pesos objetivo.

    Solo fechas presentes en TODOS los componentes (calendarios EE. UU. y
    Europa no coinciden: inventar el día que falta movería la cifra). Si
    falta la serie entera de un componente devuelve ``None``: la mezcla no
    se renormaliza sin él.
    """
    series: list[tuple[float, dict[date, float]]] = []
    for symbol, weight in spec.weights:
        returns = returns_by_symbol.get(symbol)
        if not returns:
            return None
        series.append((weight / 100.0, returns))
    common = set(series[0][1])
    for _, returns in series[1:]:
        common &= returns.keys()
    return {
        day: sum(weight * returns[day] for weight, returns in series) for day in sorted(common)
    }
