"""Pure own-formula radar, separated from tenant watchlist alerts.

No downloads, persistence, LLM, notifications or look-ahead. Public market
observations must be settled and comparable before a zone can be displayed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from app.services.dca_signal_engine import ZONES, DailyBar, evaluate_series

UNIVERSE_TARGET = 1000
PAGE_SIZE = 20
# Frescura en sesiones laborables, no días naturales: el barrido usa el
# cierre asentado de ayer y el fin de semana suma 2 días naturales sin
# sesión nueva. Con 3 días naturales, un cierre de viernes caducaba el
# martes (4 días) aunque solo faltara la sesión del lunes: en producción
# eso dejaba 0 vigentes / ~900 antiguas de golpe. 3 sesiones laborables
# cubre fin de semana + un día de ingesta perdida y sigue acotando la
# antigüedad real (máx. ~6 días naturales con festivo largo).
MAX_PRICE_AGE_BUSINESS_DAYS = 3
MAX_PRICE_AGE_DAYS = MAX_PRICE_AGE_BUSINESS_DAYS


def business_days_between(start: date, end: date) -> int:
    """Sesiones laborables (lun-vie) en (start, end]; 0 si end <= start.

    Sin calendario de festivos por bolsa: un festivo cuenta como sesión
    potencial, así que la regla solo puede caducar antes, nunca después
    de lo que el mercado realmente negoció.
    """
    if end <= start:
        return 0
    days = 0
    cursor = start
    while cursor < end:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            days += 1
    return days


def is_fresh(day: date, *, as_of: date) -> bool:
    return business_days_between(day, as_of) <= MAX_PRICE_AGE_BUSINESS_DAYS
# Una caída >=95% desde el máximo (o bajo la media larga) en cierres
# ajustados es, en la práctica, un ajuste de split/dividendo dudoso o un
# valor destruido: encabezaba el ranking por profundidad (99-100%) sin ser
# una oportunidad DCA defendible. No se publica como oportunidad; se cuenta
# como excluida por precio ajustado no plausible.
MAX_PLAUSIBLE_DRAWDOWN = 0.95
# Entre el 90 % y el 95 % la caída puede ser real (valor destruido) o un
# ajuste dudoso: solo se publica como oportunidad con precio verificado
# contra una referencia independiente de la misma sesión. Sin verificar,
# encabezaba el radar como «oportunidad» con precios dudosos.
EXTREME_DRAWDOWN_REQUIRES_VERIFIED = 0.90
# Suelo penny stock, mismo criterio que los rankings de Movers
# (docs/features/MOVERS_LIQUIDITY_FILTER.md): cierre < 5 en la divisa del
# valor. Sin él, al apagar el filtro de calidad encabezaban el radar valores de céntimos con caídas
# del 90 % que no son una oportunidad DCA operable: unos céntimos de
# ruido mueven el nivel y el spread se come la aportación. En unidades
# menores de cotización (GBp/ZAc/ILA y variantes) el suelo es 500.
PENNY_PRICE_FLOOR = 5.0
_MINOR_UNIT_CODES = {'GBX', 'GBPENCE', 'PENCE', 'ZAC', 'ILA', 'ILX'}
# Sufijos cuyo proveedor cotiza en subunidad aunque la ficha declare la
# divisa principal (Londres declara GBP y cotiza en peniques GBp): sin
# esto, un cierre de 450 (peniques = 4,50 GBP, penny) pasaba el suelo
# como si fueran 450 libras.
_MINOR_UNIT_SUFFIXES = ('.L', '.JO', '.TA')
# Caída extrema verificada (p. ej. -90 %): puede ser real, pero no es una
# oportunidad DCA ordinaria ni debe encabezar el ranking por profundidad.
# Se lista marcada como extrema, detrás de las no extremas del mismo nivel
# y sin importe sugerido; la profundidad que ordena se acota (ver
# _ranking_depth) para que caer más no premie.
EXTREME_DRAWDOWN = 0.80
RANKING_DEPTH_CAP = 0.60


def is_penny_stock(row: dict) -> bool:
    """Cierre declarado por debajo del suelo penny (5, o 500 en subunidad).

    Solo juzga lo declarado: sin cierre no se inventa la exclusión (de un
    cierre corrupto ya se encarga implausible_adjusted_price). La divisa
    manda la escala: 450 GBp son 4,50 GBP (penny), 450 GBP no.
    """
    close = row.get('close')
    if isinstance(close, bool) or not isinstance(close, (int, float)):
        return False
    if not math.isfinite(close) or close <= 0:
        return False
    currency = str(row.get('currency') or '').strip().strip('.')
    ticker = str(row.get('ticker') or '').strip().upper()
    # 'GBp'/'ZAc'/'ILa' son subunidades aunque en mayúsculas parezcan la
    # divisa principal; el resto se compara sin distinción de caso. El
    # sufijo del listado manda sobre una divisa principal declarada o
    # ausente: .L/.JO/.TA cotizan en subunidad en el proveedor.
    minor = (currency in ('GBp', 'ZAc', 'ILa')
             or currency.upper() in _MINOR_UNIT_CODES
             or ticker.endswith(_MINOR_UNIT_SUFFIXES))
    return close < PENNY_PRICE_FLOOR * (100 if minor else 1)


def extreme_drawdown(row: dict) -> bool:
    """Caída >=80 % declarada: extrema aunque el precio esté verificado."""
    return _depth(row) >= EXTREME_DRAWDOWN


def summarize_quality_reasons(verdicts: list[dict | None]) -> dict:
    """Desglose por motivo del filtro de calidad, para explicarlo en llano.

    Una empresa puede caer por varios motivos a la vez: ``by_reason``
    cuenta empresas por motivo (la suma puede superar ``excluded``) y
    ``excluded``/``passed``/``evaluated`` sí forman partición exacta.
    Sin este desglose, «785 de 785 fuera por calidad» no decía si era
    liquidez, FCF, capitalización o datos ausentes.
    """
    by_reason: dict[str, int] = {}
    passed = 0
    for verdict in verdicts:
        if verdict and verdict.get('passed'):
            passed += 1
            continue
        reasons = (verdict or {}).get('reasons') or ['quality_unavailable']
        for reason in dict.fromkeys(str(r) for r in reasons):
            by_reason[reason] = by_reason.get(reason, 0) + 1
    evaluated = len(verdicts)
    return {'evaluated': evaluated, 'passed': passed,
            'excluded': evaluated - passed, 'by_reason': by_reason}


def implausible_adjusted_price(row: dict) -> bool:
    """Caída extrema o métrica imposible: el precio ajustado no es plausible.

    Solo juzga lo declarado: sin métricas no se inventa una exclusión (de eso
    se encarga el filtro de calidad/liquidez por defecto en la lectura).
    """
    for key in ('drawdown', 'sma_gap'):
        value = row.get(key)
        if value is None:
            continue
        # Métrica declarada pero imposible (bool, texto, NaN/inf): el ajuste
        # está corrupto. Antes el bool se saltaba aquí y _depth lo leía como
        # profundidad 1,0, encabezando el ranking con una caída del 100 %.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return True
        if not math.isfinite(value) or value >= MAX_PLAUSIBLE_DRAWDOWN:
            return True
        if (value >= EXTREME_DRAWDOWN_REQUIRES_VERIFIED
                and row.get('price_verified') is not True):
            return True
        # La caída desde el máximo vive en [0, 1): un valor negativo es
        # imposible con precios positivos (sma_gap sí puede ser negativo:
        # precio sobre su media larga).
        if key == 'drawdown' and value < 0:
            return True
    # Precio declarado no positivo/no finito: nunca oportunidad («0,00»).
    # Sin clave close no se inventa la exclusión (filas de diagnóstico).
    if 'close' in row and row['close'] is not None:
        close = row['close']
        if (isinstance(close, bool) or not isinstance(close, (int, float))
                or not math.isfinite(close) or close <= 0):
            return True
    return False


@dataclass(frozen=True)
class RadarPrice:
    day: date
    close: float
    adjusted_close: float | None
    currency: str | None
    source: str
    volume: float | None = None


def evaluate_candidate(
    rows: list[RadarPrice], *, as_of: date, settled_through: date,
    expected_currency: str, reference_close: float | None = None,
    reference_date: date | None = None, tolerance: float = 0.02,
) -> dict:
    """Use only explicitly settled, adjusted series; surface invalidity reasons.

    Independent same-session reference is optional for diagnostic zones but
    required to label a candidate price-verified. No provisional4X is clear.
    """
    if settled_through > as_of:
        return {"status": "invalid", "reason": "future_session"}
    usable = sorted((r for r in rows if r.day <= settled_through), key=lambda r: r.day)
    if not usable:
        return {"status": "invalid", "reason": "no_settled_prices"}
    if not is_fresh(usable[-1].day, as_of=as_of):
        # Caducada, no inválida a secas, y con la fecha del último cierre
        # asentado: sin price_date la cobertura no podía fechar el hueco
        # de frescura y contaba estas filas como inválidas.
        return {"status": "invalid", "reason": "stale",
                "price_date": usable[-1].day.isoformat()}
    if len({r.day for r in usable}) != len(usable):
        return {"status": "invalid", "reason": "duplicate_session"}
    if any(r.currency != expected_currency for r in usable):
        return {"status": "invalid", "reason": "currency_mismatch"}
    if any(not r.source or not math.isfinite(r.close) or r.close <= 0
           or r.adjusted_close is None or not math.isfinite(r.adjusted_close)
           or r.adjusted_close <= 0 for r in usable):
        return {"status": "invalid", "reason": "unverified_adjusted_series"}
    verified = (reference_date == usable[-1].day and reference_close is not None
                and math.isfinite(reference_close) and reference_close > 0)
    if verified and reference_close is not None and abs(usable[-1].close / reference_close - 1) > tolerance:
        return {"status": "invalid", "reason": "conflicting_same_session_price"}
    bars = [DailyBar(r.day, float(r.adjusted_close)) for r in usable if r.adjusted_close is not None]
    series = evaluate_series(bars, today=as_of)
    if not series:
        return {"status": "invalid", "reason": "insufficient_history"}
    confirmed = [v for v in series if v.status == "confirmed"]
    return {"status": "ok", "formula_version": "nico-v2", "price_verified": bool(verified),
            "price_date": usable[-1].day.isoformat(), "source": usable[-1].source,
            "current": series[-1].as_dict(),
            "confirmed": confirmed[-1].as_dict() if confirmed else None,
            # Separate context only: never feeds the nico-v2 level calculation.
            "daily_close_drawdown": 1 - bars[-1].close / max(
                r.adjusted_close for r in usable if r.adjusted_close is not None),
            "drawdown_basis": "maximum available adjusted daily close, not intraday high",
            "clear_price_signal": bool(verified and confirmed and confirmed[-1].level == 4 and series[-1].level == 4)}


def quality_checks(*, sector: str, funnel_passed: bool,
                   leverage: float | None, fcf_current: float | None,
                   fcf_previous: float | None, periods_comparable: bool,
                   fundamentals_age_days: int | None,
                   median_dollar_volume: float | None, volume_sessions: int,
                   market_cap_usd: float | None) -> dict:
    """Explicit conservative nonfinancial screen; missing inputs never pass.

    These are our screening thresholds, not a promise of investment return.
    Financials and REITs need a separate model, not imputed FCF criteria.
    """
    reasons = []
    if any(token in sector.casefold() for token in ('financial', 'bank', 'insurance', 'reit')):
        reasons.append('sector_model_required')
    if not funnel_passed:
        reasons.append('quality_funnel_not_passed')
    if leverage is None or not math.isfinite(leverage) or leverage >= 3:
        reasons.append('leverage_missing_or_high')
    if fundamentals_age_days is None or not 0 <= fundamentals_age_days <= 150:
        reasons.append('fundamentals_stale_or_missing')
    if not periods_comparable:
        reasons.append('fcf_periods_not_comparable')
    if (fcf_current is None or fcf_previous is None or not math.isfinite(fcf_current)
            or not math.isfinite(fcf_previous) or fcf_current <= 0 or fcf_previous <= 0
            or fcf_current <= fcf_previous):
        reasons.append('fcf_not_positive_and_growing')
    if (volume_sessions < 20 or median_dollar_volume is None
            or not math.isfinite(median_dollar_volume) or median_dollar_volume < 5_000_000):
        reasons.append('liquidity_missing_or_low')
    if market_cap_usd is None or not math.isfinite(market_cap_usd) or market_cap_usd < 1_000_000_000:
        reasons.append('market_cap_missing_or_low')
    return {'passed': not reasons, 'reasons': reasons,
            'policy': 'quality-v1: leverage<3x, comparable positive growingFCF, facts<=150d, 20sessions dollarvolume>=5MUSD, cap>=1BUSD'}


def _depth(row: dict) -> float:
    """Profundidad real de la caída: la mayor de las dos familias.

    Con ~900 de 1.000 empresas en 4X el nivel solo no discrimina y el orden
    alfabético enterraba las caídas de verdad. La profundidad cruda (caída
    desde el máximo y distancia bajo la media larga, sin ajustar) ordena
    dentro del nivel: un 4X por baja volatilidad con un 7 % bajo su media
    no va delante de un desplome del 60 %.
    """
    values = []
    for key in ('drawdown', 'sma_gap'):
        value = row.get(key)
        if (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value)):
            values.append(float(value))
    return max(values) if values else 0.0


def _ranking_depth(row: dict) -> float:
    """Profundidad que ordena, acotada: caer más allá del 60 % no premia.

    Sin acotar, el valor destruido (-90 %) encabezaba siempre su nivel y
    el radar premiaba la caída más profunda, no la oportunidad más
    defendible. La caída real se sigue mostrando en la tarjeta.
    """
    return min(_depth(row), RANKING_DEPTH_CAP)


def page_candidates(candidates: list[dict], *, page: int = 1, level: int | None = None,
                    outside_tracked: set[str] | None = None) -> dict:
    """Deterministic 20-row pages ordered by relevance, not alphabet.

    Relevancia: nivel, señal clara (4X confirmado y verificado), nivel del
    último mes confirmado, mes en curso confirmado, precio verificado,
    no-extrema antes que extrema verificada (>=80 %) y profundidad de la
    caída saturada al 60 %; el ticker solo desempata. Una caída del 92 %
    no encabeza el radar por haber caído más.
    """
    # La puerta de precio plausible también aquí: ningún llamante puede
    # encabezar la lista con caídas del 99-100 % ni precios 0,00 saltándose
    # el filtro de la ruta. La ruta ya las contó como excluidas.
    # Ticker normalizado en los dos lados: la ruta pasa los seguidos en
    # mayúsculas y un ticker guardado en minúsculas escapaba al filtro,
    # así que counts_by_level (que sí normaliza) no sumaba el total.
    tracked = None if outside_tracked is None else {str(s).upper() for s in outside_tracked}
    selected = [row for row in candidates if not implausible_adjusted_price(row)
                and not is_penny_stock(row)
                and (level is None or row.get('level') == level)
                and (tracked is None or str(row['ticker']).upper() not in tracked)]
    selected.sort(key=lambda r: (
        -int(r.get('level') or 0),
        0 if r.get('clear_price_signal') else 1,
        -int(r.get('confirmed_level') or 0),
        0 if r.get('status') == 'confirmed' else 1,
        0 if r.get('price_verified') else 1,
        # Extremas verificadas (>=80 %) detrás de las ordinarias del
        # mismo nivel: se listan marcadas, no encabezan por destruidas.
        1 if extreme_drawdown(r) else 0,
        -_ranking_depth(r),
        str(r['ticker']),
    ))
    page = max(1, page)
    # Página fuera de rango (URL guardada/compartida o el barrido encogió
    # entre visitas): antes devolvía items=[] con total>0 y la vista lo
    # leía como «sin oportunidades con estos filtros» pese a haber
    # candidatos vigentes. Se acota a la última página con filas y se
    # declara esa página, nunca una vacía fingiendo un vacío real.
    last_page = max(1, (len(selected) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, last_page)
    return {'page': page, 'page_size': PAGE_SIZE, 'total': len(selected),
            'items': selected[(page - 1) * PAGE_SIZE:page * PAGE_SIZE],
            'has_more': page * PAGE_SIZE < len(selected)}


def explain_candidate(price: dict, quality: dict) -> dict:
    """Own transparent verdict; never equate a price zone with business quality."""
    if price.get('status') != 'ok':
        return {'clear_opportunity': False,
                'reasons': [price.get('reason', 'price_unavailable')]}
    current = price['current']
    confirmed = price.get('confirmed')
    reasons = []
    if not price.get('price_verified'):
        reasons.append('independent_price_reference_missing')
    if not confirmed or confirmed.get('level') != 4:
        reasons.append('last_confirmed_month_not_4x')
    if current.get('level') != 4:
        reasons.append('latest_settled_close_no_longer_4x')
    if not quality.get('passed'):
        reasons.extend(quality.get('reasons') or ['quality_unavailable'])
    return {'clear_opportunity': not reasons, 'reasons': reasons,
            'formula': 'nico-v2', 'confirmed': confirmed, 'current': current,
            'notice': 'Decision support, not an automatic purchase or investment advice.'}


def radar_day(value: object, *, through: date) -> date | None:
    """A market day is a canonical YYYY-MM-DD, never a timestamp or a future date."""
    if not isinstance(value, str):
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return day if day.isoformat() == value and day <= through else None


def snapshot_at(payload: object, *, scan_day: date, as_of: date) -> dict:
    """Revalidate a stored signal without refreshing its market date or mutating it.

    A scan can be three business days old and itself have used a
    three-business-day-old close. Only the original price day can
    establish freshness at read time.
    """
    if not isinstance(payload, dict) or payload.get("status") not in ("ok", "invalid"):
        return {"status": "invalid"}
    if payload["status"] == "invalid":
        return payload
    if not is_fresh(scan_day, as_of=as_of):
        return {"status": "stale", "reason": "stale_scan"}
    price_day = radar_day(payload.get("price_date"), through=scan_day)
    current = payload.get("current")
    if (scan_day > as_of or price_day is None or not isinstance(current, dict)
            or current.get("signal_date") != payload["price_date"]
            or current.get("status") not in (None, "confirmed", "forming")
            or current.get("close_kind", "close") != "close"):
        return {"status": "invalid", "reason": "inconsistent_session"}
    close = current.get("close")
    level = current.get("level")
    if (not isinstance(close, (float, int)) or isinstance(close, bool)
            or not math.isfinite(close) or close <= 0
            or type(level) is not int or level not in ZONES):
        return {"status": "invalid", "reason": "invalid_price_signal"}
    if not is_fresh(price_day, as_of=as_of):
        return {"status": "stale", "reason": "stale_price"}
    # A bad historical month cannot invalidate today's close or promote
    # a forming signal to a verified 4X. Never rewrite the stored snapshot.
    confirmed = payload.get("confirmed")
    if confirmed is not None:
        day = radar_day(confirmed.get("signal_date"), through=price_day) if isinstance(confirmed, dict) else None
        if (day is None or confirmed.get("period", day.isoformat()[:7]) != day.isoformat()[:7]
                or confirmed.get("status", "confirmed") != "confirmed"
                or type(confirmed.get("level")) is not int or confirmed["level"] not in ZONES):
            return {**payload, "confirmed": None, "clear_price_signal": False}
    if payload.get("clear_price_signal") and not (
        payload.get("price_verified") is True and level == 4 and confirmed and confirmed["level"] == 4
    ):
        return {**payload, "clear_price_signal": False}
    return payload


def signal_change(current: dict, previous_snapshot: dict | None) -> dict:
    """Changes need a prior persisted scan, not a forming-vs-confirmed comparison."""
    if not previous_snapshot:
        return {'status': 'history_pending', 'changed': None}
    if (current.get('status') != 'ok' or previous_snapshot.get('status') != 'ok'
            or current.get('formula_version') != previous_snapshot.get('formula_version')
            or not current.get('formula_version')):
        return {'status': 'not_comparable', 'changed': None}
    if current['price_date'] <= previous_snapshot['price_date']:
        return {'status': 'not_newer', 'changed': None}
    before = previous_snapshot['current']['level']
    after = current['current']['level']
    return {'status': 'compared', 'changed': before != after,
            'from_level': before, 'to_level': after,
            'since_price_date': previous_snapshot['price_date']}
