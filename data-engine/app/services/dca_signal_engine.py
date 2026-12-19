"""Motor DCA por niveles (1X-4X + recortes), determinista y sin look-ahead.

Inspirado en el marco publico de DCA Optimizer (zonas mensuales 1X/2X/3X/4X de
la aportacion base, mas Light/Strong Trim). Su algoritmo es propietario y no se
replica: esta es una formula PROPIA y transparente, calibrada con el backtest de
``scripts/dca_backtest.py`` (datos reales, walk-forward, validacion cruzada por
activos). Todo se calcula sobre cierres MENSUALES construidos con cierres
diarios asentados:

* El veredicto *confirmado* de un mes lo fija su ultimo cierre diario.
* El mes en curso es *forming*: usa el ultimo cierre asentado y puede cambiar.
* Cada mes solo ve datos hasta su propio cierre (sin look-ahead).

La formula por defecto (``nico-v2``) es ``combined``: el nivel de compra es el
maximo de la familia ``sma_gap`` (distancia a la SMA larga ajustada por
volatilidad) y la familia ``drawdown`` (caida desde el maximo). Elegida por
backtest comparativo sobre el S&P 500 (499 valores, validacion temporal y
cruzada por activos): supera a ``sma_gap`` puro en todos los cortes.

El modulo es puro (sin DB ni red) para poder testearlo y backtestearlo igual
que se ejecuta en produccion.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

# Codigos de nivel. Compra: 1..4 (multiplo de la aportacion base). Recorte: -1/-2.
LEVEL_STRONG_TRIM = -2
LEVEL_LIGHT_TRIM = -1
BUY_LEVELS = (1, 2, 3, 4)

ZONES: dict[int, dict[str, str]] = {
    4: {"key": "4x", "label": "4X DCA", "zone": "Zona de compra extrema", "color": "#B400FF", "fg": "#FFFFFF"},
    3: {"key": "3x", "label": "3X DCA", "zone": "Zona de compra fuerte", "color": "#68F60F", "fg": "#000000"},
    2: {"key": "2x", "label": "2X DCA", "zone": "Zona de compra", "color": "#00AA78", "fg": "#FFFFFF"},
    1: {"key": "1x", "label": "1X DCA", "zone": "Zona de aportacion normal", "color": "#FFFFFF", "fg": "#000000"},
    LEVEL_LIGHT_TRIM: {"key": "light-trim", "label": "RECORTE LIGERO", "zone": "Zona de recorte ligero", "color": "#FF9F0A", "fg": "#000000"},
    LEVEL_STRONG_TRIM: {"key": "strong-trim", "label": "RECORTE FUERTE", "zone": "Zona de recorte fuerte", "color": "#FF193C", "fg": "#FFFFFF"},
}


@dataclass(frozen=True)
class DailyBar:
    day: date
    close: float
    low: float | None = None


@dataclass(frozen=True)
class DcaParams:
    """Umbrales de la formula. Valores por defecto = formula calibrada.

    ``signal`` elige la familia de la senal de compra:

    * ``"sma_gap"``: distancia del cierre mensual POR DEBAJO de su media simple
      de ``sma_months`` meses (``1 - cierre / SMA``; la SMA incluye el mes).
    * ``"drawdown"``: caida desde el maximo de cierres mensuales de
      ``high_lookback_months`` meses.
    * ``"combined"``: el nivel de compra es el MAXIMO de las dos familias
      (``sma_gap`` y ``drawdown``). Capta tanto caer bajo la media larga como
      desplomes desde el maximo aunque el precio siga sobre la media (p.ej.
      tras una subida parabolica). Los precios de nivel son el primero que se
      alcanzaria al caer (el mayor de cada familia). ``metrics`` declara el
      nivel de cada familia y cual fija el nivel (``binding``).

    Con ``sma_gap`` y menos de ``sma_months`` meses de historia (valores
    jovenes) se usa ``drawdown`` como respaldo declarado en ``metrics``; con
    ``combined`` la familia ``drawdown`` siempre participa, asi que no hace
    falta respaldo.
    """

    signal: str = "combined"
    sma_months: int = 30
    # Historia minima para la SMA larga: con menos de ``sma_months`` meses se
    # usa la media de los meses disponibles (>= este minimo). None = sma_months.
    sma_min_months: int | None = 12
    # Distancia bajo la SMA larga (ajustada por volatilidad) para 2X, 3X y 4X.
    gap_thresholds: tuple[float, float, float] = (0.0, 0.10, 0.20)
    # Ajuste por volatilidad: descuento_ajustado = gap / (vol / vol_ref) ** vol_beta.
    # vol = volatilidad anualizada de rentabilidades log mensuales HASTA EL MES
    # ANTERIOR (no depende del cierre del mes, asi el nivel sigue siendo un precio).
    vol_beta: float = 1.0
    vol_ref: float = 0.30
    vol_lookback_months: int = 36
    vol_min_months: int = 12
    vol_ratio_cap: float = 10.0
    # Por debajo de esta vol anualizada (serie plana, precio congelado o de
    # relleno) la vol no es fiable: no se ajusta el gap (vol_ratio = 1) en vez
    # de dividir por casi cero y fabricar un 4X.
    vol_min_reliable: float = 0.02
    # Sin 4X antes de N meses de historia (valores jovenes). None = sin limite.
    cap4_before_months: int | None = 24
    high_lookback_months: int = 36
    # Caida desde el maximo necesaria para 2X, 3X y 4X (1X es el nivel por defecto).
    dd_thresholds: tuple[float, float, float] = (0.15, 0.25, 0.40)
    # Recortes: extension sobre la SMA corta y RSI mensual.
    trim_sma_months: int = 12
    trim_light_gap: float = 0.80
    trim_strong_gap: float = 1.00
    trim_rsi_light: float = 0.0
    trim_rsi_strong: float = 75.0
    rsi_period: int = 14
    min_months: int = 12
    version: str = "nico-v2"


DEFAULT_PARAMS = DcaParams()

# Formula vigente hasta el 31-oct-2026 (sma_gap puro). Se conserva para
# comparar y para los tests de regresion del comportamiento anterior.
NICO_V1_PARAMS = DcaParams(signal="sma_gap", version="nico-v1")

# Formula provisional anterior (SMA 40m sin ajuste de volatilidad). Se conserva
# para comparar y para los tests de regresion del backtest original.
NICO_V0_PARAMS = DcaParams(
    signal="sma_gap",
    sma_months=40,
    sma_min_months=None,
    gap_thresholds=(0.0, 0.05, 0.10),
    vol_beta=0.0,
    cap4_before_months=None,
    trim_sma_months=10,
    trim_light_gap=0.25,
    trim_strong_gap=0.40,
    trim_rsi_light=75.0,
    trim_rsi_strong=85.0,
    version="nico-v0",
)


def _trailing_vol(
    closes: Sequence[float],
    i: int,
    params: DcaParams,
    log_returns: Sequence[float] | None = None,
    periods_per_year: float = 12.0,
) -> float | None:
    """Vol anualizada de rentabilidades log mensuales de los meses ANTERIORES a i.

    ``log_returns[j]`` = log(closes[j] / closes[j - 1]) ya calculado (mismo
    valor): evita recalcular los mismos logaritmos en cada mes de la serie.
    """
    start = max(1, i - params.vol_lookback_months)
    if log_returns is not None:
        rets = list(log_returns[start:i])
    else:
        rets = [math.log(closes[j] / closes[j - 1]) for j in range(start, i)]
    if len(rets) < max(2, params.vol_min_months):
        return None
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(periods_per_year)


@dataclass(frozen=True)
class MonthlyVerdict:
    period: str  # YYYY-MM
    level: int
    status: str  # "confirmed" | "forming"
    signal_date: date  # fecha del cierre diario usado
    close: float
    # "close": ``close`` es un cierre diario asentado. "live": es un precio
    # actual (p. ej. premercado) inyectado SOLO en el periodo en formacion;
    # nunca entra en meses confirmados ni se persiste como cierre.
    close_kind: str = "close"
    metrics: dict[str, float | int | str | None] = field(default_factory=dict)
    # Precio de cierre a partir del cual se entraria en cada nivel de compra
    # (solo informativo; None si el nivel no se puede expresar como precio).
    level_prices: dict[str, float | None] = field(default_factory=dict)
    touched_level: int | None = None  # nivel maximo tocado por el minimo del mes

    @property
    def zone(self) -> dict[str, str]:
        return ZONES[self.level]

    def as_dict(self) -> dict:
        data = asdict(self)
        data["signal_date"] = self.signal_date.isoformat()
        data["zone"] = self.zone
        return data


# Agrupaciones del mismo motor (tarjeta de la watchlist): la señal oficial, los
# avisos y el plan son SIEMPRE mensuales; semana/trimestre/año aplican la misma
# fórmula con los mismos umbrales contados en periodos de ese tamaño (SMA de 30
# periodos, máximo de 36...), y la vol se anualiza con los periodos del año.
PERIODS_PER_YEAR: dict[str, float] = {"week": 52.0, "month": 12.0, "quarter": 4.0, "year": 1.0}


def period_key(day: date, period: str = "month") -> str:
    """Clave ordenable del periodo de una fecha: 2026-W45, 2026-11, 2026-Q4, 2026."""
    if period == "month":
        return f"{day.year:04d}-{day.month:02d}"
    if period == "week":
        iso = day.isocalendar()
        return f"{iso[0]:04d}-W{iso[1]:02d}"
    if period == "quarter":
        return f"{day.year:04d}-Q{(day.month - 1) // 3 + 1}"
    if period == "year":
        return f"{day.year:04d}"
    raise ValueError(f"periodo desconocido: {period!r}")


def period_closes(bars: Iterable[DailyBar], period: str = "month") -> list[tuple[str, date, float, float]]:
    """Como ``monthly_closes`` para cualquier periodo: (clave, último día, cierre, mínimo)."""
    if period == "month":
        return monthly_closes(bars)
    groups: dict[str, list[DailyBar]] = {}
    for bar in sorted(bars, key=lambda b: b.day):
        if bar.close is None or not math.isfinite(bar.close) or bar.close <= 0:
            continue
        groups.setdefault(period_key(bar.day, period), []).append(bar)
    out = []
    for key in sorted(groups):
        items = groups[key]
        lows = [b.low if (b.low is not None and math.isfinite(b.low) and b.low > 0) else b.close for b in items]
        out.append((key, items[-1].day, float(items[-1].close), float(min(lows))))
    return out


def monthly_closes(bars: Iterable[DailyBar]) -> list[tuple[str, date, float, float]]:
    """Agrupa barras diarias en meses: (YYYY-MM, fecha ultimo cierre, cierre, minimo)."""
    months: dict[str, list[DailyBar]] = {}
    # La clave del mes se formatea solo al cambiar de mes (no una vez por
    # cierre diario): mismas claves, mismos grupos, mismo orden.
    current: tuple[int, int] | None = None
    bucket: list[DailyBar] = []
    for bar in sorted(bars, key=lambda b: b.day):
        if bar.close is None or not math.isfinite(bar.close) or bar.close <= 0:
            continue
        year_month = (bar.day.year, bar.day.month)
        if year_month != current:
            current = year_month
            bucket = months.setdefault(f"{year_month[0]:04d}-{year_month[1]:02d}", [])
        bucket.append(bar)
    out = []
    for key in sorted(months):
        items = months[key]
        lows = [b.low if (b.low is not None and math.isfinite(b.low) and b.low > 0) else b.close for b in items]
        out.append((key, items[-1].day, float(items[-1].close), float(min(lows))))
    return out


def _rsi_series(closes: Sequence[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    out[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period + 1, len(closes)):
        avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
        avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
        out[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def _sma(closes: Sequence[float], i: int, months: int) -> float | None:
    if months <= 0 or i + 1 < months:
        return None
    return sum(closes[i + 1 - months : i + 1]) / months


def _buy_level(dd: float, thresholds: Sequence[float]) -> int:
    level = 1
    for i, t in enumerate(thresholds):
        if dd >= t:
            level = i + 2
    return level


def _valid_current_price(value: float | None) -> bool:
    """Precio actual usable en la formula: numero finito y positivo."""
    return value is not None and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def evaluate_series(
    bars: Iterable[DailyBar],
    *,
    params: DcaParams = DEFAULT_PARAMS,
    today: date | None = None,
    month_complete: bool | None = None,
    period: str = "month",
    current_price: float | None = None,
) -> list[MonthlyVerdict]:
    """Veredicto de cada mes con historia suficiente.

    El ultimo mes es ``forming`` salvo que ``month_complete`` diga lo contrario o
    ``today`` ya este en un mes posterior al de la ultima barra.

    ``period`` (``"week"``, ``"quarter"``, ``"year"``) aplica la misma fórmula a
    cierres de ese periodo para la tarjeta de la watchlist; por defecto
    ``"month"``, la señal oficial (idéntica a antes).

    ``current_price`` es un precio actual etiquetado (premercado, sesion
    regular o post) que entra SOLO como cierre provisional del periodo en
    formacion: sustituye al ultimo cierre asentado si el periodo ya existe o
    abre el periodo nuevo cuando la historia aun no llega a el (p. ej. dia 1
    de mes en premercado). Nunca se añade como barra: los periodos
    confirmados, ``hit_rates``, ``zone_visits`` y los backtests quedan
    identicos, y los precios de nivel (umbrales) no dependen de el. El
    veredicto formado con el lleva ``close_kind="live"``. Un valor no finito
    o no positivo se ignora (la formula sigue con cierres).
    """
    # Truncate daily observations before grouping: a later candle in the same
    # period must not replace the close/low available on the requested day.
    # This also prevents a future period from suppressing today's live quote.
    if today is not None:
        bars = (bar for bar in bars if bar.day <= today)
    months = period_closes(bars, period)
    periods_per_year = PERIODS_PER_YEAR[period]
    live_period: str | None = None
    if _valid_current_price(current_price) and today is not None:
        live_key = period_key(today, period)
        price = float(current_price)
        assert price > 0  # garantizado por _valid_current_price
        if months and months[-1][0] == live_key:
            key, _day, _close, low = months[-1]
            months[-1] = (key, today, price, min(low, price))
            live_period = key
        elif not months or live_key > months[-1][0]:
            months = [*months, (live_key, today, price, price)]
            live_period = live_key
    if not months:
        return []
    closes = [m[2] for m in months]
    rsi = _rsi_series(closes, params.rsi_period)
    # Rentabilidades log mensuales una vez por serie (antes, de nuevo en cada
    # mes para su ventana de volatilidad). Los cierres mensuales son > 0.
    log_returns = [0.0] + [math.log(closes[j] / closes[j - 1]) for j in range(1, len(closes))]
    verdicts: list[MonthlyVerdict] = []
    last_index = len(months) - 1
    if live_period is not None:
        month_complete = False
    elif month_complete is None:
        if today is None:
            month_complete = False
        else:
            last_key = months[-1][0]
            month_complete = period_key(today, period) > last_key
    for i, (key, day, close, low) in enumerate(months):
        if i + 1 < params.min_months:
            continue
        prev_window = closes[max(0, i + 1 - params.high_lookback_months) : i]
        high = max([*prev_window, close])
        dd = 1.0 - close / high
        prev_high = max(prev_window) if prev_window else close
        min_sma = params.sma_min_months or params.sma_months
        n_sma = min(params.sma_months, i + 1)
        long_sma = _sma(closes, i, n_sma) if n_sma >= min_sma else None
        long_gap = (1.0 - close / long_sma) if long_sma else None
        if not params.vol_beta:
            vol = None
        elif period == "month":
            vol = _trailing_vol(closes, i, params, log_returns)
        else:
            vol = _trailing_vol(closes, i, params, log_returns, periods_per_year)
        vol_ratio = 1.0
        if vol is not None:
            if vol >= params.vol_min_reliable:
                vol_ratio = min(max(vol / params.vol_ref, 1e-9), params.vol_ratio_cap)
        scale = vol_ratio**params.vol_beta if params.vol_beta else 1.0
        adj_gap = (long_gap / scale) if long_gap is not None else None
        # Familia drawdown: siempre se calcula (metricas y, en "combined", senal).
        dd_level = _buy_level(dd, params.dd_thresholds)
        # Con el maximo previo: si el mes cierra por encima, el maximo sube
        # con el y el nivel es 1X.
        dd_prices = {
            f"{n}x": round(prev_high * (1.0 - t), 6)
            for n, t in zip((2, 3, 4), params.dd_thresholds, strict=True)
        }
        dd_touched = _buy_level(1.0 - low / max(prev_high, low), params.dd_thresholds)
        # Familia sma_gap: solo con SMA larga disponible.
        sma_level: int | None = None
        sma_prices: dict[str, float | None] = {}
        sma_touched: int | None = None
        sma_available = long_sma is not None and params.signal in ("sma_gap", "combined")
        if sma_available:
            assert adj_gap is not None
            sma_level = _buy_level(adj_gap, params.gap_thresholds)
            # Cierre que activaria cada nivel: la SMA incluye ese mismo cierre y
            # la volatilidad solo usa meses anteriores, asi que es un precio exacto.
            prev_sum = sum(closes[i + 1 - n_sma : i])
            m = n_sma
            for n, t in zip((2, 3, 4), params.gap_thresholds, strict=True):
                need = t * scale
                price = (1.0 - need) * prev_sum / (m - 1 + need) if need < 1.0 and (m - 1 + need) > 0 else None
                sma_prices[f"{n}x"] = round(price, 6) if price and price > 0 else None
            low_sma = (prev_sum + low) / m
            sma_touched = _buy_level((1.0 - low / low_sma) / scale, params.gap_thresholds)
        if params.signal == "combined":
            # Nivel = maximo de las dos familias; precio de cada nivel = el
            # primero que se alcanzaria al caer (el mayor de cada familia).
            level = max(dd_level, sma_level or 1)
            signal_used = "combined"
            binding = (
                "drawdown"
                if sma_level is None
                else (
                    "empate"
                    if sma_level == dd_level
                    else ("drawdown" if dd_level > sma_level else "sma_gap")
                )
            )
            level_prices = {}
            for n in (2, 3, 4):
                candidates = [p for p in (sma_prices.get(f"{n}x"), dd_prices[f"{n}x"]) if p]
                level_prices[f"{n}x"] = round(max(candidates), 6) if candidates else None
            touched = max(dd_touched, sma_touched or 1)
        elif params.signal == "sma_gap" and sma_available:
            level = sma_level if sma_level is not None else 1
            signal_used = "sma_gap"
            binding = None
            level_prices = dict(sma_prices)
            touched = sma_touched if sma_touched is not None else 1
        else:
            level = dd_level
            signal_used = "drawdown"
            binding = None
            level_prices = dd_prices
            touched = dd_touched
        trim_sma = _sma(closes, i, params.trim_sma_months)
        trim_gap = (close / trim_sma - 1.0) if trim_sma else None
        r = rsi[i]
        # Sin RSI todavia (historia corta) cuenta como 0: un umbral de RSI 0
        # no exige nada y uno positivo no se cumple.
        r_val = r if r is not None else 0.0
        if level == 1 and trim_gap is not None:
            if trim_gap >= params.trim_strong_gap and r_val >= params.trim_rsi_strong:
                level = LEVEL_STRONG_TRIM
            elif trim_gap >= params.trim_light_gap and r_val >= params.trim_rsi_light:
                level = LEVEL_LIGHT_TRIM
        if params.cap4_before_months and i + 1 < params.cap4_before_months:
            # Valor joven: 4X no existe todavia. Tampoco se muestra su precio ni
            # se dice que el minimo del mes "toco 4X".
            if level == 4:
                level = 3
            touched = min(touched, 3)
            if "4x" in level_prices:
                level_prices["4x"] = None
        verdicts.append(
            MonthlyVerdict(
                period=key,
                level=level,
                status="forming" if (i == last_index and not month_complete) else "confirmed",
                signal_date=day,
                close=close,
                close_kind="live" if key == live_period else "close",
                metrics={
                    "signal": signal_used,
                    "drawdown": round(dd, 6),
                    "high": round(high, 6),
                    "sma": round(long_sma, 6) if long_sma else None,
                    "sma_gap": round(long_gap, 6) if long_gap is not None else None,
                    "sma_months_used": n_sma if long_sma else None,
                    "vol": round(vol, 6) if vol is not None else None,
                    "vol_ratio": round(vol_ratio, 6),
                    "adj_gap": round(adj_gap, 6) if adj_gap is not None else None,
                    "trim_sma_gap": round(trim_gap, 6) if trim_gap is not None else None,
                    "rsi": round(r, 4) if r is not None else None,
                    "months_of_history": i + 1,
                    **(
                        {
                            "level_sma_gap": sma_level,
                            "level_drawdown": dd_level,
                            "binding": binding,
                        }
                        if signal_used == "combined"
                        else {}
                    ),
                },
                level_prices=level_prices,
                touched_level=touched if touched > max(level, 1) else None,
            )
        )
    return verdicts


# --- Techo por margen de seguridad (valoración) ---------------------------
#
# El nivel técnico mira el precio contra su historia; sin contraste con el
# valor, una caída desde un máximo burbuja daba 4X «compra extrema» con el
# precio todavía por encima del valor esperado (margen negativo): dos
# señales de la misma app diciendo lo contrario. Los umbrales son los del
# proveedor de niveles por valoración (valuation_level_provider: 20/35/50 %
# de margen para 2X/3X/4X, decisión de producto 2026-12-07); un test fija
# que coinciden. El techo solo RECORTA el nivel de compra, nunca lo sube ni
# toca recortes, y sin margen conocido (índice, sin tesis) no se inventa:
# el DCA técnico sigue como hasta ahora y la ausencia queda en métricas
# solo cuando quien llama declara que lo buscó.
VALUATION_MARGIN_THRESHOLDS: tuple[float, float, float] = (0.20, 0.35, 0.50)


def margin_cap_level(margin: float | None) -> int | None:
    """Nivel máximo que sostiene un margen (V-P)/V, o None sin margen."""
    if margin is None or isinstance(margin, bool):
        return None
    try:
        value = float(margin)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    level = 1
    for index, threshold in enumerate(VALUATION_MARGIN_THRESHOLDS):
        if value >= threshold:
            level = index + 2
    return level


def cap_verdict_by_margin(
    verdict: MonthlyVerdict,
    margin: float | None,
    *,
    source: str | None = None,
    publishable: bool | None = None,
) -> MonthlyVerdict:
    """Veredicto con el nivel de compra techado por el margen conocido.

    El nivel técnico queda en ``metrics.technical_level`` y el margen y su
    techo viajan en métricas: la tarjeta y el aviso enseñan por qué un
    4X técnico sale 1X, no un nivel cambiado en silencio. ``touched_level``
    se techa igual: el mínimo del mes no «tocó 4X» si el margen no lo
    sostiene.
    """
    cap = margin_cap_level(margin)
    if cap is None or verdict.level < 1:
        return verdict
    metrics = {
        **verdict.metrics,
        "valuation_margin": round(float(margin), 6),  # type: ignore[arg-type]
        "valuation_cap_level": cap,
        "technical_level": verdict.level,
    }
    if source:
        metrics["valuation_source"] = source
    if publishable is not None:
        metrics["valuation_publishable"] = bool(publishable)
    level = min(verdict.level, cap)
    touched = verdict.touched_level
    if touched is not None:
        touched = min(touched, cap)
        if touched <= max(level, 1):
            touched = None
    return replace(verdict, level=level, metrics=metrics, touched_level=touched)


def cap_verdict_by_fair_value(
    verdict: MonthlyVerdict,
    reading: Mapping[str, object] | None,
    *,
    settled_price: float | None,
    live_price: float | None,
    currency: str | None,
) -> MonthlyVerdict:
    """Share the official cap, using the quote basis that produced the verdict."""
    if not reading or reading.get("stale") or reading.get("quarantined") or not currency:
        return verdict
    value = reading.get("value")
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        return verdict
    price = live_price if verdict.close_kind == "live" else settled_price
    if price is None or isinstance(price, bool) or not math.isfinite(price) or price <= 0:
        return verdict
    value_currency = str(reading.get("currency") or "").strip()
    if currency == "GBp" and value_currency == "GBP":
        price /= 100.0
    elif currency != value_currency:
        return verdict
    return cap_verdict_by_margin(
        verdict,
        (value - price) / value,
        source=str(reading.get("source") or "") or None,
        publishable=bool(reading.get("publishable")),
    )


def current_verdict(
    bars: Iterable[DailyBar],
    *,
    params: DcaParams = DEFAULT_PARAMS,
    today: date | None = None,
    verdicts: Sequence[MonthlyVerdict] | None = None,
    current_price: float | None = None,
) -> MonthlyVerdict | None:
    """Veredicto mas reciente (normalmente el del mes en formacion).

    ``verdicts``: la salida de ``evaluate_series`` con las MISMAS barras,
    parametros y fecha, si el llamante ya la tiene (evita recalcularla).
    ``current_price`` solo se usa cuando no se pasan ``verdicts`` ya hechos.
    """
    if verdicts is None:
        series = evaluate_series(bars, params=params, today=today, current_price=current_price)
    else:
        series = verdicts
    return series[-1] if series else None


HIT_RATE_HORIZONS: tuple[int, ...] = (3, 6, 12, 24, 36)
HIT_RATE_GROUPS: tuple[tuple[str, str, tuple[int, ...]], ...] = (
    ("2x-4x", "Todos 2X–4X", (2, 3, 4)),
    ("4x", "4X DCA", (4,)),
    ("3x", "3X DCA", (3,)),
    ("2x", "2X DCA", (2,)),
)


def hit_rates(
    bars: Iterable[DailyBar],
    *,
    params: DcaParams = DEFAULT_PARAMS,
    today: date | None = None,
    horizons: Sequence[int] = HIT_RATE_HORIZONS,
    start: str | None = None,
    end: str | None = None,
    verdicts: Sequence[MonthlyVerdict] | None = None,
) -> dict:
    """"¿Cuántas veces estaba más arriba?" por nivel de compra (histórico).

    Solo meses CONFIRMADOS: el veredicto de cada mes usa datos hasta su cierre
    (sin look-ahead) y el resultado a N meses usa el cierre del mes i+N, que
    también debe estar cerrado. El mes en formación no entra ni como señal ni
    como resultado. Por cada grupo y horizonte: meses con dato, % con cierre
    más alto y rentabilidad media del precio (sin dividendos si las barras no
    están ajustadas). Histórico e hipotético; no predice resultados.
    """
    if verdicts is None:
        verdicts = evaluate_series(bars, params=params, today=today)
    series = [v for v in verdicts if v.status == "confirmed"]
    # ``start``/``end`` (YYYY-MM) acotan los meses CON SENAL; el resultado a N
    # meses puede caer despues de ``end`` si ese mes ya esta cerrado.
    index = {v.period: i for i, v in enumerate(series)}
    closes = [v.close for v in series]
    periods = [v.period for v in series]

    def _shift(period: str, n: int) -> str:
        y, m = int(period[:4]), int(period[5:7])
        total = y * 12 + (m - 1) + n
        return f"{total // 12:04d}-{total % 12 + 1:02d}"

    rows = []
    for key, label, levels in HIT_RATE_GROUPS:
        members = [
            i
            for i, v in enumerate(series)
            if v.level in levels and (start is None or v.period >= start) and (end is None or v.period <= end)
        ]
        cells = []
        for h in horizons:
            rets = []
            for i in members:
                j = index.get(_shift(periods[i], h))
                if j is None:
                    continue
                rets.append(closes[j] / closes[i] - 1.0)
            n = len(rets)
            cells.append(
                {
                    "horizon_months": h,
                    "months": n,
                    "pct_higher": round(sum(r > 0 for r in rets) / n, 6) if n else None,
                    "avg_return": round(sum(rets) / n, 6) if n else None,
                }
            )
        rows.append({"key": key, "label": label, "levels": list(levels), "signal_months": len(members), "cells": cells})
    in_range = [p for p in periods if (start is None or p >= start) and (end is None or p <= end)]
    return {
        "months_completed": len(in_range),
        "first_period": in_range[0] if in_range else None,
        "last_period": in_range[-1] if in_range else None,
        "horizons": list(horizons),
        "params_version": params.version,
        "rows": rows,
    }


# Niveles de compra que definen una «visita» a zona de oportunidad (2X-4X).
BUY_VISIT_LEVELS: tuple[int, ...] = (2, 3, 4)


def zone_visits(
    bars: Iterable[DailyBar],
    *,
    params: DcaParams = DEFAULT_PARAMS,
    today: date | None = None,
    levels: Sequence[int] = BUY_VISIT_LEVELS,
    verdicts: Sequence[MonthlyVerdict] | None = None,
) -> dict:
    """Duración de las visitas a la zona de compra (2X-4X), en meses.

    Una visita es una racha maximal de meses CONFIRMADOS con nivel en
    ``levels``. Solo las visitas COMPLETADAS (cerradas por un mes confirmado
    fuera de la zona) entran en la media: la racha que llega al último mes
    confirmado sigue abierta, se declara aparte y no cuenta. El mes en
    formación no entra (misma disciplina sin look-ahead que ``hit_rates``).
    Histórico e hipotético; no predice resultados.
    """
    if verdicts is None:
        verdicts = evaluate_series(bars, params=params, today=today)
    series = [v for v in verdicts if v.status == "confirmed"]
    forming_period = (
        verdicts[-1].period if verdicts and verdicts[-1].status == "forming" else None
    )
    wanted = {int(level) for level in levels}
    empty = {
        "available": False,
        "reason": "sin meses confirmados",
        "levels": sorted(wanted),
        "months_completed": 0,
        "first_period": None,
        "last_period": None,
        "completed_visits": 0,
        "excluded_gap_visits": 0,
        "avg_months": None,
        "max_months": None,
        "visits": [],
        "open_visit_months": None,
        "params_version": params.version,
    }
    if not series:
        return empty
    def _next(period: str) -> str:
        y, m = int(period[:4]), int(period[5:7])
        return f"{y + (m == 12):04d}-{m % 12 + 1:02d}"

    # Una racha solo demuestra meses OBSERVADOS consecutivos: si entre dos
    # meses de la visita falta un mes del historico (jun 2X, ago 2X), el hueco
    # es desconocido y la duracion no es comparable: la visita se EXCLUYE de
    # la media y se cuenta en ``excluded_gap_visits``; nunca se une a traves
    # del hueco. Igual para la visita abierta: con hueco no se declara largo.
    def _has_gap(start_i: int, end_i: int) -> bool:
        return any(
            _next(series[j].period) != series[j + 1].period
            for j in range(start_i, end_i)
        )

    visits: list[dict] = []
    excluded_gap = 0
    run_start: int | None = None
    for i, verdict in enumerate(series):
        if verdict.level in wanted:
            if run_start is None:
                run_start = i
        elif run_start is not None:
            if _has_gap(run_start, i):  # incluye la adyacencia con el mes que cierra
                excluded_gap += 1
            else:
                visits.append({
                    "start": series[run_start].period,
                    "end": series[i - 1].period,
                    "months": i - run_start,
                })
            run_start = None
    if run_start is None:
        open_months = None
    else:
        # La racha abierta solo declara largo si llega CONTIGUA al mes en
        # formacion: con un mes ausente en medio (jun 2X, jul sin dato, ago
        # 2X en formacion) no se sabe si la visita sigue viva o se cerro en
        # el hueco, asi que se excluye igual que las completadas con gap.
        reaches_present = forming_period is None or _next(series[-1].period) == forming_period
        if _has_gap(run_start, len(series) - 1) or not reaches_present:
            open_months = None
            excluded_gap += 1
        else:
            open_months = len(series) - run_start
    lengths = [visit["months"] for visit in visits]
    avg = None
    if lengths:
        avg = float(
            (Decimal(sum(lengths)) / Decimal(len(lengths))).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        )
    return {
        "available": True,
        "reason": None,
        "levels": sorted(wanted),
        "months_completed": len(series),
        "first_period": series[0].period,
        "last_period": series[-1].period,
        "completed_visits": len(visits),
        "excluded_gap_visits": excluded_gap,
        "avg_months": avg,
        "max_months": max(lengths) if lengths else None,
        "visits": visits,
        "open_visit_months": open_months,
        "params_version": params.version,
    }
