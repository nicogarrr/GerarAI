"""Relative-multiples engine: the subject's multiple against a peer set.

Engine *and* sanity-check. A relative multiple is the screening tool people
actually use and the easiest one to lie with, because the peer set can be
chosen until the answer agrees with the price. Three things make this engine
defensible:

1. **The peer set is not invented and its provenance is published.** The set
   comes from ``PeerComparisonService`` (manual overrides first, then a
   scored multifactor selection that returns its own ``selection_trace``), and
   the basis travels to ``trace["peer_set"]``. A stored provider multiple
   (``multiple_{kind}_{ticker}``) is preferred over a derived one and carries
   its ``source_type`` and ``period``; without a declared source the entry is
   marked ``source="N/D"`` and the result says so.
2. **A negative denominator is N/D, not a cheap share.** ``P/E`` on a
   loss-making company is returned as ``None`` with the reason attached.
3. **The engine reports where it disagrees with the DCF.** A 4x gap between the
   peer-implied price and the intrinsic value is the single most informative
   number in a relative screen, and it is published as
   ``trace["dcf_vs_relative_divergence"]`` with a sentence naming the two
   possible explanations rather than resolving the tie silently. The gap
   only *blocks* publication when the DCF it disagrees with is itself firm
   (``status="ok"``, publishable, no publication blockers): an orientative
   DCF — tag-default WACC, extreme upside without strong evidence, partial
   table — is a diagnostic, not a veto over an otherwise publishable
   relative reading.

Multiple arithmetic is **not** reimplemented: ``app/valuation/relative_multiples.py``
holds the pure primitives and reuses the exact formulas of
``HistoricalValuationService`` (``pe = price / eps``,
``EV = price * shares + debt - cash``), which is verified by a test that runs
both over the same inputs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.core.local_date import local_today
from app.models import Company, FinancialFact, MarketPrice
from app.services.price_units import close_in_company_currency
from app.valuation.currency import normalize_currency
from app.valuation.engines.base import (
    MODEL_VERSION,
    ValuationContext,
    ValuationEngine,
    adr_comparable_price,
    adr_ratio,
    apply_publication_blockers,
    context_split_cutoff,
    is_adr_without_ratio,
    margin_of_safety,
    snapshot_trace,
)
from app.valuation.engines.base import (
    insufficient_from_context as _insufficient,
)
from app.valuation.engines.standard_dcf import StandardDCFEngine
from app.valuation.fact_reference import (
    SourcedFact,
    latest_facts,
    latest_facts_multi,
    usable_fact,
)
from app.valuation.moat_framework import empty_moat_framework
from app.valuation.relative_multiples import (
    MIN_PEER_SET_SIZE,
    MIN_VALID_PEERS,
    MULTIPLE_KINDS,
    PEER_MULTIPLE_PLAUSIBLE_RANGE,
    PEER_OUTLIER_K,
    MultipleReading,
    PeerMultiple,
    RelativeMultipleError,
    derive_multiple,
    describe_peer_sample,
    divergence_report,
    implied_value,
    relative_diagnostics,
    screen_peer_outliers,
)
from app.valuation.scenario_definitions import evidence_weighted_probabilities
from app.valuation.scenario_model import Scenario, probability_weighted_value

# Fundamentals a peer (or the subject) may contribute to a multiple. Aliased
# because ingestion writes several names for the same economic quantity.
FUNDAMENTAL_ALIASES: dict[str, tuple[str, ...]] = {
    "eps": ("eps", "eps_diluted"),
    "free_cash_flow": ("free_cash_flow", "normalized_fcf"),
    "revenue": ("revenue",),
    "ebitda": ("ebitda", "normalized_ebitda"),
    "book_value": ("book_value", "common_equity", "total_equity", "equity"),
    "net_income": ("net_income", "profit_loss", "net_profit"),
    "shares_diluted": ("shares_diluted",),
    "total_debt": ("total_debt",),
    "cash_and_equivalents": ("cash_and_equivalents", "cash"),
    # Deuda neta canónica: con ella sola el múltiplo EV es calculable
    # (EV = capitalización + deuda neta); sin ella salía N/D aunque el
    # hecho existiera y deuda/caja vinieran de cierres distintos (UBER).
    "net_debt": ("net_debt",),
}

#: Order in which a *headline* multiple is chosen. P/E first because it is
#: what a screen shows, then the enterprise multiples that survive a capital
#: structure the subject and its peers share, then the equity-side cash one.
MULTIPLE_PREFERENCE = (
    "pe",
    "ev_to_ebitda",
    "ev_to_sales",
    "p_to_fcf",
    "ev_to_fcf",
    "pb",
)

#: Metric name template for a provider-sourced multiple: the *peer* ticker is
#: part of the key so a screen's multiples are facts with an owner, and the
#: subject's own multiple uses its own ticker under the same template.
PROVIDER_MULTIPLE_TEMPLATE = "multiple_{kind}_{ticker}"
UNDECLARED_SOURCE = "N/D"

PEER_LIMIT = 8
DIVERGENCE_THRESHOLD = 0.40

#: Un múltiplo de comparables es una foto de UNA fecha: el cierre del par
#: (o el múltiplo guardado por el proveedor) debe ser de la misma ventana
#: que el precio valorado. Seis semanas sin cierre ya no es un festivo ni
#: un fin de semana largo: es un par suspendido, excluido o sin refresco,
#: y su numerador viejo escala el múltiplo en silencio. Sin corte
#: conocido (``price_as_of``/``as_of``) no se inventa una fecha de
#: referencia y se conserva la selección vigente.
PEER_PRICE_MAX_AGE_DAYS = 45


def _as_sourced(row: FinancialFact) -> SourcedFact | None:
    """A stored multiple as a sourced fact, or ``None`` if it is unusable.

    A NaN/inf multiple is dropped at the boundary (Postgres ``Numeric`` admits
    them) and a missing source becomes the literal ``"N/D"`` so the trace says
    "nobody declared where this came from" rather than showing an empty string
    a reader has to interpret.
    """
    if row.value is None:
        return None
    value = float(row.value)
    if not math.isfinite(value):
        return None
    return SourcedFact(
        metric=row.metric,
        value=value,
        fact_id=row.id,
        period=row.period,
        confidence=float(row.confidence) if row.confidence is not None else 0.0,
        source_type=(row.source_type or "").strip() or UNDECLARED_SOURCE,
        is_reported=bool(row.is_reported),
    )


def _formula_declaration(spec: dict) -> dict:
    """The exact expression used for one multiple, in both directions.

    Published per kind so a reader can recompute any of the six by hand, and
    generated from the same ``MULTIPLE_KINDS`` entry the arithmetic uses, so
    the documentation cannot drift from the code the way a hand-written string
    in the trace would.
    """
    denominator = spec["denominator"]
    per_share = spec["denominator_basis"] == "per_share"
    if spec["side"] == "equity":
        own = f"price / {denominator}" if per_share else f"price * shares / {denominator}"
        implied = (
            f"multiple * {denominator}"
            if per_share
            else f"multiple * {denominator} / shares"
        )
    else:
        own = f"(price * shares + net_debt) / {denominator}"
        implied = f"(multiple * {denominator} - net_debt) / shares"
    return {
        "side": spec["side"],
        "denominator": denominator,
        "denominator_basis": spec["denominator_basis"],
        "own": own,
        "implied": implied,
        "requires_debt_and_cash": spec["requires_debt"],
        "source_of_formula": (
            "app/valuation/relative_multiples.py; the pe / ev_to_fcf / "
            "ev_to_revenue expressions are the same ones "
            "app/services/historical_valuation_service.py computes per year, "
            "verified by test"
        ),
    }


@dataclass(frozen=True)
class _PeerBundle:
    ticker: str
    price: float | None
    price_as_of: str | None
    fundamentals: dict[str, float]
    provider_multiples: dict[str, SourcedFact]
    price_rejection: str | None = None


def _latest_price(
    db, company: Company, *, as_of: date | None = None
) -> tuple[float | None, str | None]:
    """Ultimo cierre del par en la divisa de SUS cuentas (la de sus hechos).

    Un par de Londres cotiza en GBp y reporta en GBP (o USD): el cierre crudo
    en peniques contra un EPS en libras daba un PER x100 que entraba en la
    mediana del grupo. Misma conversion que el screener; sin FX, sin precio.
    """
    today = local_today()
    cutoff = min(as_of, today) if as_of is not None else today
    # La misma clasificación de fuente que resolve_model_price. Filtrar
    # antes de LIMIT deja disponible el cierre anterior si la última
    # fila del proveedor solo es una cotización intradía.
    query = select(MarketPrice).where(
        MarketPrice.company_id == company.id,
        MarketPrice.date <= cutoff,
        *(MarketPrice.source.not_ilike(f"%{token}%") for token in ("intraday", "spot", "quote")),
    )
    row = db.scalar(
        query.order_by(MarketPrice.date.desc()).limit(1)
    )
    if row is None or row.close is None:
        return None, None
    converted = close_in_company_currency(
        db, Decimal(str(row.close)), quote_currency=row.quote_currency, company=company, on=row.date
    )
    if converted is None:
        return None, None
    # Ficha en subunidad («GBX» / «GBp»): el cierre queda en peniques y los
    # hechos (EPS, ventas por accion) van en libras; a la divisa principal.
    price = float(converted / Decimal(normalize_currency(company.currency)[1]))
    if not math.isfinite(price) or price <= 0:
        return None, None
    return price, row.date.isoformat()


def _iso_date(value: str | None) -> date | None:
    try:
        return date.fromisoformat((value or "")[:10])
    except ValueError:
        return None


def _fundamentals(
    db, company_id: int, *, cutoff: date | None = None, as_of: date | None = None,
) -> dict[str, float]:
    """Latest usable fundamental per economic quantity, aliases resolved.

    One query per alias, then first-wins per canonical name. A company that
    stores both ``book_value`` and ``total_equity`` gets whichever the alias
    order prefers, and only that one, so a multiple is never built from a
    mixture of two definitions of the same number.
    """
    # Una consulta por compañia en vez de una por alias (misma eleccion por
    # alias; ver latest_facts_multi): 8 peers pasan de ~150 SELECTs a 9.
    all_aliases = sorted({alias for aliases in FUNDAMENTAL_ALIASES.values() for alias in aliases})
    found = latest_facts_multi(db, company_id, all_aliases, cutoff=cutoff, as_of=as_of)
    resolved: dict[str, float] = {}
    for canonical, aliases in FUNDAMENTAL_ALIASES.items():
        if canonical in resolved:
            continue
        for alias in aliases:
            if alias in found:
                resolved[canonical] = found[alias].value
                break
    return _coherent_eps(resolved)


def _coherent_eps(fundamentals: dict[str, float]) -> dict[str, float]:
    """BPA utilizable para el PER, derivado si falta o es incoherente.

    Filers por clases (holding con clases A/B) no traen ``eps_diluted``
    consolidado en companyfacts y el PER salia N/D aunque beneficio neto y
    acciones diluidas de la clase cotizada si estan: BPA = beneficio /
    acciones. Y un BPA cuyo signo contradice el beneficio neto del mismo
    cierre es de otro periodo/base (pre-ingresos con BPA de otra ventana):
    no alimenta un PER; manda el derivado. Sin beneficio o sin acciones no
    se inventa nada. General: ningun ticker, solo la identidad contable.
    """
    net_income = fundamentals.get("net_income")
    shares = fundamentals.get("shares_diluted")
    if (
        net_income is None or shares is None
        or not math.isfinite(net_income) or not math.isfinite(shares) or shares <= 0
    ):
        return fundamentals
    derived = net_income / shares
    eps = fundamentals.get("eps")
    if eps is None or not math.isfinite(eps) or (eps != 0 and net_income != 0 and (eps > 0) != (net_income > 0)):
        fundamentals = {**fundamentals, "eps": derived}
    return fundamentals


def _provider_multiple_metrics(tickers: list[str]) -> list[str]:
    return [
        PROVIDER_MULTIPLE_TEMPLATE.format(kind=kind, ticker=ticker)
        for ticker in tickers
        for kind in MULTIPLE_KINDS
    ]


def _peer_set(context: ValuationContext) -> tuple[list[Company], dict]:
    """Peers + the provenance of how they were chosen.

    ``PeerComparisonService`` is the existing, scored, traceable selector
    (manual ``PeerRelationship`` overrides first, then a multifactor score on
    industry / business model / tags / size with its own ``selection_trace``).
    Reusing it is deliberate: inventing a second selector here would be a
    second, unauditable definition of "the peers". If it raises, the engine
    refuses instead of falling back to "every company in the database", which
    is not a peer set.

    Solo hace falta la selección (quiénes, con qué base y su traza): se pide
    al selector directamente (``_find_peers``, como ya hacen la TIR y el
    pre-ingresos). ``compare()`` además calculaba las 23 métricas de cada
    comparable (``calculate_all``) que aquí nadie lee: 36 % del tiempo de
    ``GET /api/valuation/{ticker}`` (medido 11-nov-2026).
    """
    from app.services.peer_comparison_service import PeerComparisonService

    peers, basis, selection_trace = PeerComparisonService()._find_peers(
        context.db, context.company, PEER_LIMIT
    )
    ids = {
        peer.ticker: None
        for peer in peers
        if peer.id != context.company.id
    }
    # Sin ``PeerRelationship`` curadas el grupo es el respaldo multifactor
    # (sector / tipo / divisa / tamaño): se etiqueta para que nadie lo lea
    # como un grupo de comparables elegido.
    fallback_only = basis != "manual_then_multifactor"
    if not ids:
        return [], {
            "basis": basis,
            "fallback_only": fallback_only,
            "trace": selection_trace,
        }
    rows = list(
        context.db.scalars(select(Company).where(Company.ticker.in_(list(ids)))).all()
    )
    rows.sort(key=lambda company: company.ticker)
    return rows, {
        "basis": basis,
        "fallback_only": fallback_only,
        "method": (selection_trace or {}).get("method"),
        "trace": selection_trace,
        "limit": PEER_LIMIT,
    }


class RelativeMultiplesEngine(ValuationEngine):
    """Peer-multiple screen across P/E, EV/EBITDA, EV/Sales, P/B, P/FCF, EV/FCF.

    bear/base/bull are the peer 25th / median / 75th percentile of the
    *headline* multiple applied to the subject's own fundamentals. Every other
    multiple is published as a diagnostic with its own percentile, caveats and
    implied price, and the gap against the standard DCF is reported rather than
    resolved.
    """

    key = "relative"

    def value(self, context: ValuationContext) -> dict:
        company = context.company
        model_type = company.valuation_model or "relative_multiples"
        snapshot = context.snapshot

        if is_adr_without_ratio(company):
            return _insufficient(
                context,
                missing=["adr_ratio"],
                reason=(
                    f"{company.ticker} is quoted as an ADR but the "
                    "ordinary-shares-per-ADR ratio is unknown, so a peer "
                    "multiple on the listed share and on the filing's ordinary "
                    "share are not on the same basis."
                ),
                extra_trace={"model_type": model_type, "engine": self.key},
            )

        own_fundamentals = _fundamentals(
            context.db, company.id, cutoff=context_split_cutoff(context), as_of=context.as_of,
        )
        # Sin shares_diluted el PER sigue siendo calculable (precio/BPA y
        # multiplo de pares x BPA no usan acciones): la pantalla corre y
        # cada multiplo agregado/EV sale N/D con su motivo en derive/
        # implied, en vez de tumbar tambien el PER calculable. Si ni el
        # PER tiene denominador, el headline vacio declara insuficiente.
        if context.current_price is None or context.current_price <= 0:
            return _insufficient(
                context,
                missing=["current_price"],
                reason=(
                    "The subject's own multiple is price / fundamental. Without "
                    "a real stored price there is no own multiple, only peer "
                    "implied values with nothing to compare them to."
                ),
            )

        peers, peer_provenance = _peer_set(context)
        # Selección automática con menos de MIN_PEER_SAMPLE candidatos de la
        # misma industria (o sector + un factor real): no hay contraste.
        selection_shortfall = (peer_provenance.get("trace") or {}).get("insufficient_reason")
        if not peer_provenance.get("fallback_only"):
            selection_shortfall = None
        peer_input_contract = {
            "selection": "PeerComparisonService (manual overrides, then PEER_SELECTION_V2)",
            "provider_multiple": PROVIDER_MULTIPLE_TEMPLATE.format(
                kind="<kind>", ticker="<peer ticker>"
            ),
            "otherwise": "derived from the peer's own price and facts",
        }
        if not peers or selection_shortfall:
            reason = (
                "No peer set. A relative multiple is a statement about the "
                "peers, so without them there is no statement: a peer "
                "multiple is never estimated or filled in."
            )
            if selection_shortfall:
                reason = (
                    f"{selection_shortfall}: el selector automático encontró "
                    f"{len(peers)} candidatos válidos (hacen falta {MIN_VALID_PEERS}), "
                    "así que no se publica contraste por múltiplos. " + reason
                )
            return _insufficient(
                context,
                missing=["peer_multiples"],
                reason=reason,
                extra_trace={
                    "peer_set": peer_provenance,
                    "peer_input_contract": peer_input_contract,
                },
            )

        bundles = self._peer_bundles(context, peers)
        screens: dict[str, dict] = {}
        peer_blocks: list[dict] = []
        small_samples: list[str] = []
        undeclared: list[str] = []
        outlier_screen_short: list[str] = []
        for kind in MULTIPLE_PREFERENCE:
            own_reading = self._own_reading(kind, context, own_fundamentals)
            usable, rejected = self._peer_multiples(kind, bundles)
            usable, outliers = screen_peer_outliers(kind, usable)
            rejected = [*rejected, *outliers]
            stats = describe_peer_sample(usable)
            if usable and len(usable) < MIN_VALID_PEERS:
                # Tras quitar los atípicos quedan 1-2 nombres: su "mediana" es
                # el múltiplo de una empresa, no del grupo. Sin cifra.
                screens[kind] = {
                    "multiple": kind,
                    "status": "insufficient_valid_peers",
                    "own": own_reading.as_trace(),
                    "peer_stats": stats,
                    "implied_value_per_share": {"p25": None, "median": None, "p75": None},
                    "rejected_peers": rejected,
                    "caveats": [
                        f"Only {len(usable)} valid peer(s) after the outlier screen; "
                        f"{MIN_VALID_PEERS} are needed for a figure."
                    ],
                }
                peer_blocks.append(
                    {
                        "multiple": kind,
                        "status": "insufficient_valid_peers",
                        "peer_set_size": stats["peer_set_size"],
                        "median": stats["median"],
                        "p25": stats["p25"],
                        "p75": stats["p75"],
                        "peers": stats["peers"],
                        "rejected_peers": rejected,
                        "sample_note": stats["sample_note"],
                    }
                )
                undeclared.extend(peer.ticker for peer in usable if peer.source == UNDECLARED_SOURCE)
                outlier_screen_short.append(kind)
                continue
            if not usable:
                if outliers:
                    outlier_screen_short.append(kind)
                screens[kind] = {
                    "multiple": kind,
                    "status": "no_peer_multiple",
                    "own": own_reading.as_trace(),
                    "peer_stats": stats,
                    "implied_value_per_share": {"p25": None, "median": None, "p75": None},
                    "rejected_peers": rejected,
                    "caveats": [
                        "No peer has a usable multiple of this kind: the screen "
                        "is not run rather than run on one name."
                    ],
                }
                continue
            implied, implied_notes = self._implied(
                kind, usable[0].value, stats, context, own_fundamentals
            )
            diagnostics = relative_diagnostics(
                kind=kind,
                own=own_reading,
                peers=usable,
                peer_stats=stats,
                implied_prices=implied,
            )
            diagnostics["implied_price_notes"] = implied_notes
            peer_blocks.append(
                {
                    "multiple": kind,
                    "peer_set_size": stats["peer_set_size"],
                    "median": stats["median"],
                    "p25": stats["p25"],
                    "p75": stats["p75"],
                    "peers": stats["peers"],
                    "rejected_peers": rejected,
                    "sample_note": stats["sample_note"],
                }
            )
            screens[kind] = {
                "multiple": kind,
                "status": "ok",
                "own": own_reading.as_trace(),
                "peer_stats": stats,
                **diagnostics,
                "rejected_peers": rejected,
            }
            if stats["is_small_sample"]:
                small_samples.append(kind)
            undeclared.extend(peer.ticker for peer in usable if peer.source == UNDECLARED_SOURCE)

        outlier_filter = {
            "plausible_range": {key: list(band) for key, band in PEER_MULTIPLE_PLAUSIBLE_RANGE.items()},
            "outlier_k": PEER_OUTLIER_K,
            "min_valid_peers": MIN_VALID_PEERS,
            "kinds_short_after_filter": outlier_screen_short,
        }
        headline = self._headline(screens)
        if headline is None:
            reason = (
                "Peers exist but none of the six multiples can be applied: "
                "either no peer has the fundamentals it needs or the "
                "subject's own denominator is unusable. A screen with an "
                "empty result set is not a cheap stock."
            )
            if outlier_screen_short:
                reason = (
                    "pares insuficientes tras filtrar atípicos: menos de "
                    f"{MIN_VALID_PEERS} comparables válidos en "
                    f"{', '.join(outlier_screen_short)}; sin valor orientativo. " + reason
                )
            return _insufficient(
                context,
                missing=["peer_multiples"],
                reason=reason,
                extra_trace={
                    "peer_set": peer_provenance,
                    "peer_multiples": peer_blocks,
                    "peers_without_declared_source": sorted(set(undeclared)),
                    "peer_outlier_filter": outlier_filter,
                    "screens": screens,
                },
            )

        kind = headline["multiple"]
        implied = headline["implied_value_per_share"]
        bear_value = implied["p25"]
        base_value = implied["median"]
        bull_value = implied["p75"]
        ratio = adr_ratio(company)
        comparable_price = context.current_price / ratio if (ratio and context.current_price) else context.current_price

        blockers: list[str] = []
        if len(headline["peer_stats"]["peers"]) < MIN_PEER_SET_SIZE:
            blockers.append("peer_set_below_five")
        if undeclared:
            blockers.append("peer_multiple_source_undeclared")
        divergence = self._divergence(context, base_value)
        if divergence.get("blocking_warning"):
            blockers.append("dcf_relative_divergence")

        own = headline["own"]
        probabilities = evidence_weighted_probabilities(
            evidence_confidence=self._evidence_confidence(context, own_fundamentals),
            downside_risk=0.0 if own.get("status") == "ok" else 0.5,
        )
        weighted = probability_weighted_value(
            [
                Scenario("bear", probabilities["bear"], bear_value),
                Scenario("base", probabilities["base"], base_value),
                Scenario("bull", probabilities["bull"], bull_value),
            ]
        )
        expected = weighted["expected_value"]

        sensitivity = {
            "rows": [
                {
                    "scenario": label,
                    "multiple": kind,
                    "applied_multiple": multiple,
                    "peer_basis": basis,
                    "implied_value_per_share": value,
                    "value_per_share": value,
                }
                for label, basis, multiple, value in (
                    ("peer_p25", "p25", headline["peer_stats"]["p25"], bear_value),
                    ("peer_median", "median", headline["peer_stats"]["median"], base_value),
                    ("peer_p75", "p75", headline["peer_stats"]["p75"], bull_value),
                )
            ],
            "trace": {"method": "relative_multiple_percentile_sensitivity", "multiple": kind},
        }

        return apply_publication_blockers(
            {
                "ticker": company.ticker,
                "model_type": model_type,
                "status": "ok",
                "publishable": True,
                "current_price": context.current_price,
                "bear_value": bear_value,
                "base_value": base_value,
                "bull_value": bull_value,
                "expected_value": expected,
                "margin_of_safety": margin_of_safety(expected, comparable_price),
                "missing_inputs": [],
                "publication_blockers": blockers,
                "adr_ratio": ratio,
                "value_per_share_basis": "ordinary_share",
                "listed_share_values": (
                    {
                        "bear": bear_value * ratio,
                        "base": base_value * ratio,
                        "bull": bull_value * ratio,
                        "expected": expected * ratio,
                    }
                    if ratio
                    else None
                ),
                "comparable_price_basis": "ordinary_share" if ratio else "listed_share",
                "reverse_dcf": {},
                "sensitivity": sensitivity,
                "relative": {
                    "headline_multiple": kind,
                    "own_multiple": own,
                    "peer_median": headline["peer_stats"]["median"],
                    "peer_p25": headline["peer_stats"]["p25"],
                    "peer_p75": headline["peer_stats"]["p75"],
                    "peer_set_size": headline["peer_stats"]["peer_set_size"],
                    "implied_value_per_share": implied,
                    "dcf_vs_relative_divergence": divergence,
                },
                "moat": empty_moat_framework(
                    company.company_type, company.factor_tags or [], company.special_risks or []
                ),
                "trace": {
                    "method": model_type,
                    "engine": self.key,
                    "input_source": "peer_multiples_and_financial_facts",
                    "publishable": True,
                    "status": "ok",
                    "model_version": MODEL_VERSION,
                    "scenario_style": "relative_peer_percentiles",
                    "multiple_kinds": sorted(MULTIPLE_KINDS),
                    "headline_multiple": kind,
                    "headline_rule": (
                        "First multiple in MULTIPLE_PREFERENCE with a usable own "
                        "reading and at least one peer multiple."
                    ),
                    "peer_set": peer_provenance,
                    "peer_outlier_filter": outlier_filter,
                    "peer_set_size": headline["peer_stats"]["peer_set_size"],
                    "peer_set_minimum": MIN_PEER_SET_SIZE,
                    "small_peer_sets": small_samples,
                    "peer_multiples": peer_blocks,
                    "peers_without_declared_source": sorted(set(undeclared)),
                    "own_fundamentals": own_fundamentals,
                    "own_shares_period": snapshot.shares_period,
                    "dcf_vs_relative_divergence": divergence,
                    "divergence_threshold": DIVERGENCE_THRESHOLD,
                    "sensitivity": sensitivity,
                    "probabilities": probabilities,
                    "probability_method": "source_confidence_symmetric_tails",
                    "evidence_confidence": self._evidence_confidence(
                        context, own_fundamentals
                    ),
                    "publication_blockers": blockers,
                    "fact_ids": snapshot.fact_ids(),
                    "periods": snapshot.periods(),
                    "snapshot": snapshot_trace(snapshot),
                    "screens": screens,
                    "weighted": weighted["trace"],
                    "formulas": {
                        kind_name: _formula_declaration(spec)
                        for kind_name, spec in MULTIPLE_KINDS.items()
                    },
                },
            }
        )

    # ------------------------------------------------------------------
    # Peer plumbing
    # ------------------------------------------------------------------

    def _peer_bundles(self, context: ValuationContext, peers: list[Company]) -> dict[str, _PeerBundle]:
        """Price + fundamentals + provider multiples for every peer, 3 queries."""
        tickers = [peer.ticker for peer in peers]
        # No seleccionar primero el último cierre de hoy y descartarlo
        # después: eso ocultaría el cierre válido de la fecha valorada.
        cutoff = min(
            (day for day in (context.price_as_of, context.as_of) if day is not None),
            default=None,
        )
        today = local_today()
        if cutoff is not None:
            cutoff = min(cutoff, today)
        prices: dict[int, tuple[float | None, str | None]] = {
            peer.id: _latest_price(context.db, peer, as_of=cutoff) for peer in peers
        }
        fundamentals: dict[int, dict[str, float]] = {
            # Cada par en la base de SU ultimo cierre (splits posteriores fuera).
            peer.id: _fundamentals(
                context.db, peer.id, cutoff=_iso_date(prices[peer.id][1]), as_of=context.as_of,
            )
            for peer in peers
        }
        # The metric name embeds the ticker, so the lookup is keyed by the
        # generated name rather than by parsing it back: a peer ticker with an
        # underscore in it would silently lose its prefix here.
        provider_conditions = [
            FinancialFact.metric.in_(_provider_multiple_metrics(tickers))
        ]
        if context.as_of is not None:
            provider_conditions.append(FinancialFact.filed <= context.as_of)
        # Un múltiplo publicado tras la foto tampoco era conocible entonces.
        filed_limit = cutoff or today
        provider_rows: dict[str, FinancialFact] = {}
        for row in context.db.scalars(
            select(FinancialFact)
            .where(*provider_conditions)
            .order_by(
                FinancialFact.fiscal_year.desc().nullslast(),
                FinancialFact.created_at.desc(),
            )
        ).all():
            if row.metric in provider_rows or not usable_fact(row):
                continue
            if row.filed is not None and row.filed > filed_limit:
                continue
            period_end = _iso_date(row.period)
            if cutoff is not None and (
                period_end is None
                or not cutoff - timedelta(days=PEER_PRICE_MAX_AGE_DAYS) <= period_end <= cutoff
            ):
                # Sin fecha verificable tampoco se acredita la ventana:
                # probar la siguiente fila o derivar con el cierre del corte.
                continue
            provider_rows[row.metric] = row
        bundles: dict[str, _PeerBundle] = {}
        for peer in peers:
            price, price_as_of = prices.get(peer.id, (None, None))
            # Un par ADR se mide igual que la propia: precio por ordinaria. Un
            # par marcado ADR sin ratio no tiene precio comparable (rechazado).
            price_rejection = None
            peer_price_day = _iso_date(price_as_of)
            if (
                price is not None
                and cutoff is not None
                and peer_price_day is not None
                and peer_price_day < cutoff - timedelta(days=PEER_PRICE_MAX_AGE_DAYS)
            ):
                price_rejection = (
                    f"stale peer close {price_as_of}: more than "
                    f"{PEER_PRICE_MAX_AGE_DAYS} days before the valuation "
                    f"price date {cutoff.isoformat()}; not the same-date "
                    "numerator a comparable multiple needs"
                )
                price = None
            if is_adr_without_ratio(peer):
                price = None
            else:
                price, _peer_ratio = adr_comparable_price(peer, price)
            stored: dict[str, SourcedFact] = {}
            for kind in MULTIPLE_KINDS:
                row = provider_rows.get(
                    PROVIDER_MULTIPLE_TEMPLATE.format(kind=kind, ticker=peer.ticker)
                )
                sourced = _as_sourced(row) if row is not None else None
                if sourced is not None:
                    stored[kind] = sourced
            bundles[peer.ticker] = _PeerBundle(
                ticker=peer.ticker,
                price=price,
                price_as_of=price_as_of,
                fundamentals=fundamentals.get(peer.id, {}),
                provider_multiples=stored,
                price_rejection=price_rejection,
            )
        return bundles

    def _peer_multiples(
        self, kind: str, bundles: dict[str, _PeerBundle]
    ) -> tuple[list[PeerMultiple], list[dict]]:
        """Peer multiples of one kind, with the rejected peers named.

        A rejected peer is not dropped silently: "this company had no price
        stored" is different from "this company is loss-making so its P/E is
        meaningless", and the difference belongs in the trace.
        """
        usable: list[PeerMultiple] = []
        rejected: list[dict] = []
        for ticker, bundle in sorted(bundles.items()):
            stored = bundle.provider_multiples.get(kind)
            if stored is not None and stored.value > 0:
                usable.append(
                    PeerMultiple(
                        ticker=ticker,
                        kind=kind,
                        value=stored.value,
                        source=stored.source_type or UNDECLARED_SOURCE,
                        as_of=stored.period,
                        method="provider_reported",
                    )
                )
                continue
            price = bundle.price
            shares = bundle.fundamentals.get("shares_diluted")
            spec = MULTIPLE_KINDS[kind]
            needs_shares = not (
                spec["side"] == "equity" and spec["denominator_basis"] == "per_share"
            )
            if price is None or (
                needs_shares
                and (shares is None or not math.isfinite(shares) or shares <= 0)
            ):
                # Acciones no positivas: el lado equity daba un múltiplo
                # negativo «baratísimo» y el lado EV lanzaba
                # RelativeMultipleError sin capturar, tumbando la
                # valoración entera por un solo par con el dato roto.
                rejected.append(
                    {
                        "ticker": ticker,
                        "multiple": kind,
                        "reason": bundle.price_rejection
                        or "no stored market price or no positive diluted shares",
                    }
                )
                continue
            reading = derive_multiple(
                kind,
                price=price,
                shares=shares,
                fundamentals=bundle.fundamentals,
                total_debt=bundle.fundamentals.get("total_debt"),
                cash=bundle.fundamentals.get("cash_and_equivalents"),
                net_debt=bundle.fundamentals.get("net_debt"),
            )
            if reading.value is None:
                rejected.append(
                    {"ticker": ticker, "multiple": kind, "reason": reading.reason, "status": reading.status}
                )
                continue
            usable.append(
                PeerMultiple(
                    ticker=ticker,
                    kind=kind,
                    value=reading.value,
                    source="financial_facts",
                    as_of=bundle.price_as_of or "N/D",
                    method="derived_from_facts",
                )
            )
        return usable, rejected

    @staticmethod
    def _comparable_price(context: ValuationContext) -> float | None:
        """Precio por accion ORDINARIA (ADR: precio / ratio), la base de los hechos.

        El multiplo propio (PER, EV/...) se calcula con EPS y acciones por
        ordinaria: con el precio del ADR salia N veces caro frente a los pares
        y el percentil del multiplo propio quedaba falseado (BABA 8:1).
        """
        comparable, _ratio = adr_comparable_price(context.company, context.current_price)
        return comparable

    def _own_reading(
        self, kind: str, context: ValuationContext, fundamentals: dict[str, float]
    ) -> MultipleReading:
        # nosemgrep: gerarai-money-none-to-zero -- derive_multiple devuelve lectura no disponible con price <= 0; un precio desconocido no produce multiplo
        price = float(self._comparable_price(context) or 0.0)
        return derive_multiple(
            kind,
            price=price,
            shares=fundamentals.get("shares_diluted"),
            fundamentals=fundamentals,
            total_debt=fundamentals.get("total_debt"),
            cash=fundamentals.get("cash_and_equivalents"),
            net_debt=fundamentals.get("net_debt"),
        )

    def _implied(
        self,
        kind: str,
        peer_multiple: float,
        stats: dict,
        context: ValuationContext,
        fundamentals: dict[str, float],
    ) -> tuple[dict[str, float | None], list[str]]:
        """Implied price at p25/median/p75, plus why a cell is empty.

        An empty cell is not a zero: it is either a missing own denominator or
        a non-positive earnings denominator, and the two are recorded
        separately so the screen can say "N/D because it is loss-making"
        instead of silently dropping the multiple.
        """
        out: dict[str, float | None] = {}
        notes: list[str] = []
        for label in ("p25", "median", "p75"):
            multiple = stats.get(label)
            if multiple is None:
                out[label] = None
                continue
            try:
                out[label] = implied_value(
                    kind=kind,
                    peer_multiple=multiple,
                    fundamentals=fundamentals,
                    # nosemgrep: gerarai-money-none-to-zero -- derive_multiple devuelve lectura no disponible con price <= 0; un precio desconocido no produce multiplo
                    price=float(self._comparable_price(context) or 0.0),
                    shares=fundamentals.get("shares_diluted"),
                    total_debt=fundamentals.get("total_debt"),
                    cash=fundamentals.get("cash_and_equivalents"),
                    net_debt=fundamentals.get("net_debt"),
                )
            except RelativeMultipleError as err:
                out[label] = None
                note = f"{kind} implied price unavailable: {err.reason}"
                if note not in notes:
                    notes.append(note)
        return out, notes

    def _headline(self, screens: dict[str, dict]) -> dict | None:
        for kind in MULTIPLE_PREFERENCE:
            screen = screens.get(kind)
            if screen is None or screen.get("status") != "ok":
                continue
            implied = screen.get("implied_value_per_share") or {}
            if implied.get("median") is None or implied.get("p25") is None or implied.get("p75") is None:
                continue
            if not screen.get("peer_stats", {}).get("peers"):
                continue
            return screen
        return None

    def _divergence(self, context: ValuationContext, relative_value: float) -> dict:
        """Run the standard DCF on the same context and publish the gap.

        A relative engine that never disagrees with a DCF is either right or
        one of them is being ignored. Running ``StandardDCFEngine`` on the same
        ``ValuationContext`` costs one extra valuation and is the only way the
        product can point at its own contradiction instead of choosing a
        winner.
        """
        if not context.snapshot.coherent:
            return {
                **divergence_report(
                    intrinsic_value=None,
                    relative_value=relative_value,
                    current_price=context.current_price,
                ),
                "dcf_firm": False,
                "blocking_warning": False,
            }
        try:
            intrinsic = StandardDCFEngine().value(context)
        except Exception:  # noqa: BLE001 - a sanity check must never break a valuation
            return {
                **divergence_report(
                    intrinsic_value=None,
                    relative_value=relative_value,
                    current_price=context.current_price,
                ),
                "dcf_firm": False,
                "blocking_warning": False,
            }
        intrinsic_value = intrinsic.get("expected_value")
        if intrinsic_value is None:
            report = divergence_report(
                intrinsic_value=None,
                relative_value=relative_value,
                current_price=context.current_price,
            )
            report["reason"] = (
                f"The FCFF DCF on this same snapshot returned "
                f"status={intrinsic.get('status')} with no expected value."
            )
            report["dcf_status"] = intrinsic.get("status")
            report["dcf_publishable"] = intrinsic.get("publishable") is True
            report["dcf_publication_blockers"] = [
                str(item).strip()
                for item in (intrinsic.get("publication_blockers") or [])
                if str(item).strip()
            ]
            report["dcf_firm"] = False
            report["blocking_warning"] = False
            return report
        report = divergence_report(
            intrinsic_value=float(intrinsic_value),
            relative_value=relative_value,
            current_price=context.current_price,
            threshold=DIVERGENCE_THRESHOLD,
        )
        dcf_blockers = [
            str(item).strip()
            for item in (intrinsic.get("publication_blockers") or [])
            if str(item).strip()
        ]
        # Firme = la cifra que el propio DCF publica como final: estado
        # ok, publicable y sin bloqueos, con esperado positivo. Cualquier
        # otra cosa (orientativo por WACC de tags, potencial extremo sin
        # evidencia fuerte, tabla parcial) se declara en la traza pero no
        # veta los múltiplos: disentir de una orientación no convierte en
        # orientación una lectura de pares que sí sostiene publicación.
        dcf_firm = (
            intrinsic.get("status") == "ok"
            and intrinsic.get("publishable") is True
            and not dcf_blockers
            and float(intrinsic_value) > 0
            and math.isfinite(float(intrinsic_value))
        )
        report["dcf_status"] = intrinsic.get("status")
        report["dcf_publishable"] = intrinsic.get("publishable") is True
        report["dcf_publication_blockers"] = dcf_blockers
        # Nombre histórico de la traza (guardaba la lista de bloqueos, no
        # un booleano): se conserva para lectores existentes.
        report["dcf_traceable_wacc"] = dcf_blockers
        report["dcf_firm"] = dcf_firm
        report["blocking_warning"] = bool(report.get("warning")) and dcf_firm
        return report

    def _evidence_confidence(
        self, context: ValuationContext, fundamentals: dict[str, float]
    ) -> float:
        rows = latest_facts(
            context.db,
            context.company.id,
            sorted({alias for group in FUNDAMENTAL_ALIASES.values() for alias in group}),
            cutoff=context_split_cutoff(context), as_of=context.as_of,
        )
        if not rows:
            return 0.0
        return sum(fact.confidence for fact in rows.values()) / len(rows)
