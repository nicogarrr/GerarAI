"""Portfolio performance, risk, exposure and return attribution."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from operator import itemgetter, mul
from statistics import fmean, mean
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyxirr
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models import (
    CashBalance,
    Company,
    FinancialFact,
    MarketPrice,
    PortfolioDailySnapshot,
    Position,
    Transaction,
)
from app.models.entities import EtfHolding
from app.services.async_bridge import run_from_any_context
from app.services.benchmark_catalog import (
    COMPONENTS,
    BenchmarkSpec,
    blend_daily_returns,
    parse_benchmark_spec,
)
from app.services.etf_holdings import MAX_AGE_DAYS as ETF_HOLDINGS_MAX_AGE_DAYS
from app.services.etf_holdings import SOURCES as ETF_HOLDINGS_SOURCES
from app.services.portfolio_accounting_attribution import (
    LedgerEvent,
    PositionLedger,
    accounting_attribution,
)
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService, currency_key
from app.services.portfolio_ledger_service import BUY_ACTIONS, SELL_ACTIONS
from app.services.portfolio_lookthrough import consolidate_fund_symbols, portfolio_lookthrough
from app.services.portfolio_performance import MIN_DAYS_TO_ANNUALIZE, annualized_volatility
from app.services.portfolio_reconstruction_service import (
    PortfolioReconstructionService,
    is_external_transfer,
)
from app.services.portfolio_xray import portfolio_xray
from app.services.position_value import position_base_value
from app.services.price_units import price_unit_factor
from app.services.tax_report_service import (
    cash_amount,
    cash_quantity_is_canonical,
    is_cash_action,
    withholding_cost,
)
from app.valuation.currency import is_currency_code, normalize_currency

# Intervalo de búsqueda del XIRR (sin cambios desde la bisección original):
# por debajo de -99,99 % el descuento explota y por encima de +1.000 % anual
# la cifra no es una rentabilidad útil; fuera de él el estado es no_xirr_root.
XIRR_LOW = -0.9999
XIRR_HIGH = 10.0
# Malla para detectar varias raíces cuando los flujos cambian de signo más de
# una vez (más densa donde viven las rentabilidades reales).
_XIRR_SCAN_GRID = np.unique(
    np.concatenate(
        [
            np.linspace(XIRR_LOW, -0.5, 16),
            np.linspace(-0.5, 1.0, 61),
            np.linspace(1.0, XIRR_HIGH, 25),
        ]
    )
)


def _xirr_npv(cashflows: list[tuple[date, float]], origin: date, rate: float) -> float:
    return sum(value / ((1 + rate) ** ((day - origin).days / 365.0)) for day, value in cashflows)


def _bisection_xirr(cashflows: list[tuple[date, float]]) -> float | None:
    """Bisección original (referencia y red de seguridad de ``solve_xirr``)."""
    origin = min(day for day, _ in cashflows)
    low, high = XIRR_LOW, XIRR_HIGH
    if _xirr_npv(cashflows, origin, low) * _xirr_npv(cashflows, origin, high) > 0:
        return None
    middle = low
    for _ in range(200):
        middle = (low + high) / 2
        if abs(_xirr_npv(cashflows, origin, middle)) < 1e-8:
            break
        if _xirr_npv(cashflows, origin, low) * _xirr_npv(cashflows, origin, middle) <= 0:
            high = middle
        else:
            low = middle
    return middle


def _net_sign_changes(cashflows: list[tuple[date, float]]) -> int:
    by_day: dict[date, float] = defaultdict(float)
    for day, value in cashflows:
        by_day[day] += value
    signs = [value > 0 for _, value in sorted(by_day.items()) if value != 0]
    return sum(1 for previous, current in zip(signs, signs[1:], strict=False) if previous != current)


def _single_root_cell(years: np.ndarray, values: np.ndarray, rate: float) -> bool:
    """True si la malla ve UN solo cambio de signo del NPV y ``rate`` cae en él."""
    npv = (1.0 + _XIRR_SCAN_GRID)[:, None] ** (-years[None, :]) @ values
    signs = np.sign(npv)
    changes = np.nonzero(signs[:-1] * signs[1:] < 0)[0]
    if len(changes) != 1 or np.count_nonzero(signs == 0):
        return False
    index = int(changes[0])
    return bool(_XIRR_SCAN_GRID[index] <= rate <= _XIRR_SCAN_GRID[index + 1])


def solve_xirr(cashflows: list[tuple[date, float]]) -> tuple[float | None, str]:
    """Tasa XIRR (ACT/365F) en [XIRR_LOW, XIRR_HIGH] y el método que la dio.

    pyxirr (Rust) resuelve en microsegundos lo que la bisección en Python
    tardaba cientos de milisegundos con miles de flujos. El resultado es el
    mismo que el de la bisección original (test de paridad a 1e-6):

    - sin raíz en el intervalo (NPV con el mismo signo en los dos extremos)
      -> ``(None, "no_root")``, igual que antes;
    - pyxirr solo se acepta cuando la raíz es ÚNICA: un cambio de signo neto
      en los flujos (regla de los signos de Descartes), o varios cambios pero
      la malla ve una sola raíz y pyxirr cae en ella; además su tasa debe
      quedar dentro del intervalo y anular el NPV;
    - en cualquier otro caso (varias raíces, sin cambio de signo neto, error
      de pyxirr) se usa la bisección original, que elige la misma raíz que
      siempre.
    """
    origin = min(day for day, _ in cashflows)
    if _xirr_npv(cashflows, origin, XIRR_LOW) * _xirr_npv(cashflows, origin, XIRR_HIGH) > 0:
        return None, "no_root"
    sign_changes = _net_sign_changes(cashflows)
    if sign_changes >= 1:
        try:
            rate = pyxirr.xirr(
                [day for day, _ in cashflows],
                [value for _, value in cashflows],
                silent=True,
            )
        except Exception:  # noqa: BLE001 - cualquier fallo vuelve a la bisección
            rate = None
        if rate is not None and math.isfinite(rate) and XIRR_LOW < rate < XIRR_HIGH:
            years = np.array([(day - origin).days / 365.0 for day, _ in cashflows])
            values = np.array([value for _, value in cashflows])
            scale = max(1.0, float(np.abs(values).sum()))
            residual = abs(float(values @ (1.0 + rate) ** (-years)))
            if residual <= 1e-9 * scale and (sign_changes == 1 or _single_root_cell(years, values, rate)):
                return float(rate), "pyxirr"
    return _bisection_xirr(cashflows), "bisection_xirr"


# Exchange -> listing-market country. Best-effort fallback only: the owning
# fact is issuer domicile, and positions without a known exchange are grouped
# under "Unknown" rather than guessed.
EXCHANGE_COUNTRY = {
    "NASDAQ": "United States",
    "NYSE": "United States",
    "AMEX": "United States",
    "NYSEARCA": "United States",
    "LSE": "United Kingdom",
    "XETRA": "Germany",
    "FWB": "Germany",
    "BME": "Spain",
    "EPA": "France",
    "EURONEXT": "Netherlands",
    "BIT": "Italy",
    "SIX": "Switzerland",
    "STO": "Sweden",
    "TSX": "Canada",
    "TSXV": "Canada",
    "TSE": "Japan",
    "HKEX": "Hong Kong",
    "ASX": "Australia",
    "B3": "Brazil",
    "NSE": "India",
    "KRX": "South Korea",
}


# Tolerancia de frescura de las patas del retorno FX del periodo:
# cubre fin de semana y festivo corto; un dato mas viejo no se reutiliza.
_FX_LEG_TOLERANCE = timedelta(days=MAX_FX_AGE_DAYS)


def _fx_rate_with_date(
    fx_table: dict[tuple[str, str], list[tuple]],
    *,
    quote_currency: str,
    base_currency: str,
    as_of: date,
) -> tuple[date, Decimal] | None:
    """Tipo y fecha del dato en las unidades exactas de la posición."""
    if normalize_currency(quote_currency)[0] is None or normalize_currency(base_currency)[0] is None:
        return None
    point = PortfolioFXService.rate_from_table_with_provenance(
        fx_table, quote_currency=quote_currency, base_currency=base_currency,
        as_of=as_of, max_age_days=MAX_FX_AGE_DAYS,
    )
    if point is None:
        return None
    # La equivalencia de dos unidades de la misma divisa no depende de un
    # dato externo; en ese caso el conversor no devuelve fecha de cotización.
    return point["rate_date"] or as_of, point["rate"]



# Ultimo cierre estrictamente anterior al corte, una sonda por compania que
# recorre hacia atras uq_market_price_company_date (company_id, date) y para
# en la primera fila. Mismo resultado que la ventana row_number() de
# _prior_closes (ORDER BY date DESC, id DESC, rn = 1), sin ordenar toda la
# historia previa al corte: banco 300 posiciones, horizonte de 1 año,
# 221 -> 4 ms.
_PRIOR_CLOSE_LATERAL_PG = """
    SELECT m.company_id, m.date, m.adj_close
    FROM unnest(CAST(:ids AS integer[])) AS v(cid)
    CROSS JOIN LATERAL (
      SELECT company_id, date, adj_close FROM market_prices
      WHERE company_id = v.cid AND date < :cutoff
      ORDER BY date DESC, id DESC LIMIT 1) m
"""


def _prior_closes(
    db: Session, company_ids: list[int], cutoff: date, *, lateral: bool | None = None
) -> dict[int, Any]:
    """Last close strictly before ``cutoff`` per company (company_id, date, adj_close).

    PostgreSQL uses one LATERAL index probe per company; other dialects keep
    the portable window query. Both return exactly one row per company that
    has a pre-cutoff price, chosen by (date DESC, id DESC).
    """
    if not company_ids:
        return {}
    if lateral is None:
        lateral = db.get_bind().dialect.name == "postgresql"
    if lateral:
        return {
            row.company_id: row
            for row in db.execute(
                text(_PRIOR_CLOSE_LATERAL_PG),
                {"ids": sorted(set(company_ids)), "cutoff": cutoff},
            ).all()
        }
    # Last close strictly before the cutoff per company, bounded in SQL:
    # row_number() OVER (PARTITION BY company ORDER BY date DESC, id DESC)
    # = 1 returns EXACTLY one row per company, deterministic even for
    # same-date ties (the model forbids them with
    # uq_market_price_company_date since migration 0001; the window makes
    # the selection deterministic by construction, and MAX(date)+join
    # would return every tied row and pick one by undefined order). Only
    # the used columns are projected (company_id, date, adj_close); the
    # full pre-cutoff history was loaded as ORM rows before.
    ranked_prior = (
        select(
            MarketPrice.id.label("id"),
            func.row_number()
            .over(
                partition_by=MarketPrice.company_id,
                order_by=(MarketPrice.date.desc(), MarketPrice.id.desc()),
            )
            .label("rn"),
        )
        .where(MarketPrice.company_id.in_(company_ids), MarketPrice.date < cutoff)
        .subquery("bounded_prior_prices")
    )
    return {
        price.company_id: price
        for price in db.execute(
            select(MarketPrice.company_id, MarketPrice.date, MarketPrice.adj_close)
            .join(ranked_prior, ranked_prior.c.id == MarketPrice.id)
            .where(ranked_prior.c.rn == 1)
        ).all()
    }

def _live_benchmark_prices(cutoff: date, symbol: str = "SPY") -> list[Any] | None:
    """Serie ajustada desde Yahoo (gratis, ya usado en Estrés histórico), sin filas en el master.

    Una empresa global por cada ETF de referencia se colaría en listas,
    ingestas y jobs de todas las cuentas. Si Yahoo falla devuelve None y la
    comparativa queda honestamente sin datos. Solo llegan aquí símbolos del
    catálogo cerrado (``benchmark_catalog``), nunca tickers libres.
    """
    from app.services.historical_stress_service import load_history

    try:
        history = run_from_any_context(load_history(symbol), timeout=45)
    except Exception:
        return None
    rows = [
        SimpleNamespace(date=day, adj_close=Decimal(str(value)))
        for day, value in sorted(history["prices"].items())
        if day >= cutoff
    ]
    return rows or None


def _benchmark_prices(db: Session, cutoff: date, symbol: str = "SPY") -> list[Any] | None:
    """Serie de un componente: la del master si existe con precios; si no, Yahoo."""
    benchmark = db.scalar(select(Company).where(Company.ticker == symbol))
    if benchmark is not None:
        # Solo date/adj_close (como el SimpleNamespace del camino live):
        # hidratar MarketPrice entero costaba ~1250 entidades por llamada y
        # _beta y _benchmark_comparison llaman cada una (medido 2026-10-31).
        stored = list(
            db.execute(
                select(MarketPrice.date, MarketPrice.adj_close)
                .where(MarketPrice.company_id == benchmark.id, MarketPrice.date >= cutoff)
                .order_by(MarketPrice.date)
            ).all()
        )
        if stored:
            return stored
    # SPY se pide con un solo argumento: los tests históricos inyectan
    # ``_live_benchmark_prices`` con esa firma (conftest) y la comparativa
    # por defecto no debe romperse por la generalización.
    live = _live_benchmark_prices(cutoff) if symbol == "SPY" else _live_benchmark_prices(cutoff, symbol)
    if live is None and benchmark is not None:
        return []
    return live


def _benchmark_returns(
    db: Session, cutoff: date, spec: BenchmarkSpec
) -> tuple[dict[date, float] | None, list[str]]:
    """Retornos diarios NATIVOS de la referencia (compatibilidad histórica)."""
    returns, missing, _conversion = _benchmark_returns_and_conversion(
        db, cutoff, spec, base_currency=None
    )
    return returns, missing


def _benchmark_returns_and_conversion(
    db: Session, cutoff: date, spec: BenchmarkSpec, *, base_currency: str | None
) -> tuple[dict[date, float] | None, list[str], dict[str, Any]]:
    """Retornos de la referencia convertidos a la divisa base, punto a punto.

    La cartera se mide en divisa base; comparar su alfa contra un SPY en
    USD sin convertir mezclaba rentabilidad y tipo de cambio (auditoría
    15-dic-2026). Cada precio de cada componente se convierte con el FX
    en o antes de SU fecha (misma tabla y ventana de frescura que el
    resto de la cartera) y los retornos salen de precios ya en base, así
    el movimiento de divisa entra en el retorno de la referencia.

    Si falta FX para cualquier precio, NO se mezcla convertido con
    nativo: se devuelven los retornos nativos con
    ``currency_converted=False`` y el alfa/error de seguimiento quedan
    a null en ``_benchmark_comparison``. Sin ``base_currency`` (lectura
    histórica) tampoco se afirma conversión.
    """
    base = (base_currency or "").strip().upper() or None
    native_currencies = sorted({COMPONENTS[symbol].currency for symbol in spec.symbols})
    conversion: dict[str, Any] = {
        "base_currency": base,
        "native_currencies": native_currencies,
        "currency_converted": False,
        "missing_fx_currencies": [],
    }
    prices_by_symbol: dict[str, list[Any]] = {}
    missing: list[str] = []
    for symbol in spec.symbols:
        prices = _benchmark_prices(db, cutoff, symbol)
        returns = PortfolioIntelligenceService._returns(prices) if prices else {}
        if returns:
            prices_by_symbol[symbol] = prices
        else:
            missing.append(symbol)
    if missing:
        return None, missing, conversion
    native_returns = {
        symbol: PortfolioIntelligenceService._returns(prices)
        for symbol, prices in prices_by_symbol.items()
    }
    if base is None:
        return blend_daily_returns(spec, native_returns), [], conversion
    if all(currency == base for currency in native_currencies):
        conversion["currency_converted"] = True
        return blend_daily_returns(spec, native_returns), [], conversion
    fx = PortfolioFXService()
    max_price_date = max(
        row.date for prices in prices_by_symbol.values() for row in prices if row.date
    )
    table = fx.fx_table(
        db, currencies=set(native_currencies), base_currency=base, as_of_max=max_price_date
    )
    converted_returns: dict[str, dict[date, float]] = {}
    missing_fx: set[str] = set()
    for symbol, prices in prices_by_symbol.items():
        currency = COMPONENTS[symbol].currency
        if currency == base:
            converted_returns[symbol] = native_returns[symbol]
            continue
        pairs: list[tuple[date, Decimal]] = []
        for row in prices:
            if not row.adj_close or row.adj_close <= 0:
                pairs.append((row.date, Decimal("0")))
                continue
            rate = PortfolioFXService.rate_from_table(
                table,
                quote_currency=currency,
                base_currency=base,
                as_of=row.date,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                missing_fx.add(currency)
                break
            pairs.append((row.date, Decimal(str(row.adj_close)) * rate))
        else:
            converted_returns[symbol] = PortfolioIntelligenceService._returns_from_pairs(pairs)
    if missing_fx:
        conversion["missing_fx_currencies"] = sorted(missing_fx)
        return blend_daily_returns(spec, native_returns), [], conversion
    conversion["currency_converted"] = True
    return blend_daily_returns(spec, converted_returns), [], conversion


#: La clasificacion de flujo externo vive en la reconstruccion contable
#: (``is_external_transfer``): XIRR y TWR historica deben tratar la misma
#: fila igual, o una aportacion seria rentabilidad en una de las dos.
_is_external_transfer = is_external_transfer


def _external_flow(transaction: Any) -> float:
    """Flujo para el INVERSOR: una aportación es salida (-), una retirada entrada (+).

    ``deposit``/``withdrawal`` guardan el importe como quantity × price (igual
    que ``PortfolioSnapshotService._external_flows``); ``cash_misc`` de IBKR
    lo guarda con signo en ``price`` (aportación positiva).
    """
    action = (transaction.action or "").lower()
    if action in {"deposit", "withdrawal"}:
        # nosemgrep: gerarai-money-none-to-zero -- quantity/price de Transaction son NOT NULL (default 0); el `or` es defensivo
        amount = abs(float(transaction.quantity or 0) * float(transaction.price or 0))
        return -amount if action == "deposit" else amount
    return -float(cash_amount(transaction))


# Sesiones minimas para anualizar la rentabilidad (mismo umbral que la reconstruccion).
MIN_ANNUALIZATION_SESSIONS = 60


# Columnas de PortfolioIntelligenceService._closes_rows, en este orden.
CLOSES_COLUMNS = ("company_id", "date", "close", "adj_close", "source", "quote_currency")
# (fecha, adj_close) de una fila de _closes_rows, por posicion.
_CLOSE_DATE_ADJ = itemgetter(CLOSES_COLUMNS.index("date"), CLOSES_COLUMNS.index("adj_close"))


def _centre(values: np.ndarray) -> float:
    """Media de una serie de retornos para centrarla (Pearson).

    Suma compensada (math.fsum): a lo sumo 1 ulp de la media exacta. Una
    serie constante devuelve su valor tal cual, asi sus desviaciones son
    exactamente 0 y la correlacion queda N/D como siempre.
    """
    first = float(values[0])
    if bool((values == first).all()):
        return first
    return math.fsum(values.tolist()) / len(values)


def _company_lots(rows: list[tuple[Position, Company]]) -> dict[int, tuple[Company, list[Position]]]:
    groups: dict[int, tuple[Company, list[Position]]] = {}
    for position, company in rows:
        groups.setdefault(company.id, (company, []))[1].append(position)
    return groups


def _snapshot_return_currency(snapshots: list[Any], dates: set[date]) -> str | None:
    """La base de cada foto es histórica; la preferencia actual no la cambia."""
    currencies: set[str] = set()
    for i, current in enumerate(snapshots):
        if current.snapshot_date not in dates:
            continue
        # Un retorno une dos fotos: la primera puede preceder al solape.
        for point in snapshots[max(0, i - 1) : i + 1]:
            if not is_currency_code(point.base_currency, allow_subunits=False):
                return None
            currencies.add(point.base_currency.strip().upper())
    return next(iter(currencies)) if len(currencies) == 1 else None


def _static_return_currency(
    rows: list[tuple[Position, Company]],
    weights: dict[int, float],
    raw_series: dict[int, list[Any]],
    returns: dict[int, dict[date, float]],
    dates: set[date],
) -> str | None:
    """Moneda de los retornos indicativos, no del valor usado para los pesos.

    Se usan solo los pares que aportan al solape. La serie cruda conserva
    quote_currency incluso cuando se usó el cierre spot de la cola.
    """
    currencies: set[str] = set()
    for cid, (company, lots) in _company_lots(rows).items():
        if not weights.get(cid):
            continue
        active = returns[cid].keys() & dates
        if not active:
            continue
        # Filas de CLOSES_COLUMNS: fecha (1) y unidad del precio (5).
        quotes = {
            point[5]
            for previous, current in pairwise(raw_series[cid])
            if current[1] in active
            for point in (previous, current)
        }
        if None in quotes:
            # La misma regla legacy que en la reconstrucción: listado y
            # posición de acuerdo, sin inferir subunidades.
            quotes.remove(None)
            for lot in lots:
                if price_unit_factor(
                    quote_currency=None, target_currency=lot.currency, company=company
                ) is None:
                    return None
                quotes.add(lot.currency)
        if not quotes or not all(is_currency_code(unit) for unit in quotes):
            return None
        units = {normalize_currency(unit) for unit in quotes}
        if len(units) != 1:  # Tampoco se pueden dividir GBp entre GBP.
            return None
        currency, _ = units.pop()
        if currency is None:
            return None
        currencies.add(currency)
        if len(currencies) > 1:
            return None
    return next(iter(currencies), None)


def _same_return_base(comparison: dict[str, Any]) -> bool:
    return bool(
        comparison["currency_converted"]
        and comparison["base_currency"]
        and comparison["portfolio_currency"] == comparison["base_currency"]
    )


def _weights_by_ticker(
    rows: list[tuple[Position, Company]], weights: dict[int, float]
) -> dict[str, float]:
    """Peso por ticker sumando empresas que comparten símbolo.

    Dos empresas distintas pueden compartir ticker en mercados/divisas
    distintos: sobrescribir con el último lote subestimaba la exposición
    en concentración, look-through y X-ray. Cada empresa cuenta una vez
    aunque tenga lotes en varias cuentas (``weights`` ya va por empresa).
    """
    by_ticker: dict[str, float] = {}
    seen: set[int] = set()
    for _position, company in rows:
        if company.id in weights and company.id not in seen:
            seen.add(company.id)
            by_ticker[company.ticker] = by_ticker.get(company.ticker, 0.0) + weights[company.id]
    return by_ticker


def _gross_long_concentration(values_by_ticker: dict[str, float]) -> dict[str, Any]:
    """Concentración sobre el bruto de las posiciones largas (base canónica
    de Patrimonio y Riesgo): los cortos quedan fuera y top_1/top_5/HHI
    viven en [0, 1]. Sobre el total firmado, un largo 150 con un corto
    -50 daba top_1 150 % y HHI 2,5, y con total firmado ≈ 0 explotaba.
    Solo es la base de este bloque: los pesos firmados de retorno,
    volatilidad, exposiciones, X-ray y look-through no se tocan."""
    gross_long = sum(value for value in values_by_ticker.values() if value > 0)
    weights = (
        {ticker: value / gross_long for ticker, value in values_by_ticker.items() if value > 0}
        if gross_long > 0
        else {}
    )
    ranked = sorted(weights.values(), reverse=True)
    return {
        "top_1": ranked[0] if ranked else 0.0,
        "top_5": sum(ranked[:5]),
        "herfindahl": sum(weight**2 for weight in ranked),
        "weights": weights,
    }


def _complete_total(values: Iterable[Decimal | None]) -> float | None:
    total = Decimal(0)
    for value in values:
        if value is None:
            return None
        total += value
    return float(total)


def _xray_accounts(
    rows: list[tuple[Position, Company]],
    base_values: dict[int, float],
    total_value: float,
) -> dict[str, float]:
    """Peso por cuenta/fuente para la regla cuenta_unica del X-ray."""
    accounts: dict[str, float] = defaultdict(float)
    if total_value <= 0:
        return {}
    for position, _company in rows:
        if position.id in base_values:
            accounts[position.source or "manual"] += base_values[position.id] / total_value
    return dict(accounts)

class PortfolioIntelligenceService:
    def build(self, db: Session, *, years: int = 5, benchmark: str | None = None) -> dict[str, Any]:
        # Referencia elegida por el usuario (preset o combinación a medida);
        # inválida -> BenchmarkSpecError, nunca caída silenciosa a SPY.
        benchmark_spec = parse_benchmark_spec(benchmark)
        years = max(1, min(years, 20))
        # «Hoy» del usuario (Europe/Madrid), no el día UTC del servidor.
        cutoff = local_today() - timedelta(days=365 * years)
        fx = PortfolioFXService()
        # Una misma lectura de la cartera predeterminada para este build.
        # No se comparte estado entre sesiones ni se cachean tipos FX.
        portfolio = fx.portfolio(db)
        base_currency = (portfolio.base_currency if portfolio else "EUR").upper()
        rows = list(
            db.execute(select(Position, Company).join(Company, Position.company_id == Company.id)).all()
        )
        # Honest valuation: a position without a base-currency value is excluded
        # from totals/weights and reported, never silently counted as zero.
        base_values: dict[int, float] = {}
        missing_fx: list[dict[str, Any]] = []
        for position, company in rows:
            # Fuente unica P0: la regla canonica de Inicio/Cartera, no una
            # lectura manual casi-canonica. Suspendida = desconocida, el
            # ledger en otra divisa no se suma como base, la subunidad de
            # la base se respeta y cero/corto derivables entran con su
            # valor (antes el fallback exigia > 0 y salian de los pesos).
            value_base = position_base_value(position, base_currency)
            if value_base is None:
                missing_fx.append(
                    {
                        "kind": "position",
                        "ticker": company.ticker,
                        "quote_currency": position.currency,
                        "base_currency": base_currency,
                        "as_of": position.as_of.isoformat() if position.as_of else None,
                    }
                )
                continue
            base_values[position.id] = float(value_base)
        total_value = sum(base_values.values())
        # Una empresa puede estar en varias cuentas. El riesgo se mide por
        # empresa, aunque la cobertura y las exposiciones conservan cada lote.
        company_values: dict[int, float] = defaultdict(float)
        for position, company in rows:
            if position.id in base_values:
                company_values[company.id] += base_values[position.id]
        weights = {
            company_id: value / total_value if total_value > 0 else 0
            for company_id, value in company_values.items()
        }
        price_series: dict[int, list[Any]] = {company.id: [] for _, company in rows}
        held_ids = list(price_series)
        # Cierres leidos UNA vez por peticion: la reconstruccion diaria pide
        # sus cierres (empresas con operaciones desde la primera operacion)
        # y se leen de una vez junto con los de la ventana de las series;
        # antes eran dos consultas de ~390.000 filas casi iguales.
        shared: dict[str, Any] = {}

        def _closes(company_ids: list[int], since: date) -> Iterable[tuple[Any, ...]] | None:
            if not rows:
                return None
            wanted = set(company_ids)
            union = wanted | set(held_ids)
            lower = min(cutoff, since)
            shared["rows"] = self._closes_rows(db, union, lower)
            shared["window"] = [union, lower]
            # Columnas (company_id, date, close, quote_currency) de cada fila;
            # se filtra solo si la lectura comun abarca mas de lo pedido.
            columns = itemgetter(0, 1, 2, 5)
            if wanted == union and since == lower:
                return map(columns, shared["rows"])
            return [columns(row) for row in shared["rows"] if row[0] in wanted and row[1] >= since]

        reconstruction = PortfolioReconstructionService().build(db, start=cutoff, rows=rows, closes=_closes)
        if rows:
            # Lote: 1 query para todas las series (anti N+1 por posición).
            # Solo las columnas que se usan (filas ligeras con .date, .close,
            # .adj_close y .source): ~25.000 entidades ORM completas costaban
            # mas que todo el calculo.
            if "rows" in shared:
                union, lower = shared["window"]
                held = set(held_ids)
                all_prices = (
                    shared["rows"]
                    if union == held and lower == cutoff
                    else [row for row in shared["rows"] if row[0] in held and row[1] >= cutoff]
                )
            else:
                all_prices = self._closes_rows(db, held_ids, cutoff)
            # Filas de _closes_rows: por posicion (company_id = 0), no por
            # nombre; en una Row el acceso por nombre cuesta ~8x mas y son
            # ~390.000 filas por peticion.
            for price in all_prices:
                price_series.setdefault(price[0], []).append(price)
            raw_series = price_series
            price_series = {
                company_id: self._fill_trailing_spot(series) for company_id, series in price_series.items()
            }
        else:
            raw_series = {}
        # Una serie sin relleno de cola son filas de _closes_rows tal cual:
        # (fecha, adj_close) por posicion. Con relleno (filas spot al final,
        # raro) se lee por nombre como antes. Mismos valores, misma division.
        returns = {
            company_id: (
                self._returns_from_pairs(map(_CLOSE_DATE_ADJ, series))
                if series is raw_series.get(company_id)
                else self._returns(series)
            )
            for company_id, series in price_series.items()
        }
        indicative_returns = self._portfolio_returns(returns, weights)
        # Ventana COMPLETA (5 anos por defecto): con la paginacion del
        # endpoint llegaban solo las 20 sesiones mas antiguas y el TWR de la
        # ventana era el de un mes, marcado ademas como exacto.
        # Ventana completa SIN entidades ORM: solo se leen snapshot_date,
        # daily_return, base_currency, pricing_coverage y metadata_ (ver
        # _snapshot_history_is_exact, _partial_trading_day y el dict de
        # retornos). history() sigue intacto para el endpoint paginado;
        # hidratar ~1250 snapshots enteros eran ~40 de ~190 ms del build
        # (medido 2026-10-31 con 19 posiciones x 1250 dias).
        if portfolio is None:
            snapshots: list[Any] = []
        else:
            snapshots = list(
                db.execute(
                    select(
                        PortfolioDailySnapshot.snapshot_date,
                        PortfolioDailySnapshot.daily_return,
                        PortfolioDailySnapshot.base_currency,
                        PortfolioDailySnapshot.pricing_coverage,
                        PortfolioDailySnapshot.metadata_,
                    )
                    .where(
                        PortfolioDailySnapshot.portfolio_id == portfolio.id,
                        PortfolioDailySnapshot.snapshot_date >= cutoff,
                    )
                    .order_by(PortfolioDailySnapshot.snapshot_date)
                ).all()
            )
        snapshot_returns = {
            snapshot.snapshot_date: float(snapshot.daily_return)
            for snapshot in snapshots
            if snapshot.daily_return is not None
        }
        snapshot_exact = self._snapshot_history_is_exact(snapshots)
        use_reconstruction = not snapshot_exact and reconstruction.usable
        if snapshot_exact:
            portfolio_returns = snapshot_returns
        elif use_reconstruction:
            portfolio_returns = reconstruction.returns
        else:
            portfolio_returns = indicative_returns
        partial_day = self._partial_trading_day(price_series, snapshots, datetime.now(UTC))
        twr = self._compound(list(portfolio_returns.values()))
        # Una ventana corta no se anualiza, venga de snapshots, reconstruccion o
        # pesos actuales: extrapolar 1 dia (+0,99 %) a un ano daba 1097 %.
        short_annualization_window = bool(portfolio_returns) and (
            len(portfolio_returns) < MIN_ANNUALIZATION_SESSIONS
        )
        annualized_return = (
            (1 + twr) ** (252 / len(portfolio_returns)) - 1
            if portfolio_returns and twr > -1 and not short_annualization_window
            else None
        )
        # Volatilidad canónica (muestral, ddof=1), la misma del tearsheet:
        # con pstdev (ddof=0) esta superficie pintaba 15,87 % donde el
        # tearsheet pintaba 22,45 % para la misma serie [2 %, 0 %], y el
        # Sharpe salía inflado en el mismo factor sqrt(n/(n-1)).
        volatility = annualized_volatility(list(portfolio_returns.values()))
        # Sortino: el denominador es la DESVIACION DOWNSIDE sobre la muestra
        # completa, sqrt(mean(min(0, r - T)^2)), no la desviacion del subconjunto
        # de retornos negativos. Con la formula anterior, dos carteras con los
        # mismos 252 dias daban Sharpe y Sortino distintos segun cuantos
        # negativos hubiera (252 con -12% y 52 con -2% daban -12,08 y -5,82 para
        # la misma serie). Es la definicion de quantstats/stats.py.
        n_returns = len(portfolio_returns)
        downside_deviation = (
            math.sqrt(sum(min(value, 0.0) ** 2 for value in portfolio_returns.values()) / n_returns)
            * math.sqrt(252)
            if n_returns >= 2
            else None
        )
        # Sharpe: el numerador es la media aritmetica de los retornos (exceso
        # sobre el tipo sin riesgo, que aqui es 0 por no declararse), no el CAGR
        # geométrico de un unico camino realizado. El CAGR de una sola
        # realización es una muestra ruidosa de la deriva, asi que el ratio no
        # es comparable entre periodos. Es la definicion de quantstats.
        mean_return = fmean(portfolio_returns.values()) * 252 if n_returns >= 2 else None
        sharpe = mean_return / volatility if mean_return is not None and volatility not in {None, 0} else None
        sortino = (
            mean_return / downside_deviation
            if mean_return is not None and downside_deviation not in {None, 0}
            else None
        )
        drawdown = self._drawdown(portfolio_returns)
        var_95, cvar_95 = self._historical_var(portfolio_returns)
        var_99, cvar_99 = self._historical_var(portfolio_returns, confidence=0.99)
        calmar = (
            annualized_return / abs(drawdown["max_drawdown"])
            if annualized_return is not None and drawdown["max_drawdown"] not in {None, 0}
            else None
        )
        xirr, xirr_trace = self._xirr(db, rows, base_currency=base_currency)
        correlations, correlation_observations = self._correlations(returns, rows)
        benchmark_returns, missing_components, benchmark_conversion = (
            _benchmark_returns_and_conversion(
                db, cutoff, benchmark_spec, base_currency=base_currency
            )
        )
        # La conversión de la referencia no dice en qué moneda están los
        # retornos de la cartera. La reconstrucción sí convierte cada día.
        overlap = portfolio_returns.keys() & (benchmark_returns or {}).keys()
        if snapshot_exact:
            portfolio_currency = _snapshot_return_currency(snapshots, overlap)
        elif use_reconstruction:
            portfolio_currency = base_currency
        else:
            portfolio_currency = _static_return_currency(rows, weights, raw_series, returns, overlap)
        benchmark_conversion["portfolio_currency"] = portfolio_currency
        comparison = self._benchmark_comparison(
            portfolio_returns,
            benchmark_spec,
            benchmark_returns,
            missing_components,
            conversion=benchmark_conversion,
        )
        if comparison["status"] == "calculated" and not _same_return_base(comparison):
            beta, beta_trace = None, {
                "status": "currency_mismatch",
                "benchmark": benchmark_spec.display_symbol,
                "observations": comparison["observations"],
            }
        else:
            beta, beta_trace = self._beta(portfolio_returns, benchmark_spec, benchmark_returns)
        exposures = self._exposures(rows, total_value, base_values)
        attribution = self._attribution(db, rows, weights, price_series, cutoff, base_currency=base_currency)
        ledger_contribution = self._ledger_contribution(db, rows, cutoff, base_currency=base_currency)
        accounting = self._accounting_attribution(db, rows, cutoff, base_currency)
        complete_price_series = sum(len(price_series[company.id]) >= 2 for _, company in rows)
        today_ = local_today()
        horizon_coverages = [
            self._horizon_coverage(price_series.get(company.id, []), cutoff, today_)
            for _, company in rows
        ]
        positions_with_full_horizon = sum(1 for _, full in horizon_coverages if full)
        mean_horizon_coverage = (
            round(100 * fmean(share for share, _ in horizon_coverages), 1) if rows else 100.0
        )
        weights_by_ticker = _weights_by_ticker(rows, weights)
        # Concentración en la base canónica Patrimonio/Riesgo (bruto de
        # largas por empresa, cortos fuera); weights/weights_by_ticker
        # firmados siguen alimentando retorno, X-ray y look-through.
        concentration = _gross_long_concentration(
            _weights_by_ticker(
                rows,
                {company_id: value for company_id, value in company_values.items() if value > 0},
            )
        )
        # Look-through ETF/fondos: solo fondos con fuente oficial de holdings
        # (EtfHolding del emisor). Sin holdings frescos no se inventa
        # exposición: el fondo queda declarado caducado/sin_datos.
        fund_weights = consolidate_fund_symbols(
            weights_by_ticker,
            {src.yahoo_symbol: key for key, src in ETF_HOLDINGS_SOURCES.items() if src.yahoo_symbol},
        )
        held_known_funds = [ticker for ticker in fund_weights if ticker in ETF_HOLDINGS_SOURCES]
        fund_holdings: list[tuple[str, str, float, date]] = []
        if held_known_funds:
            fund_holdings = [
                (row.etf, row.ticker, float(row.weight_pct), row.as_of)
                for row in db.execute(
                    select(EtfHolding.etf, EtfHolding.ticker, EtfHolding.weight_pct, EtfHolding.as_of)
                    .where(EtfHolding.etf.in_([ticker.upper() for ticker in held_known_funds]))
                ).all()
            ]
        lookthrough = portfolio_lookthrough(
            fund_weights,
            fund_holdings,
            known_funds=ETF_HOLDINGS_SOURCES,
            today=today_,
            max_age_days=ETF_HOLDINGS_MAX_AGE_DAYS,
        )
        return {
            "as_of": today_,
            "base_currency": base_currency,
            "missing_fx": missing_fx,
            "horizon_years": years,
            "performance": {
                "twr": twr if portfolio_returns else None,
                "xirr": xirr,
                "annualized_return": annualized_return,
                "trace": xirr_trace,
                "twr_method": (
                    "daily_portfolio_snapshots"
                    if snapshot_exact
                    else (
                        (
                            "ledger_reconstruction_full_accounting"
                            if reconstruction.full_accounting
                            else "ledger_reconstruction_positions_only"
                        )
                        if use_reconstruction
                        else "static_current_weight_estimate"
                    )
                ),
                "twr_is_exact": snapshot_exact,
                "twr_period": (
                    {
                        "start": reconstruction.series[0]["date"],
                        "end": reconstruction.series[-1]["date"],
                        "sessions": len(reconstruction.returns),
                    }
                    if use_reconstruction
                    else None
                ),
                "reconstruction": reconstruction.as_dict(),
                "valuation_history": reconstruction.series if use_reconstruction else [],
            },
            "risk": {
                "max_drawdown": drawdown["max_drawdown"],
                "drawdown_series": drawdown["series"],
                "volatility": volatility,
                "sharpe": sharpe,
                "sortino": sortino,
                "var_95": var_95,
                "cvar_95": cvar_95,
                "var_99": var_99,
                "cvar_99": cvar_99,
                "calmar": calmar,
                "beta": beta,
                "beta_trace": beta_trace,
                "correlations": correlations,
                "correlation_observations": correlation_observations,
                "correlation_min_observations": PortfolioIntelligenceService.MIN_CORRELATION_OBSERVATIONS,
            },
            "concentration": concentration,
            "exposures": exposures,
            "xray": portfolio_xray(
                {"weights": weights_by_ticker},
                exposures,
                base_currency,
                lookthrough=lookthrough,
                context={
                    "accounts": _xray_accounts(rows, base_values, total_value),
                    "stale_days": {
                        company.ticker: float(max((today_ - position.as_of).days, 0))
                        for position, company in rows
                        if position.as_of is not None
                    },
                },
            ),
            "lookthrough": lookthrough,
            "attribution": attribution,
            "ledger_contribution": ledger_contribution,
            "accounting_attribution": accounting,
            "benchmark": comparison,
            "coverage": {
                "positions": len(rows),
                "positions_with_price_history": complete_price_series,
                "positions_with_full_horizon": positions_with_full_horizon,
                "price_history_window_percent": mean_horizon_coverage,
                "price_history_percent": (round(100 * complete_price_series / len(rows), 1) if rows else 100),
                "portfolio_snapshots": len(snapshots),
                "partial_trading_day": partial_day,
                "spot_tail_positions": sorted(
                    company.ticker
                    for _, company in rows
                    if any(isinstance(row, SimpleNamespace) for row in price_series.get(company.id, []))
                ),
                "snapshot_returns": len(snapshot_returns),
                "snapshot_pricing_complete": sum(
                    snapshot.pricing_coverage == Decimal("1") for snapshot in snapshots
                ),
                "limitations": (
                    []
                    if snapshot_exact or use_reconstruction
                    else [
                        "TWR uses static current weights until complete daily position and cash snapshots exist.",
                    ]
                )
                + (
                    [
                        "Historical TWR is reconstructed positions-only (no cash, margin or dividends): "
                        + ", ".join(reconstruction.accounting.get("blockers") or ["accounting incomplete"])
                        + "."
                    ]
                    if use_reconstruction and not reconstruction.full_accounting
                    else []
                )
                + ["Attribution is an evidence-aware decomposition, not transaction-lot Brinson attribution."]
                + (
                    [
                        "Price/snapshot series may include the current trading day before the 22:00 UTC close cutoff (possible partial bar; conservative approximation, not a confirmed close): daily metrics (TWR, volatility, drawdown, VaR) use it as-is."
                    ]
                    if partial_day
                    else []
                )
                + (
                    [
                        f"Annualized return not shown: only {len(portfolio_returns)} daily return(s) available (minimum {MIN_ANNUALIZATION_SESSIONS}); extrapolating a short window to a year would be misleading."
                    ]
                    if short_annualization_window
                    else []
                )
                + (
                    [
                        f"Benchmark annualized return and alpha not shown: only {comparison['observations']} overlapping daily observation(s) (minimum {MIN_ANNUALIZATION_SESSIONS}); benchmark TWR and tracking error are unaffected."
                    ]
                    if comparison.get("status") == "calculated"
                    and comparison["observations"] < MIN_ANNUALIZATION_SESSIONS
                    else []
                )
                + (
                    [
                        f"{len(missing_fx)} position(s) excluded from totals, weights and exposures: no base-currency value (missing FX)."
                    ]
                    if missing_fx
                    else []
                )
                + (
                    [
                        "Accounting attribution is incomplete (unknown components are null, never zero): see accounting_attribution.coverage.reasons. Taxes are recorded withholdings only; future capital-gains tax is not in the ledger. FX covers positions, not cash balances."
                    ]
                    if accounting["incomplete_components"]
                    else [
                        "Accounting attribution taxes are recorded withholdings only; future capital-gains tax is not in the ledger. FX covers positions, not cash balances."
                    ]
                ),
            },
        }

    @staticmethod
    def _closes_rows(db: Session, company_ids: Iterable[int], since: date) -> list[Any]:
        """Cierres de esas empresas desde ``since``, ordenados (empresa, fecha).

        Orden de columnas FIJO (``CLOSES_COLUMNS``): build lee estas filas por
        posicion (``row[0]``, ``_CLOSE_DATE_ADJ``).

        Por Core (``db.connection()``), no por la capa de resultados ORM: son
        cientos de miles de filas (300 posiciones x 5 años) y MarketPrice no es
        de tenant, asi que no hay criteria que perder. Mismas filas, mismos
        valores (Decimal), mismos nombres de columna.
        """
        return list(
            db.connection()
            .execute(
                select(*(getattr(MarketPrice, name) for name in CLOSES_COLUMNS))
                .where(MarketPrice.company_id.in_(sorted(company_ids)), MarketPrice.date >= since)
                .order_by(MarketPrice.company_id, MarketPrice.date)
            )
            .all()
        )

    @staticmethod
    def _partial_trading_day(
        price_series: dict[int, list[Any]], snapshots: list[Any], now_utc: datetime
    ) -> bool:
        """True si alguna serie incluye la barra del dia en curso (parcial).

        refresh_portfolio_prices_intraday escribe MarketPrice del dia antes
        del cierre, y el snapshot diario tambien puede ser de hoy: un retorno
        diario contra una barra abierta distorsiona TWR, volatilidad,
        drawdown y VaR de ese dia. No se excluye (es el mejor dato
        disponible) pero la cobertura lo MARCA.

        Zona y cierre: no hay calendario de mercado por instrumento en el
        backend, asi que se usa una aproximacion honesta documentada: fecha
        UTC de ``now_utc`` y corte a las 22:00 UTC. Antes del corte, una
        barra con fecha de hoy puede seguir abierta (los cierres US son
        20:00-21:00 UTC y los europeos 15:30-17:30 UTC); a partir del corte
        la barra del dia se da por completa y no se marca.
        """
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=UTC)
        cutoff = now_utc.replace(hour=22, minute=0, second=0, microsecond=0)
        if now_utc >= cutoff:
            return False
        today = now_utc.date()
        if any(series and series[-1].date >= today for series in price_series.values()):
            return True
        return any(snapshot.snapshot_date >= today for snapshot in snapshots)

    @staticmethod
    def _snapshot_history_is_exact(snapshots: list[Any]) -> bool:
        if len(snapshots) < 2:
            return False
        for previous, current in zip(snapshots, snapshots[1:]):
            if current.daily_return is None or current.pricing_coverage != Decimal("1"):
                return False
            if (current.snapshot_date - previous.snapshot_date).days > 3:
                return False
            if (current.metadata_ or {}).get("ambiguous_external_flows"):
                return False
        return snapshots[0].pricing_coverage == Decimal("1")

    @staticmethod
    def _fill_trailing_spot(series: list[Any]) -> list[Any]:
        """Las filas finales sin adj_close (precio spot de Finnhub / Yahoo intradia)
        usan `close`: tras el ultimo cierre ajustado no hay ajuste posterior que
        aplicar. Solo se rellena la COLA; un hueco interior sigue sin valor (no se
        inventa un precio ajustado entre dos cierres ajustados). Sin esto, con
        14 filas spot al final, total_return, atribucion y retornos diarios
        salian None en las 8 posiciones."""
        # Desde el final: lo normal es que la ultima fila ya sea valida y
        # basta mirar una, en vez de recorrer anos de cierres por posicion.
        last_valid = -1
        for index in range(len(series) - 1, -1, -1):
            adj_close = series[index].adj_close
            if adj_close and adj_close > 0:
                last_valid = index
                break
        if last_valid < 0 or last_valid == len(series) - 1:
            return series
        filled = list(series[: last_valid + 1])
        for row in series[last_valid + 1 :]:
            if row.close and row.close > 0:
                filled.append(
                    SimpleNamespace(date=row.date, close=row.close, adj_close=row.close, source=row.source)
                )
            else:
                filled.append(row)
        return filled

    # Tolerancia de anclaje al inicio/fin del horizonte: fines de semana y
    # festivos cortos no deben marcar una serie como "sin cubrir el horizonte".
    _HORIZON_ANCHOR_TOLERANCE = timedelta(days=10)

    @classmethod
    def _horizon_coverage(cls, series: list[Any], cutoff: date, today: date) -> tuple[float, bool]:
        """(fraccion del horizonte cubierta, cubre_todo_el_horizonte).

        `len(series) >= 2` solo dice "hay algo"; una serie de 15 sesiones en
        un horizonte de 5 anos contaba como cobertura completa. Aqui se mide
        la ventana real: tramo [primera, ultima] dentro de [cutoff, today]
        sobre la longitud del horizonte, y cobertura completa cuando la serie
        arranca a lo sumo _HORIZON_ANCHOR_TOLERANCE despues del cutoff y
        llega hasta hoy con la misma tolerancia.
        """
        horizon_days = max((today - cutoff).days, 1)
        if not series:
            return 0.0, False
        first = max(series[0].date, cutoff)
        last = min(series[-1].date, today)
        covered_days = max((last - first).days, 0)
        share = min(covered_days / horizon_days, 1.0)
        full = (
            series[0].date <= cutoff + cls._HORIZON_ANCHOR_TOLERANCE
            and series[-1].date >= today - cls._HORIZON_ANCHOR_TOLERANCE
        )
        return round(share, 4), full

    @staticmethod
    def _returns(series: list[MarketPrice]) -> dict[date, float]:
        """Retornos diarios simples, descartando los pares con precio no valido.

        `adj_close` tiene default=0 en el modelo, no NULL, asi que cualquier
        ingesta que rellene `close` pero no `adj_close` deja ceros interiores.
        Con la comprobacion solo sobre `previous`, un cero en `current`
        producia `0/prev - 1` = -1,0: un dia de -100% que se colaba en todas las
        metricas. Con 500 observaciones, un solo cero llevaba la TWR a -100%, la
        volatilizada anualizada de ~16% a ~73%, y max_drawdown y CVaR a valores
        sin sentido. Ahora se exige que AMBOS lados sean validos, y el par se
        descarta en lugar de fabricar un retorno.
        """
        return PortfolioIntelligenceService._returns_from_pairs((row.date, row.adj_close) for row in series)

    @staticmethod
    def _returns_from_pairs(pairs: Iterable[tuple[date, Any]]) -> dict[date, float]:
        """Lo mismo que :meth:`_returns` sobre pares (fecha, adj_close)."""
        # Una pasada: cada cierre se lee y valida una vez (antes dos, como
        # «anterior» y como «actual»). Misma division Decimal, mismo float.
        result = {}
        previous_valid = None
        for day, close in pairs:
            if close and close > 0:
                if previous_valid is not None:
                    result[day] = float(close / previous_valid - 1)
                previous_valid = close
            else:
                previous_valid = None
        return result

    @staticmethod
    def _portfolio_returns(
        returns: dict[int, dict[date, float]], weights: dict[int, float]
    ) -> dict[date, float]:
        # Pesos y retornos de cada dia en dos listas paralelas, en el mismo
        # orden que antes: sum(pesos) y sum(map(mul, ...)) suman los mismos
        # terminos en el mismo orden que los generadores, asi que el resultado
        # es identico bit a bit; el peso de cada serie se busca una vez.
        by_date: dict[date, tuple[list[float], list[float]]] = {}
        for company_id, series in returns.items():
            weight = weights.get(company_id, 0)
            for day, value in series.items():
                entry = by_date.get(day)
                if entry is None:
                    entry = by_date[day] = ([], [])
                entry[0].append(weight)
                entry[1].append(value)
        result = {}
        for day in sorted(by_date):
            day_weights, day_values = by_date[day]
            active_weight = sum(day_weights)
            if active_weight > 0:
                result[day] = sum(map(mul, day_weights, day_values)) / active_weight
        return result

    @staticmethod
    def _compound(returns: list[float]) -> float:
        value = 1.0
        for item in returns:
            value *= 1 + item
        return value - 1

    def _drawdown(self, returns: dict[date, float]) -> dict[str, Any]:
        cumulative = 1.0
        peak = 1.0
        minimum = 0.0
        series = []
        for day, value in returns.items():
            cumulative *= 1 + value
            peak = max(peak, cumulative)
            drawdown = cumulative / peak - 1
            minimum = min(minimum, drawdown)
            series.append({"date": day, "drawdown": drawdown})
        return {"max_drawdown": minimum if returns else None, "series": series}

    @staticmethod
    def _historical_var(
        returns: dict[date, float], confidence: float = 0.95
    ) -> tuple[float | None, float | None]:
        """Historical-simulation VaR/CVaR on the portfolio daily return series.

        VaR is the return at the (1 - confidence) quantile of observed daily
        returns; CVaR (expected shortfall) is the mean of returns at or below
        that quantile. Both are negative numbers for losses. Requires enough
        observations to be meaningful; otherwise (None, None). The minimum
        scales with the tail: 20 sessions for 95 % (1 expected tail obs) and
        100 for 99 %, so a 99 % tail is never a single day dressed as a
        quantile.
        """
        values = sorted(returns.values())
        min_observations = max(20, math.ceil(1.0 / (1.0 - confidence)))
        if len(values) < min_observations:
            return None, None
        index = max(0, min(len(values) - 1, int(len(values) * (1 - confidence))))
        var = values[index]
        tail = values[: index + 1]
        cvar = mean(tail) if tail else None
        return var, cvar

    def _xirr(
        self, db: Session, positions: list[tuple[Position, Company]],
        *,
        base_currency: str | None = None,
    ) -> tuple[float | None, dict[str, Any]]:
        """Rentabilidad ponderada por dinero (XIRR) con UNA sola perspectiva.

        Mezclar perspectivas contaba la caja dos veces: flujos de operación
        (compras, ventas, dividendos) más un valor final con la caja del
        bróker, que ya contiene el producto de esas ventas y dividendos
        (compra -1.000, venta +1.100, caja 1.100 -> ~120 % en vez de 10 %).
        Referencia: CFA Institute, Level I, "Money-weighted and time-weighted
        rates of return"; GIPS 2020, glosario "External cash flow".

        - ``account`` (hay depósitos/retiradas registrados): flujos = SOLO
          aportaciones y retiradas externas; valor final = posiciones + caja.
          Compras, ventas, dividendos, comisiones y retenciones son
          movimientos internos y ya están dentro del valor final.
        - ``investment`` (sin depósitos registrados, p. ej. solo operaciones
          o importación ``trades_only``): flujos = compras, ventas, dividendos,
          comisiones y retenciones; valor final = SOLO posiciones (la caja no
          entra, porque sale de esos mismos flujos). ``cash_misc`` no
          identificado como depósito no entra: es un movimiento de caja
          interno o desconocido, no una inversión.
        """
        fx = PortfolioFXService()
        base = base_currency if base_currency is not None else fx.base_currency(db)
        cashflows: list[tuple[date, float]] = []
        ambiguous_cash_excluded = 0
        missing_fx: list[dict[str, Any]] = []
        all_transactions = list(db.scalars(select(Transaction).order_by(Transaction.trade_date)).all())
        external = {id(t) for t in all_transactions if _is_external_transfer(t)}
        perspective = "account" if external else "investment"
        # Lote FX: 1 query para todos los flujos (anti N+1 por transacción).
        flow_table = (
            fx.fx_table(
                db,
                currencies={transaction.currency for transaction in all_transactions},
                base_currency=base,
                # trade_date es NOT NULL y all_transactions no esta vacio aqui:
                # max() siempre devuelve fecha, sin fallback.
                as_of_max=max(t.trade_date for t in all_transactions),
            )
            if all_transactions
            else {}
        )
        for transaction in all_transactions:
            action = (transaction.action or "").lower()
            # Only included flows need FX. Internal account movements and
            # unidentified investment cash cannot make this return incomplete.
            if perspective == "account" and id(transaction) not in external:
                continue
            if perspective == "investment" and action == "cash_misc":
                continue
            rate = PortfolioFXService.rate_from_table(
                flow_table,
                quote_currency=transaction.currency,
                base_currency=base,
                as_of=transaction.trade_date,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                missing_fx.append(
                    {
                        "kind": "cashflow",
                        "transaction_id": transaction.id,
                        "currency": transaction.currency,
                        "as_of": transaction.trade_date.isoformat(),
                    }
                )
                continue
            # Sign convention: a buy is an outflow, a sell an inflow, a
            # dividend/interest an inflow, and a fee or a withholding tax an
            # OUTFLOW. Fees used to be added to the proceeds of a sale and
            # fee/cash_misc rows were signed as inflows, so a EUR 50 commission
            # turned a 20,00% money-weighted return into 25,00% with status
            # "calculated". Costs must reduce the return they are charged on.
            action = (transaction.action or "").lower()
            if perspective == "account":
                if id(transaction) not in external:
                    # Movimiento interno de la cuenta: ya está en el valor final.
                    continue
                if action == "cash_misc" and not cash_quantity_is_canonical(transaction):
                    ambiguous_cash_excluded += 1
                    continue
                cashflows.append((transaction.trade_date, _external_flow(transaction) * float(rate)))
                continue
            if action == "cash_misc":
                # Perspectiva de inversión: un movimiento de caja sin
                # identificar no es una compra ni una venta.
                continue
            # Buy/sell are share-denominated (quantity x price); cash rows
            # carry the amount in `price` with quantity 0 or 1, so they go
            # through the shared helper: multiplying them by a 0/1 quantity
            # made every quantity-0 dividend invisible to XIRR while the tax
            # report declared it.
            # cash_amount devuelve Decimal: sin float() el net*float(rate) de
            # mas abajo era Decimal*float -> TypeError y GET /intelligence
            # entera caia con cualquier fila cash con FX.
            # Fila cash historica no canonica (quantity distinta de 0/1):
            # cash_amount daria price*quantity como dato cierto mientras el
            # informe fiscal la bloquea. Se excluye del XIRR y se declara la
            # cobertura; incluirla mediría una cifra inventada.
            if is_cash_action(action) and not cash_quantity_is_canonical(transaction):
                ambiguous_cash_excluded += 1
                continue
            gross = (
                float(cash_amount(transaction))
                if is_cash_action(action)
                else float(transaction.quantity) * float(transaction.price)
            )
            fees = float(transaction.fees or 0)
            if action in BUY_ACTIONS:
                net, sign = gross + fees, -1
            elif action in SELL_ACTIONS:
                net, sign = gross - fees, 1
            elif action in {"dividend", "interest"}:
                net, sign = gross, 1
            elif action == "withholding":
                # Retencion con signo segun su origen (``withholding_cost``):
                # IBKR la publica en negativo y su REVERSION en positivo; la
                # entrada manual, en positivo. Un abs() convertia la reversion
                # en otra salida (-15, +15, -15 pesaba -45 en vez de -15).
                net, sign = float(withholding_cost(transaction)), -1
            elif action == "fee":
                # IBKR Flex informa comisiones con importe NEGATIVO y la entrada
                # manual en positivo: el coste siempre es una SALIDA.
                net, sign = abs(gross), -1
            elif action == "cash_misc":
                net, sign = gross, -1
            else:
                net, sign = gross, 1
            amount = net * float(rate)
            cashflows.append((transaction.trade_date, sign * amount))
        if ambiguous_cash_excluded:
            # Un XIRR que excluye un flujo de importe desconocido NO es la
            # rentabilidad completa: publicarlo como "calculated" mediria con
            # una cifra que el informe fiscal bloquea. None + estado explicito.
            return None, {
                "status": "incomplete_ambiguous_cash",
                "cashflows": len(cashflows),
                "ambiguous_cash_excluded": ambiguous_cash_excluded,
                "perspective": perspective,
                "external_flows": len(external),
            }
        ending_value = 0.0
        for position, company in positions:
            # Canonico (position_base_value): suspendida desconocida,
            # ledger en otra divisa no vale como base, GBp/100 exacto y
            # cero/corto derivables cuentan en el valor final del XIRR.
            value = position_base_value(position, base)
            if value is None:
                missing_fx.append(
                    {
                        "kind": "position",
                        "ticker": company.ticker,
                        "currency": position.currency,
                    }
                )
            else:
                ending_value += float(value)
        # La caja solo entra en el valor final de la perspectiva de CUENTA.
        cash_rows = list(db.scalars(select(CashBalance)).all()) if perspective == "account" else []
        # Lote FX: 1 query para todas las cajas (anti N+1).
        ending_rates = fx.rates_for(
            db,
            quote_currencies={cash.currency for cash in cash_rows},
            base_currency=base,
            as_of=local_today(),
            max_age_days=MAX_FX_AGE_DAYS,
        )
        if perspective == "account" and not cash_rows:
            # Con depositos registrados el valor final DEBE incluir la caja. Sin
            # ninguna fila de caja (p. ej. extracto sin CashReport) la caja
            # desaparece y el XIRR sale sesgado (deposito 1.000, compra 500,
            # posicion 550: -45 % en vez de +5 %). No se inventa la caja: se
            # declara el hueco y no se publica cifra.
            return None, {
                "status": "incomplete_missing_cash_balance",
                "cashflows": len(cashflows),
                "perspective": perspective,
                "external_flows": len(external),
            }
        if perspective == "account" and cash_rows and all_transactions:
            # Foto de caja antigua frente a posiciones de hoy: si hubo
            # CUALQUIER movimiento (aportación, compra, venta, dividendo)
            # después de la fecha de la foto de caja más antigua, ese
            # saldo ya no es la caja de hoy y sumarlo a las posiciones de
            # hoy como valor final fechado hoy falsea el XIRR (depósito
            # de 500 ayer con foto de caja de hace un año: el flujo entra
            # como salida pero la caja final no lo contiene y una
            # rentabilidad positiva salía negativa). Sin movimientos
            # posteriores el saldo se mantiene y la foto vale.
            oldest_cash_as_of = min(
                (cash.as_of for cash in cash_rows if cash.as_of is not None),
                default=None,
            )
            last_movement = max(t.trade_date for t in all_transactions)
            if oldest_cash_as_of is None or last_movement > oldest_cash_as_of:
                return None, {
                    "status": "incomplete_stale_cash_balance",
                    "cashflows": len(cashflows),
                    "perspective": perspective,
                    "external_flows": len(external),
                    "cash_as_of": (
                        oldest_cash_as_of.isoformat() if oldest_cash_as_of else None
                    ),
                    "last_movement": last_movement.isoformat(),
                }
        for cash in cash_rows:
            rate = ending_rates.get(currency_key(cash.currency))
            if rate is not None:
                ending_value += float(cash.balance * rate)
            elif cash.balance:
                missing_fx.append({"kind": "ending_cash", "currency": cash.currency})
        if missing_fx:
            return None, {
                "status": "incomplete_missing_fx",
                "missing_fx": missing_fx,
                "cashflows": len(cashflows),
                "perspective": perspective,
                "external_flows": len(external),
            }
        if ending_value:
            # El valor final va fechado hoy en Madrid: una compra de hoy (fecha
            # de Madrid) no puede quedar después del final del XIRR.
            cashflows.append((local_today(), ending_value))
        today = local_today()
        if cashflows and max(day for day, _ in cashflows) > today:
            # Un flujo fechado en el futuro no puede entrar en una TIR
            # cuyo valor final es de hoy: saldría una tasa sobre un
            # periodo que aún no ha ocurrido.
            return None, {
                "status": "insufficient_cashflows",
                "cashflows": len(cashflows),
                "ambiguous_cash_excluded": ambiguous_cash_excluded,
                "perspective": perspective,
                "external_flows": len(external),
            }
        if len(cashflows) < 2 or not any(value < 0 for _, value in cashflows):
            return None, {
                "status": "insufficient_cashflows",
                "cashflows": len(cashflows),
                "ambiguous_cash_excluded": ambiguous_cash_excluded,
                "perspective": perspective,
                "external_flows": len(external),
            }
        span_days = (max(day for day, _ in cashflows) - min(day for day, _ in cashflows)).days
        if span_days < MIN_DAYS_TO_ANNUALIZE:
            # Misma puerta que el MWRR titular de Inicio/Cartera: anualizar
            # +10 % en 10 días da +3.142 % y no es una rentabilidad anual
            # comparable; el titular ya lo suprimía y aquí salía la cifra.
            return None, {
                "status": "insufficient_period",
                "cashflows": len(cashflows),
                "ambiguous_cash_excluded": ambiguous_cash_excluded,
                "perspective": perspective,
                "external_flows": len(external),
                "span_days": span_days,
            }
        rate, method = solve_xirr(cashflows)
        if rate is None:
            return None, {
                "status": "no_xirr_root",
                "cashflows": len(cashflows),
                "ambiguous_cash_excluded": ambiguous_cash_excluded,
                "perspective": perspective,
                "external_flows": len(external),
            }
        return rate, {
            "status": "calculated",
            "method": method,
            "cashflows": len(cashflows),
            "ambiguous_cash_excluded": ambiguous_cash_excluded,
            "perspective": perspective,
            "external_flows": len(external),
        }

    # Pearson con muy pocas sesiones compartidas es ruido con aspecto de
    # medida (con n~14 salen -0,5 por azar). Se exige un minimo de
    # observaciones solapadas, alineado con el de _beta, y el conteo se
    # publica para que la UI pueda explicar cada N/D.
    MIN_CORRELATION_OBSERVATIONS = 20

    @classmethod
    def _correlations(
        cls, returns: dict[int, dict[date, float]], rows: list[tuple[Position, Company]]
    ) -> tuple[dict[str, dict[str, float | None]], dict[str, dict[str, int]]]:
        result: dict[str, dict[str, float | None]] = {}
        observations: dict[str, dict[str, int]] = {}
        # La matriz es simetrica (corr(a, b) == corr(b, a) bit a bit: mismos
        # productos y mismas sumas en el mismo orden), asi que cada par se
        # calcula una vez. La media de cada serie sobre unas fechas dadas se
        # reutiliza entre pares: statistics.mean es exacta pero cara, y antes
        # se recalculaba 2 veces por par (684 medias con 19 posiciones).
        # Igual para las desviaciones y su suma de cuadrados: dependen solo de
        # (serie, fechas), no del par. Mismas operaciones en el mismo orden que
        # antes, asi que el coeficiente sale identico bit a bit; solo se dejan
        # de repetir 2 de las 3 sumas por par (30 posiciones = 435 pares).
        # Fechas de cada serie ordenadas UNA vez: antes la interseccion se
        # ordenaba por par (O(P^2) sorts de ~D fechas; con 500 posiciones,
        # ~125.000 sorts de ~1.400 fechas, la mitad del tiempo del endpoint).
        sorted_dates: dict[int, tuple[date, ...]] = {
            company.id: tuple(sorted(returns.get(company.id, ()))) for _, company in rows
        }
        # Clases de calendario: series con exactamente las mismas fechas (lo
        # habitual: mismo calendario bursatil) comparten UN objeto canonico,
        # asi la interseccion dentro de la clase es una comprobacion de
        # identidad O(1) por par en vez de un barrido O(D).
        _by_hash: dict[int, list[tuple[date, ...]]] = {}
        for cid, dates in sorted_dates.items():
            bucket = _by_hash.setdefault(hash(dates), [])
            for existing in bucket:
                if existing == dates:
                    sorted_dates[cid] = existing
                    break
            else:
                bucket.append(dates)
        # Tuplas de fechas canonicas por CONTENIDO (un hash O(D) por par, no
        # dos por desviacion): todos los pares con el mismo calendario comun
        # comparten objeto, asi los pares se agrupan por calendario comun (cada
        # grupo se calcula con numpy de una vez) aunque la interseccion salga
        # de pares distintos.
        canon: dict[tuple[date, ...], tuple[date, ...]] = {dates: dates for dates in sorted_dates.values()}

        def _common_dates(
            left_id: int, left: dict[date, float], right_id: int, right: dict[date, float]
        ) -> tuple[date, ...]:
            """Interseccion ordenada de fechas, bit a bit igual que
            tuple(sorted(left.keys() & right.keys())) pero sin re-ordenar:
            si una serie contiene a la otra se reutiliza su tupla ya ordenada.
            """
            left_dates = sorted_dates[left_id]
            right_dates = sorted_dates[right_id]
            if left_dates is right_dates:
                return left_dates
            if len(left_dates) <= len(right_dates):
                small_dates, big, big_dates = left_dates, right, right_dates
            else:
                small_dates, big, big_dates = right_dates, left, left_dates
            common = 0
            for day in small_dates:
                if day in big:
                    common += 1
            if common == len(small_dates):
                candidate = small_dates
            elif common == len(big_dates):
                candidate = big_dates
            else:
                candidate = tuple(day for day in small_dates if day in big)
            return canon.setdefault(candidate, candidate)

        entries = [(company.id, company.ticker) for _, company in rows]
        # Id y ticker de cada fila leidos una vez (el doble bucle de abajo hace
        # P^2 iteraciones y cada acceso ORM pasa por el descriptor).
        unique_ids = list(dict.fromkeys(company_id for company_id, _ in entries))
        computed: dict[tuple[int, int], tuple[float | None, int]] = {}
        # Pares con historico suficiente agrupados por su calendario comun
        # (tupla canonica): cada grupo se calcula con numpy de una vez.
        groups: dict[int, tuple[tuple[date, ...], list[tuple[int, int]]]] = {}
        for index, left_id in enumerate(unique_ids):
            left = returns.get(left_id, {})
            own_dates = sorted_dates[left_id]
            computed[(left_id, left_id)] = (1.0 if own_dates else None, len(own_dates))
            for right_id in unique_ids[index + 1 :]:
                dates = _common_dates(left_id, left, right_id, returns.get(right_id, {}))
                if len(dates) < cls.MIN_CORRELATION_OBSERVATIONS:
                    # Historico insuficiente: N/D, no un coeficiente de ruido.
                    computed[(left_id, right_id)] = (None, len(dates))
                else:
                    groups.setdefault(id(dates), (dates, []))[1].append((left_id, right_id))

        # Valores de cada serie en su propio calendario, como array, una vez.
        full_values: dict[int, np.ndarray] = {}
        for dates, pairs in groups.values():
            members = list(dict.fromkeys(company_id for pair in pairs for company_id in pair))
            position = {company_id: slot for slot, company_id in enumerate(members)}
            deviations = np.empty((len(members), len(dates)))
            for slot, company_id in enumerate(members):
                if sorted_dates[company_id] is dates:
                    values = full_values.get(company_id)
                    if values is None:
                        series = returns[company_id]
                        values = np.fromiter((series[day] for day in dates), float, len(dates))
                        full_values[company_id] = values
                else:
                    series = returns[company_id]
                    values = np.fromiter((series[day] for day in dates), float, len(dates))
                deviations[slot] = values - _centre(values)
            squares = np.einsum("ij,ij->i", deviations, deviations)
            left_slots = np.fromiter((position[a] for a, _ in pairs), np.intp, len(pairs))
            right_slots = np.fromiter((position[b] for _, b in pairs), np.intp, len(pairs))
            if 8 * len(pairs) >= len(members) ** 2:
                # Grupo denso (lo habitual: mismo calendario bursatil): una
                # multiplicacion de matrices da todos los productos cruzados.
                numerators = (deviations @ deviations.T)[left_slots, right_slots]
            else:
                numerators = np.concatenate(
                    [
                        np.einsum(
                            "ij,ij->i",
                            deviations[left_slots[chunk : chunk + 2048]],
                            deviations[right_slots[chunk : chunk + 2048]],
                        )
                        for chunk in range(0, len(pairs), 2048)
                    ]
                )
            denominators = np.sqrt(squares[left_slots] * squares[right_slots])
            with np.errstate(divide="ignore", invalid="ignore"):
                coefficients = numerators / denominators
            for (left_id, right_id), coefficient, denominator in zip(
                pairs, coefficients.tolist(), denominators.tolist(), strict=True
            ):
                computed[(left_id, right_id)] = (coefficient if denominator else None, len(dates))

        rank = {company_id: index for index, company_id in enumerate(unique_ids)}
        for left_id, left_ticker in entries:
            result_row: dict[str, float | None] = {}
            observations_row: dict[str, int] = {}
            result[left_ticker] = result_row
            observations[left_ticker] = observations_row
            left_rank = rank[left_id]
            for right_id, right_ticker in entries:
                key = (left_id, right_id) if left_rank <= rank[right_id] else (right_id, left_id)
                correlation, count = computed[key]
                observations_row[right_ticker] = count
                result_row[right_ticker] = correlation
        return result, observations

    @staticmethod
    def _beta(
        portfolio_returns: dict[date, float],
        spec: BenchmarkSpec,
        benchmark_returns: dict[date, float] | None,
    ) -> tuple[float | None, dict[str, Any]]:
        """Beta de la cartera contra la MISMA referencia elegida, no contra SPY."""
        if benchmark_returns is None:
            return None, {"status": "missing_benchmark", "benchmark": spec.display_symbol}
        dates = sorted(portfolio_returns.keys() & benchmark_returns.keys())
        if len(dates) < 20:
            return None, {"status": "insufficient_overlap", "observations": len(dates)}
        portfolio = [portfolio_returns[day] for day in dates]
        market = [benchmark_returns[day] for day in dates]
        market_mean = mean(market)
        # La media de la cartera se calcula UNA vez: dentro del generador se
        # recalculaba por cada observacion (O(n^2); ~1.250 medias exactas de
        # ~1.250 valores con 5 años de historia).
        portfolio_mean = mean(portfolio)
        variance = sum((value - market_mean) ** 2 for value in market)
        covariance = sum(
            (left - portfolio_mean) * (right - market_mean) for left, right in zip(portfolio, market)
        )
        return (
            covariance / variance if variance else None,
            {"status": "calculated", "benchmark": spec.display_symbol, "observations": len(dates)},
        )

    def _ledger_contribution(
        self, db: Session, rows: list[tuple[Position, Company]], cutoff: date,
        *,
        base_currency: str | None = None,
    ) -> dict[str, Any]:
        """Per-position P&L contribution over the horizon from the full ledger.

        For each held company: contribution = end value - start value
        - net invested + income, where start value reconstructs the quantity
        held at the horizon cutoff from every prior transaction (the ledger
        is split-adjusted through corporate actions) priced at the last
        close before the cutoff, and net invested sums buys minus sells
        inside the horizon. All flows convert to base currency with
        point-in-time FX; rows without a pre-cutoff price or FX rate get a
        null contribution with an explicit reason instead of an estimate.
        """
        fx = PortfolioFXService()
        base = base_currency if base_currency is not None else fx.base_currency(db)
        groups = _company_lots(rows)
        company_ids = list(groups)
        empty = {
            "positions": [],
            "total_pnl": None,
            "coverage": {"positions": len(groups), "with_contribution": 0, "reasons": {}},
            "methodology": "ledger_reconstruction_v1",
        }
        if not company_ids:
            return empty

        transactions = list(
            db.scalars(
                select(Transaction)
                .where(Transaction.company_id.in_(company_ids))
                .order_by(Transaction.trade_date)
            ).all()
        )
        by_company: dict[int, list[Transaction]] = defaultdict(list)
        for transaction in transactions:
            if transaction.company_id is not None:
                by_company[transaction.company_id].append(transaction)

        flow_table = fx.fx_table(
            db,
            currencies={t.currency for t in transactions} | {p.currency for p, _ in rows},
            base_currency=base,
            as_of_max=local_today(),
        )

        prior_prices: dict[int, Any] = _prior_closes(db, company_ids, cutoff)

        positions_out = []
        reasons: dict[str, int] = defaultdict(int)
        total_pnl = 0.0
        with_contribution = 0
        for company, group in groups.values():
            position = group[0]
            end_value = _complete_total(position_base_value(lot, base) for lot in group)
            ledger = by_company.get(company.id, [])
            # Reconciliación: los legs buy/sell deben reconstruir la cantidad
            # actual. Sin legs (solo dividendos) o con ledger parcial (compra
            # de 1 acción sobre una posición de 10), la fórmula contribution =
            # end_value - start - buys + sells + income pinta el valor íntegro
            # de la posición como ganancia inventada. Nulo honesto.
            buy_legs = sum(float(t.quantity) for t in ledger if t.action == "buy")
            sell_legs = sum(float(t.quantity) for t in ledger if t.action == "sell")
            current_qty = sum(float(lot.quantity) for lot in group)
            reconciliation: str | None = None
            if any(lot.currency != position.currency for lot in group):
                reconciliation = "missing_fx"
            elif buy_legs == 0 and sell_legs == 0:
                reconciliation = "missing_ledger"
            elif abs((buy_legs - sell_legs) - current_qty) > max(1e-6, abs(current_qty) * 1e-6):
                reconciliation = "incomplete_ledger"
            if reconciliation is not None:
                reasons[reconciliation] += 1
                positions_out.append(
                    {
                        "ticker": company.ticker,
                        "contribution_pnl": None,
                        "end_value": end_value,
                        "start_value": None,
                        "net_invested": None,
                        "income": None,
                        "reason": reconciliation,
                    }
                )
                continue
            qty_at_cutoff = 0.0
            buys = 0.0
            sells = 0.0
            income = 0.0
            fx_missing = False
            ambiguous_cash = False
            for transaction in ledger:
                rate = PortfolioFXService.rate_from_table(
                    flow_table,
                    quote_currency=transaction.currency,
                    base_currency=base,
                    as_of=transaction.trade_date,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                if rate is None:
                    fx_missing = True
                    continue
                amount = float(transaction.quantity * transaction.price) * float(rate)
                fees = float(transaction.fees or 0) * float(rate)
                if transaction.trade_date < cutoff:
                    if transaction.action == "buy":
                        qty_at_cutoff += float(transaction.quantity)
                    elif transaction.action == "sell":
                        qty_at_cutoff -= float(transaction.quantity)
                else:
                    if transaction.action == "buy":
                        buys += amount + fees
                    elif transaction.action == "sell":
                        sells += amount - fees
                    elif is_cash_action(transaction.action):
                        # Filas cash: el importe vive en price (quantity 0/1
                        # NO multiplica). quantity*price hacia invisible todo
                        # dividendo manual canonico para la contribucion
                        # mientras el informe fiscal y _xirr si lo declaraban.
                        # Misma convencion y signos que _xirr (helper compartido).
                        if not cash_quantity_is_canonical(transaction):
                            ambiguous_cash = True
                        else:
                            gross = float(cash_amount(transaction)) * float(rate)
                            if transaction.action in {"dividend", "div", "cash_dividend", "interest"}:
                                income += gross
                            elif transaction.action == "withholding":
                                income -= float(withholding_cost(transaction)) * float(rate)
                            elif transaction.action == "fee":
                                income -= abs(gross)
                            else:  # cash_misc: salida, como en _xirr
                                income -= gross
            start_price_row = prior_prices.get(company.id)
            start_rate = (
                PortfolioFXService.rate_from_table(
                    flow_table,
                    quote_currency=position.currency,
                    base_currency=base,
                    as_of=start_price_row.date,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                if start_price_row is not None
                else None
            )
            reason = None
            contribution = None
            if end_value is None:
                reason = "missing_end_value"
            elif fx_missing:
                reason = "missing_fx"
            elif ambiguous_cash:
                reason = "ambiguous_cash"
            elif qty_at_cutoff > 0 and (start_price_row is None or not start_price_row.adj_close):
                reason = "missing_start_price"
            elif qty_at_cutoff > 0 and start_rate is None:
                reason = "missing_start_fx"
            start_value: float | None = None
            if reason is None:
                start_value = (
                    qty_at_cutoff * float(start_price_row.adj_close) * float(start_rate)
                    if qty_at_cutoff > 0 and start_price_row is not None and start_rate is not None
                    else 0.0
                )
                contribution = end_value - start_value - buys + sells + income
                total_pnl += contribution
                with_contribution += 1
            else:
                reasons[reason] += 1
            positions_out.append(
                {
                    "ticker": company.ticker,
                    "contribution_pnl": contribution,
                    "end_value": end_value,
                    "start_value": start_value,
                    "net_invested": buys - sells,
                    "income": income,
                    "reason": reason,
                }
            )
        for entry in positions_out:
            entry["contribution_share"] = (
                entry["contribution_pnl"] / total_pnl
                if entry["contribution_pnl"] is not None and total_pnl != 0
                else None
            )
        return {
            "positions": positions_out,
            "total_pnl": total_pnl if with_contribution else None,
            "coverage": {
                "positions": len(groups),
                "with_contribution": with_contribution,
                "reasons": dict(reasons),
            },
            "methodology": "ledger_reconstruction_v1",
            "base_currency": base,
        }

    def _benchmark_comparison(
        self,
        portfolio_returns: dict[date, float] | Session,
        spec: BenchmarkSpec | dict[date, float] | None = None,
        benchmark_returns: dict[date, float] | date | None = None,
        missing_components: list[str] | None = None,
        *,
        db: Session | None = None,
        cutoff: date | None = None,
        conversion: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Cartera contra la referencia elegida: retornos, alpha, tracking error.

        Estados honestos: missing_benchmark (falta la serie de algún
        componente, nombrado en ``missing_components``) e
        insufficient_overlap (<20 sesiones compartidas), con métricas a
        null en vez de cifras fabricadas. Sin ``spec`` es el S&P 500 de
        siempre; ``db``/``cutoff`` solo para llamadas históricas que aún
        piden la serie aquí dentro.
        """
        if not isinstance(portfolio_returns, dict):
            # Firma histórica (db, retornos, cutoff) de los tests existentes:
            # se traduce a la nueva sin cambiar su semántica (S&P 500).
            if not isinstance(spec, dict) or not isinstance(benchmark_returns, date):
                raise TypeError("Se requieren los retornos de cartera y la fecha de corte")
            db, cutoff = portfolio_returns, benchmark_returns
            portfolio_returns = spec
            spec, benchmark_returns, missing_components = None, None, None
        resolved_spec = spec if isinstance(spec, BenchmarkSpec) else parse_benchmark_spec(None)
        resolved_returns = benchmark_returns if isinstance(benchmark_returns, dict) else None
        if resolved_returns is None and missing_components is None and db is not None and cutoff is not None:
            base_currency = PortfolioFXService().base_currency(db)
            resolved_returns, missing_components, conversion = (
                _benchmark_returns_and_conversion(
                    db, cutoff, resolved_spec, base_currency=base_currency
                )
            )
            # La firma anterior recibe directamente retornos ya en base.
            conversion["portfolio_currency"] = base_currency
        spec, benchmark_returns = resolved_spec, resolved_returns
        base: dict[str, Any] = {
            "symbol": spec.display_symbol,
            "benchmark_id": spec.id,
            "label": spec.label,
            "kind": spec.kind,
            "components": spec.components_payload(),
            "missing_components": missing_components or [],
            # Definición única de la comparativa: divisa base, divisas
            # nativas y si los retornos de la referencia están convertidos
            # a la base. Sin conversión no hay alfa comparable.
            "base_currency": (conversion or {}).get("base_currency"),
            "portfolio_currency": (conversion or {}).get("portfolio_currency"),
            "native_currencies": (conversion or {}).get("native_currencies", []),
            "currency_converted": bool((conversion or {}).get("currency_converted")),
            "missing_fx_currencies": (conversion or {}).get("missing_fx_currencies", []),
            "methodology": (
                "daily_rebalanced_blend_common_dates"
                if len(spec.weights) > 1
                else "single_series_adjusted_close"
            ),
            "benchmark_twr": None,
            "benchmark_annualized": None,
            "portfolio_annualized": None,
            "alpha_annualized": None,
            "tracking_error": None,
            "information_ratio": None,
            "observations": 0,
        }
        if benchmark_returns is None:
            return {**base, "status": "missing_benchmark"}
        dates = sorted(portfolio_returns.keys() & benchmark_returns.keys())
        if len(dates) < 20:
            return {**base, "status": "insufficient_overlap", "observations": len(dates)}
        port = [portfolio_returns[day] for day in dates]
        bench = [benchmark_returns[day] for day in dates]
        bench_twr = self._compound(bench)
        # Las cifras anualizadas del benchmark se guian por SUS observaciones
        # solapadas (no por las del portfolio global): con menos de 60 sesiones
        # compartidas, extrapolar a un ano no es informativo.
        annualize = len(dates) >= MIN_ANNUALIZATION_SESSIONS
        bench_annualized = (1 + bench_twr) ** (252 / len(bench)) - 1 if annualize and bench_twr > -1 else None
        port_twr = self._compound(port)
        port_annualized = (1 + port_twr) ** (252 / len(port)) - 1 if annualize and port_twr > -1 else None
        active = [p - b for p, b in zip(port, bench)]
        # Alfa/error de seguimiento SOLO en la misma divisa: convertida a
        # base o nativa igual a la base. Sin FX, los anualizados se
        # muestran cada uno en su divisa y la comparativa queda a null,
        # también para consumidores que no pasan por la UI.
        comparable = _same_return_base(base)
        # Misma volatilidad canónica muestral que la de cartera/tearsheet.
        tracking_error = annualized_volatility(active) if comparable else None
        alpha = (
            port_annualized - bench_annualized
            if comparable and port_annualized is not None and bench_annualized is not None
            else None
        )
        information_ratio = (
            alpha / tracking_error
            # A near-zero tracking error would turn rounding noise into an
            # absurd ratio; treat it as undefined instead.
            if alpha is not None and tracking_error is not None and tracking_error > 1e-6
            else None
        )
        return {
            **base,
            "status": "calculated",
            "benchmark_twr": bench_twr,
            "benchmark_annualized": bench_annualized,
            "portfolio_annualized": port_annualized,
            "alpha_annualized": alpha,
            "tracking_error": tracking_error,
            "information_ratio": information_ratio,
            "observations": len(dates),
        }

    def _accounting_attribution(
        self,
        db: Session,
        rows: list[tuple[Position, Company]],
        cutoff: date,
        base_currency: str,
    ) -> dict[str, Any]:
        """Atribución contable (selección/entrada-salida/divisa/dividendos/
        comisiones/impuestos) desde el ledger completo, incluidas las
        posiciones ya cerradas en el horizonte.

        Adaptador fino: normaliza transacciones, precios iniciales sin
        ajustar y FX point-in-time; el cálculo y la propagación de nulos
        viven en ``portfolio_benchmark_attribution``.
        """
        fx = PortfolioFXService()
        today = local_today()
        transactions = list(
            db.scalars(select(Transaction).order_by(Transaction.trade_date, Transaction.id)).all()
        )
        positions_by_company = _company_lots(rows)
        company_ids = {t.company_id for t in transactions if t.company_id is not None} | set(
            positions_by_company
        )
        companies: dict[int, Company] = {}
        if company_ids:
            companies = {
                company.id: company
                for company in db.scalars(select(Company).where(Company.id.in_(company_ids))).all()
            }
        currencies = {t.currency for t in transactions if t.currency} | {
            position.currency for position, _ in rows if position.currency
        }
        fx_table = fx.fx_table(
            db, currencies=currencies, base_currency=base_currency, as_of_max=today
        )

        def rate(currency: str | None, as_of: date) -> float | None:
            if not currency:
                return None
            value = PortfolioFXService.rate_from_table(
                fx_table, quote_currency=currency, base_currency=base_currency, as_of=as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            return float(value) if value is not None else None

        # Precio inicial SIN ajustar (el ajustado ya descuenta dividendos
        # futuros: usarlo y sumar dividendos contaría dos veces).
        prior_close: dict[int, Any] = {}
        if company_ids:
            ranked = (
                select(
                    MarketPrice.id.label("id"),
                    func.row_number()
                    .over(
                        partition_by=MarketPrice.company_id,
                        order_by=(MarketPrice.date.desc(), MarketPrice.id.desc()),
                    )
                    .label("rn"),
                )
                .where(MarketPrice.company_id.in_(company_ids), MarketPrice.date < cutoff)
                .subquery("accounting_prior_close")
            )
            prior_close = {
                row.company_id: row
                for row in db.execute(
                    select(MarketPrice.company_id, MarketPrice.date, MarketPrice.close)
                    .join(ranked, ranked.c.id == MarketPrice.id)
                    .where(ranked.c.rn == 1)
                ).all()
            }

        by_company: dict[int, list[Transaction]] = defaultdict(list)
        external_net_flow: float | None = 0.0
        unallocated: dict[str, float | None] = {"dividends": 0.0, "fees": 0.0, "taxes": 0.0}
        for transaction in transactions:
            if _is_external_transfer(transaction):
                if transaction.trade_date >= cutoff and external_net_flow is not None:
                    inflow_native = -_external_flow(transaction)
                    fx_rate = rate(transaction.currency, transaction.trade_date)
                    external_net_flow = (
                        external_net_flow + inflow_native * fx_rate
                        if fx_rate is not None
                        else None
                    )
                continue
            if transaction.company_id is not None:
                by_company[transaction.company_id].append(transaction)
            elif transaction.trade_date >= cutoff and is_cash_action(transaction.action):
                # Caja sin compañía (interés de cuenta, comisión de custodia,
                # retención): entra en el total sin inventar una posición.
                action = (transaction.action or "").lower()
                fx_rate = rate(transaction.currency, transaction.trade_date)
                ambiguous = not cash_quantity_is_canonical(transaction)
                if action in {"dividend", "div", "cash_dividend", "interest"}:
                    key, amount = "dividends", float(cash_amount(transaction))
                elif action == "withholding":
                    key, amount = "taxes", -float(withholding_cost(transaction))
                elif action == "fee":
                    key, amount = "fees", -abs(float(cash_amount(transaction)))
                else:
                    continue
                if ambiguous or fx_rate is None:
                    unallocated[key] = None
                elif unallocated[key] is not None:
                    unallocated[key] = (unallocated[key] or 0.0) + amount * fx_rate

        ledgers: list[PositionLedger] = []
        for company_id in sorted(company_ids):
            company = companies.get(company_id)
            if company is None:
                continue
            position_row = positions_by_company.get(company_id)
            group = position_row[1] if position_row else []
            position = group[0] if group else None
            ledger = by_company.get(company_id, [])
            currency = (
                position.currency
                if position is not None and position.currency
                else (company.currency or "USD")
            )
            buy_qty = sum(
                float(t.quantity) for t in ledger if (t.action or "").lower() in BUY_ACTIONS
            )
            sell_qty = sum(
                float(t.quantity) for t in ledger if (t.action or "").lower() in SELL_ACTIONS
            )
            ledger_qty = buy_qty - sell_qty
            current_qty = sum(float(lot.quantity) for lot in group)
            # Reconciliación como en _ledger_contribution: sin legs o con
            # ledger parcial, el P&L de precio sería el valor entero de la
            # posición disfrazado de ganancia. Nulo honesto.
            complete = True
            reason: str | None = None
            if any(lot.currency != currency for lot in group):
                complete, reason = False, "missing_fx"
            elif not ledger and current_qty != 0:
                complete, reason = False, "missing_ledger"
            elif abs(ledger_qty - current_qty) > max(1e-6, abs(current_qty) * 1e-6):
                complete, reason = False, "incomplete_ledger"
            start_qty = sum(
                float(t.quantity)
                * (1 if (t.action or "").lower() in BUY_ACTIONS else -1)
                for t in ledger
                if t.trade_date < cutoff
                and (t.action or "").lower() in BUY_ACTIONS | SELL_ACTIONS
            )
            events: list[LedgerEvent] = []
            for transaction in ledger:
                action = (transaction.action or "").lower()
                if action in BUY_ACTIONS:
                    normalized = "buy"
                elif action in SELL_ACTIONS:
                    normalized = "sell"
                elif action in {"dividend", "div", "cash_dividend"}:
                    normalized = "dividend"
                else:
                    normalized = action
                events.append(
                    LedgerEvent(
                        day=transaction.trade_date,
                        action=normalized,
                        quantity=float(transaction.quantity or 0),
                        price=float(transaction.price or 0),
                        fees=float(transaction.fees or 0),
                        cash_amount=(
                            float(cash_amount(transaction))
                            if is_cash_action(transaction.action)
                            else None
                        ),
                        withholding_cost=(
                            float(withholding_cost(transaction))
                            if normalized == "withholding"
                            else None
                        ),
                        fx_rate=rate(transaction.currency, transaction.trade_date),
                        ambiguous_cash=(
                            is_cash_action(transaction.action)
                            and not cash_quantity_is_canonical(transaction)
                        ),
                        foreign_currency=(
                            normalized in {"buy", "sell"}
                            and normalize_currency(transaction.currency or "")[0]
                            != normalize_currency(currency)[0]
                        ),
                    )
                )
            prior = prior_close.get(company_id)
            end_native = _complete_total(
                lot.market_value_native if lot.market_value_native is not None else lot.market_value
                for lot in group
            ) if group and all(lot.currency == currency for lot in group) else None
            end_base = _complete_total(
                position_base_value(lot, base_currency) for lot in group
            ) if group else None
            fx_end = rate(currency, today)
            if fx_end is None and group:
                rates = {lot.fx_rate for lot in group}
                if len(rates) == 1 and group[0].fx_rate is not None:
                    fx_end = float(group[0].fx_rate)
            ledgers.append(
                PositionLedger(
                    ticker=company.ticker,
                    currency=currency,
                    start_quantity=start_qty,
                    end_quantity=current_qty,
                    start_price_native=(
                        float(prior.close) if prior is not None and prior.close else None
                    ),
                    end_value_native=end_native,
                    end_value_base=end_base,
                    fx_start=rate(currency, prior.date) if prior is not None else None,
                    fx_end=fx_end,
                    events=events,
                    ledger_complete=complete,
                    incomplete_reason=reason,
                )
            )
        return accounting_attribution(
            ledgers,
            cutoff=cutoff,
            period_end=today,
            base_currency=base_currency,
            external_net_flow_base=external_net_flow,
            unallocated_cash=unallocated,
        )

    @staticmethod
    def _exposures(
        rows: list[tuple[Position, Company]],
        total_value: float,
        base_values: dict[int, float] | None = None,
    ) -> dict[str, dict[str, float]]:
        exposures: dict[str, dict[str, float]] = {
            "sectors": defaultdict(float),
            "countries": defaultdict(float),
            "currencies": defaultdict(float),
            "factors": defaultdict(float),
        }
        for position, company in rows:
            if base_values is None:
                canonical = position_base_value(position)
                if canonical is None:
                    continue
                value = float(canonical)
            else:
                value = base_values.get(position.id)
                if value is None:
                    # No honest base-currency value: reported in missing_fx,
                    # never silently counted as zero exposure.
                    continue
            weight = value / total_value if total_value else 0
            # Sin sector declarado es «Unknown», nunca una clave None que en
            # JSON se convierte en "null" y desaparece de las reglas.
            exposures["sectors"][company.sector or "Unknown"] += weight
            country = company.domicile_country or EXCHANGE_COUNTRY.get(
                (company.exchange or "").upper(), "Unknown"
            )
            exposures["countries"][country] += weight
            # La exposición económica es por divisa ISO principal: GBp y GBP
            # (o usd y USD) son la misma exposición y partirla subestima la
            # concentración por divisa que vigila el X-ray.
            currency = normalize_currency(position.currency)[0] or "Unknown"
            exposures["currencies"][currency] += weight
            for factor in company.factor_tags:
                exposures["factors"][factor] += weight
        return {key: dict(value) for key, value in exposures.items()}

    @staticmethod
    def _period_fx_return(
        fx_table: dict[tuple[str, str], list[tuple]],
        position: Position,
        base_currency: str,
        period_start: date,
        period_end: date,
    ) -> float | None:
        """Variación FX entre las dos fechas reales de la serie de precios.

        El conversor canónico conserva la unidad de cotización (GBp no es
        GBP). El spot guardado solo sustituye al cierre si está fechado
        dentro del periodo y se guardó contra la misma unidad de divisa base.
        Dos lecturas del mismo dato no son una variación observada.
        """
        currency = position.currency or ""
        quote, _ = normalize_currency(currency)
        base, _ = normalize_currency(base_currency)
        if quote is None or base is None or period_end < period_start:
            return None
        if quote == base:
            return 0.0

        start = _fx_rate_with_date(
            fx_table, quote_currency=currency, base_currency=base_currency, as_of=period_start,
        )
        if start is None:
            return None
        end = _fx_rate_with_date(
            fx_table, quote_currency=currency, base_currency=base_currency, as_of=period_end,
        )
        if (
            end is None and position.fx_rate is not None and position.as_of is not None
            and period_start <= position.as_of <= period_end
            and currency_key(position.base_currency or "") == currency_key(base_currency)
        ):
            end = (position.as_of, position.fx_rate)
        if end is None:
            return None
        (start_date, start_rate), (end_date, end_rate) = start, end
        if not (
            period_start - _FX_LEG_TOLERANCE <= start_date <= period_start
            and period_end - _FX_LEG_TOLERANCE <= end_date <= period_end
            and end_date >= period_start and start_date < end_date
        ):
            return None
        if not (start_rate.is_finite() and end_rate.is_finite() and start_rate > 0 and end_rate > 0):
            return None
        return float(end_rate / start_rate - 1)

    # Una posicion medida en una ventana mucho menor que la del panel
    # (p.ej. 3 semanas de precios bajo un encabezado de 1 ano) se marca
    # como historial parcial y se excluye de los totales agregados: sumar
    # retornos de horizontes distintos publicaba un total sin sentido.
    PARTIAL_WINDOW_RATIO = 0.5

    def _attribution(
        self,
        db: Session,
        rows: list[tuple[Position, Company]],
        weights: dict[int, float],
        price_series: dict[int, list[MarketPrice]],
        cutoff: date,
        *,
        base_currency: str | None = None,
    ) -> dict[str, Any]:
        positions = []
        # Totales null-propagantes: un componente desconocido en cualquier
        # posicion deja el agregado en None (incompletitud declarada); sumar
        # None como 0 publicaba parciales con pinta de totales.
        totals: dict[str, float | None] = {}
        company_ids = [company.id for _, company in rows]
        fx = PortfolioFXService()
        if base_currency is None:
            base_currency = fx.base_currency(db)
        # Lote FX: una tabla para todo el horizonte (anti N+1), resuelta en
        # memoria igual que _ledger_contribution.
        fx_table = (
            fx.fx_table(
                db,
                currencies={position.currency for position, _ in rows if position.currency} | {base_currency},
                base_currency=base_currency,
                as_of_max=local_today(),
            )
            if rows
            else {}
        )
        # Lote: 1 query de facts + 1 de dividendos para todas las posiciones
        # (anti N+1 por compañía en attribution).
        all_facts: dict[int, dict[str, list[FinancialFact]]] = defaultdict(lambda: defaultdict(list))
        if company_ids:
            for fact in db.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.company_id.in_(company_ids),
                    FinancialFact.metric.in_(["eps_diluted", "eps", "shares_diluted"]),
                )
                .order_by(FinancialFact.company_id, FinancialFact.fiscal_year)
            ).all():
                all_facts[fact.company_id][fact.metric].append(fact)
        all_dividends: dict[int, float] = defaultdict(float)
        ambiguous_dividends: set[int] = set()
        companies_with_dividend_rows: set[int] = set()
        # Comisiones e impuestos del ledger, misma ventana y mismo denominador
        # (coste nativo) que dividendos: sin ellos el arrastre de operar y la
        # retencion en origen desaparecian de la descomposicion y el residuo
        # (multiple) los absorbia en silencio. Componentes con signo negativo.
        all_fees: dict[int, float] = defaultdict(float)
        all_taxes: dict[int, float] = defaultdict(float)
        ambiguous_fees: set[int] = set()
        ambiguous_taxes: set[int] = set()
        # Presencia de ledger (en cualquier fecha): sin ninguna fila buy/sell
        # no se distingue "sin comisiones" de "sin registrar" (N/D, no 0,0 %);
        # idem impuestos sin filas de dividendo/retencion. El importe solo
        # suma dentro de la ventana del retorno de precio.
        companies_with_trade_rows: set[int] = set()
        companies_with_income_rows: set[int] = set()
        lots_by_company = _company_lots(rows)
        comparable_units: dict[int, str] = {}
        for cid, (_company, lots) in lots_by_company.items():
            majors = {normalize_currency(lot.currency)[0] for lot in lots}
            if len(majors) == 1 and None not in majors:
                comparable_units[cid] = next(iter(majors))
        # Dividendos en la MISMA ventana que el retorno de precio: sumar toda
        # la historia del ledger sobre el coste actual metia anos fuera del
        # panel en dividend_return y el residuo absorbia el exceso en silencio.
        dividend_windows: dict[int, tuple[date, date]] = {
            cid: (series[0].date, series[-1].date) if series else (cutoff, cutoff)
            for cid, series in price_series.items()
        }
        if company_ids:
            ledger_actions = (
                ("dividend", "div", "cash_dividend", "withholding", "fee")
                + tuple(BUY_ACTIONS)
                + tuple(SELL_ACTIONS)
            )
            for entry in db.scalars(
                select(Transaction).where(
                    Transaction.company_id.in_(company_ids),
                    Transaction.action.in_(ledger_actions),
                )
            ).all():
                if entry.company_id is None:
                    continue
                action = (entry.action or "").lower()
                if action in BUY_ACTIONS or action in SELL_ACTIONS or action == "fee":
                    companies_with_trade_rows.add(entry.company_id)
                if action in ("dividend", "div", "cash_dividend", "withholding"):
                    companies_with_income_rows.add(entry.company_id)
                window = dividend_windows.get(entry.company_id)
                if window is not None and not (window[0] <= entry.trade_date <= window[1]):
                    continue
                # Importes en otra divisa que la del coste nativo no se suman
                # como si fueran la misma: el componente queda desconocido.
                entry_currency, entry_divisor = normalize_currency(entry.currency)
                same_currency = entry_currency is not None and entry_currency == comparable_units.get(entry.company_id)
                if action in ("dividend", "div", "cash_dividend"):
                    if not same_currency or not cash_quantity_is_canonical(entry):
                        # Fila historica no canonica: el importe derivado de
                        # price es candidato (revision fiscal), no dato cierto.
                        # El componente de dividendos de la compania queda
                        # desconocido y la incompletitud se propaga al total.
                        ambiguous_dividends.add(entry.company_id)
                        continue
                    all_dividends[entry.company_id] += float(cash_amount(entry) / entry_divisor)
                    companies_with_dividend_rows.add(entry.company_id)
                elif action in BUY_ACTIONS or action in SELL_ACTIONS:
                    if not same_currency:
                        ambiguous_fees.add(entry.company_id)
                    else:
                        all_fees[entry.company_id] += float((entry.fees or Decimal(0)) / entry_divisor)
                elif action == "fee":
                    if not same_currency or not cash_quantity_is_canonical(entry):
                        ambiguous_fees.add(entry.company_id)
                    else:
                        all_fees[entry.company_id] += abs(float(cash_amount(entry) / entry_divisor))
                elif action == "withholding":
                    if not same_currency or not cash_quantity_is_canonical(entry):
                        ambiguous_taxes.add(entry.company_id)
                    else:
                        # withholding_cost lleva signo: una devolucion resta.
                        all_taxes[entry.company_id] += float(withholding_cost(entry) / entry_divisor)
        # El ledger se suma por empresa. Aplicarlo una vez por lote duplicaba
        # dividendos, gastos y el peso de la misma empresa.
        for company, group in lots_by_company.values():
            same_unit = company.id in comparable_units
            bases = [lot.cost_basis_native for lot in group]
            cost_basis = (
                sum(float(lot.cost_basis_native / normalize_currency(lot.currency)[1])
                    for lot in group if lot.cost_basis_native is not None)
                if same_unit and all(base is not None and base > 0 for base in bases)
                else None
            )
            prices = price_series.get(company.id, [])
            # El ratio exige AMBOS extremos ajustados: con historica ajustada
            # al inicio y una fila spot (adj_close NULL) al final, dividir
            # lanzaba TypeError al abrir /portfolio/intelligence. Los huecos
            # intermedios no afectan: el ratio solo usa los extremos.
            total_return = (
                float(prices[-1].adj_close / prices[0].adj_close - 1)
                if len(prices) >= 2 and prices[0].adj_close and prices[-1].adj_close
                else None
            )
            # Los componentes fundamentales se miden en el MISMO horizonte que el
            # retorno de precio. Antes usaban toda la historia de facts (ASTS:
            # acciones x3 desde el inicio) frente a un retorno de 5 anos, y la
            # atribucion salia con dilucion de -212 % o multiplos absurdos.
            window_start = (prices[0].date if prices else cutoff).year
            window_end = (prices[-1].date if prices else local_today()).year
            by_metric = {
                metric: self._window_facts(rows_, window_start, window_end)
                for metric, rows_ in all_facts.get(company.id, {}).items()
            }
            # eps_diluted is the ingested key; eps is a legacy alias (F376).
            fundamental_growth = self._series_change(by_metric.get("eps_diluted") or by_metric.get("eps", []))
            share_change = self._series_change(by_metric.get("shares_diluted", []))
            # Sin cifras de acciones en el horizonte no hay recompras ni
            # dilucion que medir: N/D, no un 0,0 % que parece medido.
            dilution = max(share_change, 0) if share_change is not None else None
            buybacks = max(-share_change, 0) if share_change is not None else None
            # Sin ningun dividendo en el registro no se distingue "no paga"
            # de "no esta registrado": N/D en vez de 0,0 %.
            dividends_known = (
                company.id not in ambiguous_dividends and company.id in companies_with_dividend_rows
            )
            dividends = all_dividends.get(company.id, 0.0)
            dividend_return = (
                dividends / cost_basis
                if dividends_known and cost_basis is not None
                else None
            )
            # Comisiones conocidas solo con ledger de operaciones registrado;
            # impuestos, con ledger de ingresos (dividendo sin retencion
            # registrada = 0 medido en ese ledger, no inventado sin ledger).
            fees_known = (
                company.id not in ambiguous_fees and company.id in companies_with_trade_rows
            )
            taxes_known = (
                company.id not in ambiguous_taxes and company.id in companies_with_income_rows
            )
            fee_return = (
                -all_fees.get(company.id, 0.0) / cost_basis
                if fees_known and cost_basis is not None
                else None
            )
            tax_return = (
                -all_taxes.get(company.id, 0.0) / cost_basis
                if taxes_known and cost_basis is not None
                else None
            )
            period_start = prices[0].date if prices else cutoff
            period_end = prices[-1].date if prices else cutoff
            fx_returns = {
                self._period_fx_return(fx_table, lot, base_currency, period_start, period_end)
                for lot in group
            }
            fx_component = fx_returns.pop() if same_unit and len(fx_returns) == 1 else None
            # El residuo se queda en None cuando cualquier componente no esta
            # medido: restar un desconocido como 0 (crecimiento fundamental,
            # recompras) daba una cifra con apariencia de cierre que absorbia
            # en silencio lo no medido. Misma politica null-propagante que el
            # resto del metodo.
            # Identidad de cierre: total = fundamental + multiple + dividendos
            # + comisiones + impuestos (negativos) + recompras - dilucion + fx.
            multiple = (
                total_return
                - fundamental_growth
                - dividend_return
                - fee_return
                - tax_return
                - buybacks
                + dilution
                - fx_component
                if total_return is not None and fx_component is not None and dividend_return is not None
                and fee_return is not None and tax_return is not None
                and fundamental_growth is not None and buybacks is not None and dilution is not None
                else None
            )
            components = {
                "fundamental_growth": fundamental_growth,
                "multiple": multiple,
                "dividends": dividend_return,
                "fees": fee_return,
                "taxes": tax_return,
                "buybacks": buybacks,
                "dilution": -dilution if dilution is not None else None,
                "fx": fx_component,
                "sizing": (total_return * weights.get(company.id, 0) if total_return is not None else None),
            }
            positions.append(
                {
                    "ticker": company.ticker,
                    "weight": weights.get(company.id, 0),
                    "total_return": total_return,
                    "period_start": period_start.isoformat() if prices else None,
                    "period_end": period_end.isoformat() if prices else None,
                    "period_days": (period_end - period_start).days if prices else None,
                    "fx_known": fx_component is not None,
                    "dividends_known": dividends_known,
                    "fees_known": fees_known,
                    "taxes_known": taxes_known,
                    "components": components,
                }
            )
        starts = [p["period_start"] for p in positions if p["period_start"]]
        ends = [p["period_end"] for p in positions if p["period_end"]]
        window_start = min(starts) if starts else None
        window_end = max(ends) if ends else None
        window_days = (
            (date.fromisoformat(window_end) - date.fromisoformat(window_start)).days
            if window_start and window_end
            else 0
        )
        # Marca de historial parcial y exclusion de los totales: la ventana
        # medida de la posicion cubre menos de PARTIAL_WINDOW_RATIO de la
        # ventana del panel. La fila se muestra con su fecha real; solo sale
        # del agregado.
        partial_tickers: list[str] = []
        for row_ in positions:
            partial = bool(
                window_days > 0
                and row_["period_days"] is not None
                and row_["period_days"] < self.PARTIAL_WINDOW_RATIO * window_days
            )
            row_["partial_history"] = partial
            if partial:
                partial_tickers.append(row_["ticker"])
                continue
            for key, value in row_["components"].items():
                if key not in totals:
                    totals[key] = value
                elif totals[key] is not None and value is not None:
                    totals[key] += value
                else:
                    totals[key] = None
        return {
            "basis": "adjusted_price_return",
            "period_start": window_start,
            "period_end": window_end,
            "portfolio_components": dict(totals),
            "incomplete_components": sorted(key for key, value in totals.items() if value is None),
            "excluded_partial_histories": sorted(partial_tickers),
            "positions": positions,
        }

    @staticmethod
    def _window_facts(series: list[FinancialFact], start_year: int, end_year: int) -> list[FinancialFact]:
        """Facts anuales cuyo ano fiscal cae dentro del horizonte del retorno de precio."""
        return [
            row for row in series if row.fiscal_year is not None and start_year <= row.fiscal_year <= end_year
        ]

    @staticmethod
    def _series_change(series: list[FinancialFact]) -> float | None:
        # Homogeneous annual series only (F376 audit): quarterly rows (Q1-Q4)
        # must not be compared with full-year values; one value per fiscal year.
        by_year: dict[int, FinancialFact] = {}
        for row in sorted(series, key=lambda r: r.fiscal_year if r.fiscal_year is not None else 0):
            if row.fiscal_year is None or (row.fiscal_quarter or "").upper().startswith("Q"):
                continue
            by_year.setdefault(row.fiscal_year, row)
        annual = [by_year[y] for y in sorted(by_year)]
        if len(annual) < 2 or not annual[0].value or annual[0].value < 0:
            # Base negativa (EPS pre-revenue/turnaround): ultimo/primero-1
            # invierte el signo economico (-2 -> -1, una mejora, se publicaba
            # como -50 %). N/D en vez de una cifra con el signo contrario.
            return None
        return float(annual[-1].value / annual[0].value - 1)
