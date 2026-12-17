"""Historical per-share fundamentals and valuation multiples for charting."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.models import Company, FinancialFact, MarketPrice
from app.services.price_units import price_in_currency
from app.services.split_adjustment import fact_split_factor, split_events_by_company
from app.valuation.currency import fact_currency, listing_currency, normalize_currency
from app.valuation.ebitda_components import ebitda_from_components, pretax_income
from app.valuation.engines.base import ADR_TAG_PREFIX, adr_ratio
from app.valuation.fact_reference import detect_share_scale, usable_fact
from app.valuation.period_bounds import parse_period_bounds, to_date
from app.valuation.share_scale import share_scale_factor

# Retraso conservador entre el cierre de un periodo y la publicacion de su
# filing cuando la fila no trae `filed` (filas previas a la migracion 0082,
# fuentes no SEC, derivadas sin entradas fechadas). Plazos SEC del 10-K: 60/75/90
# dias segun tipo de emisor, +15 con prorroga (NT 10-K, Rule 12b-25) = 105 dias
# como maximo ordinario. 120 dias cubre ese maximo con margen: en la duda la
# cifra llega tarde a la reconstruccion, nunca antes de ser publica.
UNFILED_PUBLICATION_LAG_DAYS = 120

# Ventana para localizar el salto de un split en la serie de cierres guardada.
# El sync diario reescribe la ultima semana (ya ajustada por Yahoo), asi que
# el salto puede quedar hasta ~7 dias ANTES de la fecha efectiva.
SPLIT_JUMP_WINDOW_BEFORE_DAYS = 30
SPLIT_JUMP_WINDOW_AFTER_DAYS = 7
# Un salto de split es ratio x (movimiento de un dia de mercado): se acepta un
# par como salto si su cociente esta a menos de un 15 % del ratio.
SPLIT_JUMP_TOLERANCE = 0.15


class HistoricalValuationService:
    METRICS = {
        "eps",
        "eps_diluted",
        "net_income",
        "free_cash_flow",
        "revenue",
        "ebitda",
        "total_equity",
        "shares_diluted",
        "shares_basic",
        "shares_outstanding",
        "total_debt",
        "cash_and_equivalents",
        # Componentes de los que el resto del motor deriva el multiplo cuando
        # el emisor no etiqueta el agregado (EBITDA, FCF, deuda neta): sin
        # ellos el historico salia N/D pese a ser calculable con la misma
        # formula que la valoracion y el informe (ebitda_components,
        # financial_snapshot._derive_fcf_from_pair/_derive_net_debt).
        "operating_income",
        "depreciation_amortization",
        "income_before_tax",
        "net_income_total",
        "income_tax_expense",
        "finance_income_cost",
        "interest_expense",
        "operating_cash_flow",
        "capital_expenditure",
        "short_term_debt",
        "long_term_debt",
        "net_debt",
        "short_term_investments",
    }
    # Multiplos de la serie: cada uno se calcula con SUS entradas, sin que la
    # ausencia de deuda/caja (solo necesaria para EV) anule PER, P/FCF,
    # P/ventas o P/VL cuando precio y fundamental existen.
    MULTIPLE_KEYS = (
        "pe",
        "ev_to_ebitda",
        "price_to_fcf",
        "price_to_revenue",
        "price_to_book",
        "ev_to_fcf",
        "ev_to_revenue",
    )
    # Denominador por accion: diluidas primero; basicas/en circulacion como
    # respaldo declarado en source_ids cuando el emisor no etiqueta diluidas
    # ese ejercicio (antes: FCF/accion y todo multiplo con acciones en N/D).
    SHARE_METRICS = ("shares_diluted", "shares_basic", "shares_outstanding")

    def build(
        self, db: Session, company: Company, *, years: int = 10, as_of: date | None = None
    ) -> dict[str, Any]:
        """Build per-year multiples using only data known on or before ``as_of``.

        ``as_of`` defaults to today. Prices dated after ``as_of`` and facts that
        were not yet public on ``as_of`` are left OUT of the series (they do not
        raise): a replay of a past date sees what was knowable on that date.

        "Knowable" for a fact (``_known_on``): its filing date ``filed`` when
        stored; otherwise the period end + ``UNFILED_PUBLICATION_LAG_DAYS``,
        capped by the date the row was stored (a stored row is public by then).
        A fact whose period cannot be placed in time is excluded from a past
        replay. Only the latest (possibly restated) value of each period is
        stored: when it was filed after ``as_of`` the period is reported as
        missing, never back-filled with the restated figure.
        """
        as_of = as_of or date.today()
        minimum_year = as_of.year - max(1, min(years, 20)) + 1
        prices = list(
            db.scalars(
                select(MarketPrice)
                .where(
                    MarketPrice.company_id == company.id,
                    MarketPrice.date >= date(minimum_year, 1, 1),
                    MarketPrice.date <= as_of,
                )
                .order_by(MarketPrice.date)
            ).all()
        )
        facts = list(
            db.scalars(
                select(FinancialFact)
                .where(
                    FinancialFact.company_id == company.id,
                    FinancialFact.metric.in_(self.METRICS),
                    FinancialFact.fiscal_year >= minimum_year,
                    FinancialFact.fiscal_year <= as_of.year,
                )
                .order_by(
                    FinancialFact.fiscal_year,
                    FinancialFact.metric,
                    desc(FinancialFact.id),
                )
            ).all()
        )
        annual_prices: dict[int, MarketPrice] = {}
        for row in prices:
            annual_prices[row.date.year] = row
        currency = normalize_currency(company.currency)[0] or listing_currency(
            company.ticker, company.currency
        )
        # Candidatos por (ejercicio, metrica): la fila usable manda, no la
        # ultima insertada. Una fila en cuarentena, trimestral disfrazada,
        # en otra divisa o derivada no puede tapar el hecho anual reportado
        # del mismo ejercicio (eso dejaba ejercicios enteros en N/D pese a
        # existir precio y BPA, y otros con la escala de otra clase).
        candidates: dict[int, dict[str, list[FinancialFact]]] = {}
        excluded_not_public: list[dict[str, Any]] = []
        for row in facts:
            if row.fiscal_year is None or not self._is_annual(row):
                continue
            known_on = self._known_on(row)
            if known_on is None or known_on > as_of:
                excluded_not_public.append(
                    {
                        "metric": row.metric,
                        "fiscal_year": row.fiscal_year,
                        "known_on": known_on.isoformat() if known_on else None,
                        "filed_known": row.filed is not None,
                    }
                )
                continue
            if row.value is None or not usable_fact(row):
                continue
            candidates.setdefault(row.fiscal_year, {}).setdefault(row.metric, []).append(row)
        annual_facts: dict[int, dict[str, FinancialFact]] = {
            year: {
                metric: chosen
                for metric, rows in by_metric.items()
                if (chosen := self._choose(rows, currency)) is not None
            }
            for year, by_metric in candidates.items()
        }
        # Los hechos (EPS, FCF, acciones) son por accion ORDINARIA y el precio
        # de un ADR es por ADR (N ordinarias): los multiplos usan el precio por
        # ordinaria (precio / N), como los motores. Sin eso un ADR 2:1 salia
        # con PER y EV dobles. Marcado ADR sin ratio valido: sin multiplos.
        ratio = adr_ratio(company)
        tagged_adr = any(
            str(tag).strip().lower() == "adr" or str(tag).strip().lower().startswith(ADR_TAG_PREFIX)
            for tag in (company.factor_tags or [])
        )
        # Base de acciones comun (la ACTUAL a as_of): el cierre guardado esta en
        # la base del dia en que se descargo (Yahoo ajusta por splits el
        # historico; el sync diario guarda el cierre del dia) y el BPA guardado
        # es la ultima cifra presentada, reexpresada si el 10-K salio tras el
        # split. Mezclarlas dejaba el PER de los anos previos a un 4:1
        # multiplicado por 4. Precio: se divide por el split si la serie
        # muestra el salto; BPA y acciones: regla unica fact_split_factor.
        splits = [
            event
            for event in split_events_by_company(db, [company.id]).get(company.id, [])
            if event[0] <= as_of
        ]
        price_divisors = self._price_split_divisors(prices, splits)
        split_basis_unknown: list[int] = []

        def fact_factor(row: FinancialFact | None) -> Decimal:
            if row is None or not splits:
                return Decimal(1)
            factor = fact_split_factor(splits, period=row.period, filed=row.filed)
            return factor if factor > 0 else Decimal(1)

        raw_shares_by_year: dict[int, Decimal | None] = {}
        for raw_year, raw_facts in annual_facts.items():
            raw_row = next(
                (raw_facts[m] for m in self.SHARE_METRICS if raw_facts.get(m) is not None),
                None,
            )
            raw_shares_by_year[raw_year] = (
                raw_row.value * fact_factor(raw_row)
                if raw_row is not None and raw_row.value is not None
                else None
            )

        series = []
        for year in sorted(annual_prices.keys() | annual_facts.keys()):
            price_row = annual_prices.get(year)
            year_facts = annual_facts.get(year, {})
            price = (
                price_in_currency(
                    price_row.close,
                    quote_currency=price_row.quote_currency,
                    target_currency=currency,
                    company=company,
                )
                if price_row
                else None
            )
            if price is not None and price_row is not None:
                divisor = price_divisors.get(price_row.id, Decimal(1))
                if divisor is None:
                    # Cierre anterior a un split sin datos alrededor para saber
                    # en que base esta: N/D antes que un multiplo x ratio.
                    split_basis_unknown.append(year)
                    price = None
                else:
                    price = price / divisor
            shares_row = next(
                (year_facts[m] for m in self.SHARE_METRICS if year_facts.get(m) is not None),
                None,
            )
            shares = shares_row.value if shares_row is not None else None
            share_scale = None
            if shares is not None and shares_row is not None:
                shares = shares * fact_factor(shares_row)
                # Recuento etiquetado en miles/millones (decimals -3/-6 sin
                # multiplicar, p. ej. equivalentes de clase B en miles):
                # contraste general con el recuento de cierre cercano, el
                # mismo que ya aplican snapshot y motores. Sin esto el
                # FCF/accion salia x1.000 y la capitalizacion x1/1.000.
                detected = detect_share_scale(
                    db, company.id, shares_row, filed_not_after=as_of
                )
                if detected is not None:
                    share_scale = detected.factor
                    shares = shares * Decimal(str(detected.factor))
                elif shares > 0:
                    # Sin referencia de portada usable, la propia serie: un
                    # ejercicio ~1.000x menor que la mediana de los demas
                    # ejercicios es escala, no historia (ningun emisor pasa
                    # de miles de millones a millones y vuelve al ano
                    # siguiente). Solo con >=2 ejercicios de contraste.
                    others = [
                        value
                        for other_year, value in raw_shares_by_year.items()
                        if other_year != year and value is not None and value > 0
                    ]
                    if len(others) >= 2:
                        reference = sorted(others)[len(others) // 2]
                        factor = share_scale_factor(float(shares), float(reference))
                        if factor != 1.0:
                            share_scale = factor
                            shares = shares * Decimal(str(factor))
            if shares is not None and shares <= 0:
                shares = None
            # Ingestion writes eps_diluted; "eps" is only a legacy alias (F376).
            eps = self._monetary_value(year_facts, "eps_diluted", currency)
            eps_row = year_facts.get("eps_diluted")
            if eps is None:
                eps = self._monetary_value(year_facts, "eps", currency)
                eps_row = year_facts.get("eps")
            if eps is not None:
                eps = eps / fact_factor(eps_row)
            net_income = self._monetary_value(year_facts, "net_income", currency)
            eps_basis = "reported" if eps is not None else None
            if shares is not None and net_income is not None:
                # BPA de otra clase/escala (clase A frente a precio de clase
                # B: ~1.500x) o BPA ausente: el BPA de la clase cotizada es
                # beneficio neto / acciones del mismo ejercicio. Un BPA cuyo
                # beneficio implicito es cientos de veces el declarado (o
                # cientos de veces menor) no entra en el PER tal cual.
                derived_eps = net_income / shares
                if eps is None:
                    eps, eps_basis = derived_eps, "net_income/shares"
                elif net_income != 0 and eps != 0:
                    implied_ratio = abs(eps * shares / net_income)
                    if implied_ratio >= 100 or implied_ratio <= Decimal("0.01"):
                        eps, eps_basis = derived_eps, "net_income/shares (escala/clase)"
            fcf = self._monetary_value(year_facts, "free_cash_flow", currency)
            if fcf is None:
                # FCF del ejercicio = flujo operativo - |capex| del MISMO
                # ejercicio y divisa (financial_snapshot._derive_fcf_from_pair):
                # muchos emisores no etiquetan free_cash_flow y P/FCF y
                # EV/FCF salian N/D con OCF y capex publicados.
                ocf = self._monetary_value(year_facts, "operating_cash_flow", currency)
                capex = self._monetary_value(year_facts, "capital_expenditure", currency)
                if ocf is not None and capex is not None:
                    fcf = ocf - abs(capex)
            revenue = self._monetary_value(year_facts, "revenue", currency)
            ebitda = self._derived_ebitda(year_facts, currency)
            equity = self._monetary_value(year_facts, "total_equity", currency)
            # A missing debt/cash fact is unknown, not zero: only a reported
            # value (including a reported 0) may enter enterprise value. La
            # deuda neta etiquetada, o deuda corta+larga, o total menos caja
            # e inversiones a corto son la misma magnitud que usa el puente
            # EV del motor (financial_snapshot._derive_net_debt y
            # _net_of_short_term_investments): sin esas rutas EV/EBITDA,
            # EV/FCF y EV/ventas salian N/D con la deuda neta publicada.
            net_debt = self._derived_net_debt(year_facts, currency)
            if price is None or (ratio is None and tagged_adr):
                comparable_price = None
            else:
                comparable_price = price / Decimal(str(ratio)) if ratio else price
            market_cap = (
                comparable_price * shares if comparable_price is not None and shares is not None else None
            )
            enterprise_value = (
                market_cap + net_debt
                if market_cap is not None and net_debt is not None
                else None
            )
            book_per_share = self._divide(equity, shares)
            series.append(
                {
                    "year": year,
                    "price": price,
                    "eps": eps,
                    "eps_basis": eps_basis,
                    "shares": shares,
                    "share_scale_factor": share_scale,
                    "fcf_per_share": self._divide(fcf, shares),
                    "revenue_per_share": self._divide(revenue, shares),
                    "book_value_per_share": book_per_share,
                    "pe": self._multiple(comparable_price, eps),
                    "ev_to_ebitda": self._multiple(enterprise_value, ebitda),
                    "price_to_fcf": self._multiple(market_cap, fcf),
                    "price_to_revenue": self._multiple(market_cap, revenue),
                    "price_to_book": self._multiple(comparable_price, book_per_share),
                    "ev_to_fcf": self._multiple(enterprise_value, fcf),
                    "ev_to_revenue": self._multiple(enterprise_value, revenue),
                    "source_ids": {
                        "market_price": price_row.id if price_row else None,
                        **{key: row.id for key, row in year_facts.items()},
                    },
                }
            )

        multiple_keys = self.MULTIPLE_KEYS
        statistics = {
            key: self._statistics([point[key] for point in series if point[key] is not None])
            for key in multiple_keys
        }
        missing = {
            metric: [point["year"] for point in series if point[metric] is None]
            for metric in (
                "price",
                "eps",
                "fcf_per_share",
                "revenue_per_share",
                *multiple_keys,
            )
        }
        return {
            "ticker": company.ticker,
            "currency": currency,
            "adr_ratio": ratio,
            "years_requested": years,
            "series": series,
            "statistics": statistics,
            "coverage": {
                "points": len(series),
                # "Completo" = precio, BPA y FCF/accion presentes Y todos
                # los multiplos mostrados calculados; un ejercicio con
                # algun multiplo en N/D no cuenta como completo.
                "complete_valuation_points": sum(
                    point["price"] is not None
                    and point["eps"] is not None
                    and point["fcf_per_share"] is not None
                    and all(point[key] is not None for key in multiple_keys)
                    for point in series
                ),
                "missing_by_metric": missing,
            },
            "split_basis": {
                "rule": (
                    "precio, BPA y acciones en la base de acciones actual a as_of: "
                    "cierres anteriores al salto de un split / ratio; BPA y acciones "
                    "solo si el hecho se presento antes del split"
                ),
                "splits": [
                    {"effective_date": eff.isoformat(), "ratio": format(ratio.normalize(), "f")}
                    for eff, ratio in splits
                ],
                "price_basis_unknown_years": split_basis_unknown,
            },
            "point_in_time": {
                "as_of": as_of.isoformat(),
                "price_rule": "close dated on or before as_of",
                "fact_rule": (
                    "filed <= as_of; without filed: period end + "
                    f"{UNFILED_PUBLICATION_LAG_DAYS} days (capped by storage date) <= as_of"
                ),
                "restatements": (
                    "only the latest filed value per period is stored; if it was filed "
                    "after as_of the period is missing, not the restated figure"
                ),
                "excluded_not_public": excluded_not_public,
            },
            "definitions": {
                "price": (
                    "Last stored close on or before as_of in each calendar year, "
                    "split-adjusted to the current share basis"
                ),
                "fcf_per_share": "Annual free cash flow / shares (scale-corrected)",
                "revenue_per_share": "Annual revenue / shares (scale-corrected)",
                "pe": (
                    "Price / EPS (EPS of the listed class; net income / shares "
                    "when the reported EPS is another class/scale or missing)"
                ),
                "ev_to_ebitda": "(price * shares + net debt) / EBITDA (derived from components when not tagged)",
                "price_to_fcf": "(price * shares) / FCF",
                "price_to_revenue": "(price * shares) / revenue",
                "price_to_book": "Price / (total equity / shares)",
                "ev_to_fcf": "(price * shares + net debt) / FCF (operating cash flow - capex when FCF is not tagged)",
                "ev_to_revenue": "(price * shares + net debt) / revenue",
            },
        }

    @classmethod
    def _derived_ebitda(
        cls, rows: dict[str, FinancialFact], currency: str
    ) -> Decimal | None:
        """EBITDA del ejercicio con la formula unica del motor
        (ebitda_components): operativo + D&A, el etiquetado, o antes de
        impuestos - resultado financiero neto + D&A. Solo componentes del
        mismo ejercicio y divisa; el resultado financiero neto etiquetado
        manda sobre gastos financieros sueltos, como en el informe."""
        def val(metric: str) -> float | None:
            amount = cls._monetary_value(rows, metric, currency)
            return float(amount) if amount is not None else None

        pretax = pretax_income(
            income_before_tax=val("income_before_tax"),
            profit_loss=val("net_income_total"),
            income_tax_expense=val("income_tax_expense"),
        )
        value, _basis = ebitda_from_components(
            operating_income=val("operating_income"),
            depreciation_amortization=val("depreciation_amortization"),
            ebitda_reported=val("ebitda"),
            income_before_tax=pretax,
            interest_expense=(
                None
                if val("finance_income_cost") is not None
                else val("interest_expense")
            ),
            net_finance_result=val("finance_income_cost"),
        )
        return Decimal(str(value)) if value is not None else None

    @classmethod
    def _derived_net_debt(
        cls, rows: dict[str, FinancialFact], currency: str
    ) -> Decimal | None:
        """Deuda neta del ejercicio: la etiquetada; si no, deuda total (o
        corta + larga del mismo ejercicio) menos caja e inversiones a corto
        etiquetadas. Una pieza ausente es desconocida, no cero: sin deuda ni
        deuda neta no hay EV, y sin caja tampoco se supone caja cero."""
        net_debt = cls._monetary_value(rows, "net_debt", currency)
        if net_debt is not None:
            # Inversiones a corto solo se restan si la deuda neta etiquetada
            # es exactamente deuda - caja del ejercicio (definicion solo-caja
            # de FMP/Yahoo/derivada local): si la fuente ya las incluye, no
            # se restan dos veces (financial_snapshot._net_of_short_term_investments).
            sti = cls._monetary_value(rows, "short_term_investments", currency)
            debt = cls._monetary_value(rows, "total_debt", currency)
            cash = cls._monetary_value(rows, "cash_and_equivalents", currency)
            if sti is not None and sti > 0 and cash is not None:
                gross = debt if debt is not None else Decimal(0)
                tolerance = max(Decimal(1), Decimal("0.005") * max(abs(gross), abs(cash)))
                if abs(net_debt - (gross - cash)) <= tolerance:
                    return net_debt - sti
            return net_debt
        debt = cls._monetary_value(rows, "total_debt", currency)
        if debt is None:
            short = cls._monetary_value(rows, "short_term_debt", currency)
            long = cls._monetary_value(rows, "long_term_debt", currency)
            if short is not None and long is not None:
                debt = short + long
        cash = cls._monetary_value(rows, "cash_and_equivalents", currency)
        if debt is None or cash is None:
            return None
        sti = cls._monetary_value(rows, "short_term_investments", currency)
        return debt - cash - (sti if sti is not None else Decimal(0))

    @staticmethod
    def _is_annual(row: FinancialFact) -> bool:
        """Ejercicio completo: ni trimestre declarado ni periodo trimestral/TTM."""
        quarter = (row.fiscal_quarter or "").strip().upper()
        if quarter.startswith("Q") or quarter in {"TTM", "H1", "H2"}:
            return False
        period = str(row.period or "").strip().upper()
        suffix = period.rsplit(":", 1)[-1] if ":" in period else ""
        return not (suffix.startswith("Q") or suffix in {"TTM", "H1", "H2", "DEI"})

    @staticmethod
    def _choose(
        rows: list[FinancialFact], currency: str
    ) -> FinancialFact | None:
        """Mejor fila anual de una metrica: divisa de la serie, reportada,
        sin ajustar y filing mas reciente; la derivada solo si no hay otra."""

        def key(row: FinancialFact) -> tuple[int, int, int, int, int]:
            monetary = fact_currency(row.unit)
            return (
                0 if monetary is None or monetary == currency else 1,
                0 if row.is_reported else 1,
                1 if row.is_adjusted else 0,
                # filed mas reciente primero (restated conocida a as_of)
                -(row.filed.toordinal() if row.filed else 0),
                -(row.id or 0),
            )

        usable = [row for row in rows if row.value is not None]
        return min(usable, key=key) if usable else None

    @staticmethod
    def _price_split_divisors(
        prices: list[MarketPrice], splits: list[tuple[date, Decimal]]
    ) -> dict[int, Decimal | None]:
        """Divisor por fila de precio para llevarla a la base actual.

        Por cada split se busca el salto en la serie guardada: el par de cierres
        consecutivos cerca de la fecha efectiva cuyo cociente se parece mas al
        ratio que a 1 (en logaritmos) y queda a menos de SPLIT_JUMP_TOLERANCE. Las filas hasta el salto estan en la
        base antigua y se dividen por el ratio; si no hay salto la serie ya
        venia ajustada. Sin ningun par de cierres alrededor del split, las filas
        anteriores quedan en base desconocida (None -> N/D).
        """
        import math

        divisors: dict[int, Decimal | None] = {row.id: Decimal(1) for row in prices}
        rows = [row for row in prices if row.close is not None and row.close > 0]
        for effective, ratio in splits:
            if ratio <= 0 or ratio == 1:
                continue
            earlier = [row for row in rows if row.date < effective]
            if not earlier:
                continue
            start = effective - timedelta(days=SPLIT_JUMP_WINDOW_BEFORE_DAYS)
            end = effective + timedelta(days=SPLIT_JUMP_WINDOW_AFTER_DAYS)
            window = [row for row in rows if start <= row.date <= end]
            target = math.log(float(ratio))
            tolerance = math.log(1 + SPLIT_JUMP_TOLERANCE)
            best: tuple[float, date] | None = None
            for left, right in zip(window, window[1:], strict=False):
                step = math.log(float(left.close) / float(right.close))
                distance = abs(step - target)
                if (
                    distance < abs(step)
                    and distance < tolerance
                    and (best is None or distance < best[0])
                ):
                    best = (distance, left.date)
            if best is not None:
                last_old = best[1]
                for row in rows:
                    current = divisors.get(row.id)
                    if row.date <= last_old and current is not None:
                        divisors[row.id] = current * ratio
            elif len(window) < 2:
                for row in earlier:
                    divisors[row.id] = None
        return divisors

    @staticmethod
    def _known_on(row: FinancialFact) -> date | None:
        """Earliest date the stored figure can be proven or safely assumed public."""
        filed = to_date(row.filed)
        if filed is not None:
            return filed
        bounds = parse_period_bounds(
            period=row.period, fiscal_year=row.fiscal_year, fiscal_quarter=row.fiscal_quarter
        )
        if bounds.end_date is None:
            return None
        assumed = bounds.end_date + timedelta(days=UNFILED_PUBLICATION_LAG_DAYS)
        stored = to_date(row.created_at)
        return min(assumed, stored) if stored is not None else assumed

    @staticmethod
    def _value(rows: dict[str, FinancialFact], metric: str) -> Decimal | None:
        row = rows.get(metric)
        return row.value if row else None

    @staticmethod
    def _monetary_value(rows: dict[str, FinancialFact], metric: str, currency: str) -> Decimal | None:
        row = rows.get(metric)
        # No FX or guessed reporting currency in historical multiples.
        if row is None or fact_currency(row.unit) != currency:
            return None
        _, divisor = normalize_currency(row.unit.split("/", 1)[0].strip())
        return row.value / Decimal(divisor)

    @staticmethod
    def _divide(numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
        if numerator is None or denominator is None or denominator == 0:
            return None
        return numerator / denominator

    @classmethod
    def _multiple(cls, numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
        """Múltiplo de valoración: con beneficio, FCF o EV <= 0 es N/D (None),
        como en relative_multiples. Un P/E negativo no es «barato» y metido en
        la mediana y los percentiles los desplaza hacia abajo."""
        if numerator is None or denominator is None or numerator <= 0 or denominator <= 0:
            return None
        return cls._divide(numerator, denominator)

    def _statistics(self, values: list[Decimal]) -> dict[str, Decimal | None]:
        ordered = sorted(values)
        if not ordered:
            return {
                "median": None,
                "percentile_10": None,
                "percentile_25": None,
                "percentile_75": None,
                "percentile_90": None,
            }
        return {
            "median": self._percentile(ordered, Decimal("0.5")),
            "percentile_10": self._percentile(ordered, Decimal("0.1")),
            "percentile_25": self._percentile(ordered, Decimal("0.25")),
            "percentile_75": self._percentile(ordered, Decimal("0.75")),
            "percentile_90": self._percentile(ordered, Decimal("0.9")),
        }

    @staticmethod
    def _percentile(values: list[Decimal], quantile: Decimal) -> Decimal:
        if len(values) == 1:
            return values[0]
        position = quantile * Decimal(len(values) - 1)
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        weight = position - lower
        return values[lower] * (1 - weight) + values[upper] * weight
