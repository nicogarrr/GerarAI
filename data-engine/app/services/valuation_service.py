"""Company valuation orchestration — engine registry, no bootstrap fair values."""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.errors import redact_secrets
from app.core.local_date import local_today
from app.models import Company, MarketPrice, Position, ValuationModel, ValuationOutput
from app.services.decision_valuation_units import listed_basis, positive_value
from app.services.decision_valuation_units import value_currency as verified_value_currency
from app.services.price_units import listing_price, price_in_currency
from app.services.split_adjustment import split_after_price, split_events_by_company
from app.valuation.call_cache import valuation_call_cache
from app.valuation.currency import (
    canonical_currency_code,
    is_currency_code,
    listing_quote_unit,
    normalize_currency,
    resolve_fx,
    scale_per_share_outputs,
    to_major_units,
)
from app.valuation.dcf_fcff import TerminalFCFNotPositiveError, WaccNotAboveTerminalGrowthError
from app.valuation.engines import resolve, resolve_engine_key
from app.valuation.engines.base import (
    MODEL_VERSION,
    WACC_ABOVE_TERMINAL_GROWTH,
    ValuationContext,
    ValuationEngine,
    apply_publication_blockers,
    insufficient_from_context,
    insufficient_result,
    wacc_terminal_growth_reason,
)
from app.valuation.engines.registry import declared_engine_fallback
from app.valuation.engines.scenario_engine import SCENARIO_FALLBACK_REASONS
from app.valuation.implied_growth_note import implied_growth_vs_history
from app.valuation.margin_convention import (
    MARGIN_OF_SAFETY_CONVENTION,
    REASON_RATIO_OUT_OF_BAND,
    guarded_margin_of_safety,
)
from app.valuation.normalized_fcf import fy_history
from app.valuation.point_in_time import (
    PRECISION_UNKNOWN,
    assert_filing_no_lookahead,
    assert_period_no_lookahead,
    resolve_as_of,
)
from app.valuation.pre_revenue_track_record import pre_revenue_track_record
from app.valuation.sbc_note import SBC_HISTORY_METRICS, sbc_adjustment
from app.valuation.scenario_model import build_reconciliation
from app.valuation.track_record import dcf_track_record


def _free_data_trace(db: Session, company: Company) -> dict | None:
    """Best-effort: expone metadata.free_data.recent_filings en el trace.

    Lee los Document de la compañía y devuelve los recent_filings del
    primero que los tenga. Nunca lanza excepciones.
    """
    try:
        from app.models import Document

        docs = list(db.scalars(select(Document).where(Document.company_id == company.id).limit(20)).all())
        for doc in docs:
            meta = getattr(doc, "metadata_", None) or {}
            free_data = meta.get("free_data") or {}
            recent_filings = free_data.get("recent_filings") or []
            if recent_filings:
                return {"recent_filings": recent_filings}
        return None
    except Exception:
        return None


def _assert_no_lookahead_guard(valuation: dict, *, as_of: date | None = None) -> None:
    """Falla cerrado ante periodos o filings futuros y deja rastro del cutoff.

    Cada periodo se contrasta con la PRECISION que el propio periodo declare: un
    ``"2025-09-30:FY"`` de la ingesta SEC/ESEF se compara contra su fecha de
    cierre, no contra su ano. Comparar solo el ano admitia cierres meses en el
    futuro siempre que coincidieran con el ano del cutoff (con as_of 2025-03-31,
    un "2025-09-30:FY" pasaba porque 2025 > 2025 es falso).

    Lo que no se puede interpretar ("FY", "unknown") no dispara error, pero se
    registra como opaco en ``trace["point_in_time"]``: la cobertura del guard
    tiene que poder auditarse, que es como una comprobacion ciega se hizo pasar
    por cobertura. Ese bloque incluye de donde salio el cutoff, porque un as_of
    deducido (hoy) en vez de pedido tiene que ser distinguible al leer una
    valoracion persistida.
    """
    trace = valuation.get("trace")
    if not isinstance(trace, MutableMapping):
        # Sin `or {}`: un trace vacio es un Mapping valido y hay que auditarlo
        # sobre el dict de verdad, no sobre una copia que se pierde al salir.
        return

    resolution = resolve_as_of(as_of=as_of, valuation=valuation, trace=trace)
    cutoff = resolution.cutoff

    periods: dict[str, object] = {}
    raw_periods = trace.get("periods")
    if isinstance(raw_periods, Mapping):
        periods.update({str(label): value for label, value in raw_periods.items()})

    snapshot = trace.get("snapshot")
    if isinstance(snapshot, Mapping):
        for key in ("as_of", "income_statement", "balance_sheet", "shares"):
            if snapshot.get(key) is not None:
                periods.setdefault(f"snapshot.{key}", snapshot[key])

    by_precision: dict[str, int] = {}
    opaque_periods: list[str] = []
    for label, raw_period in periods.items():
        bounds = assert_period_no_lookahead(as_of=cutoff, period=raw_period, label=f"valuation {label}")
        by_precision[bounds.precision] = by_precision.get(bounds.precision, 0) + 1
        if bounds.precision == PRECISION_UNKNOWN:
            opaque_periods.append(f"valuation {label} {raw_period}")

    filings_checked = 0
    provenance = trace.get("input_provenance")
    if isinstance(provenance, Mapping):
        for label, entry in provenance.items():
            if isinstance(entry, Mapping) and entry.get("filed") is not None:
                assert_filing_no_lookahead(as_of=cutoff, filed=entry["filed"], label=f"valuation {label}")
                filings_checked += 1

    trace["point_in_time"] = {
        "as_of": cutoff.isoformat(),
        "as_of_source": resolution.source,
        "as_of_inferred": resolution.inferred,
        "periods_checked": len(periods),
        "by_precision": by_precision,
        "opaque_periods": opaque_periods,
        **({"filings_checked": filings_checked} if filings_checked else {}),
    }
    if opaque_periods:
        # Periodos no declarados/no interpretables: no pasan en silencio.
        # Quedan como aviso visible en la valoración (no solo en la traza)
        # porque el guard no pudo demostrar que no sean lookahead.
        warning = (
            "Point-in-time: "
            f"{len(opaque_periods)} periodo(s) sin fecha declarada interpretable "
            f"({'; '.join(opaque_periods)}); no se pudo demostrar que fueran "
            f"conocibles a {cutoff.isoformat()}."
        )
        trace["point_in_time"]["opaque_periods_warning"] = warning
        warnings = valuation.get("warnings")
        if isinstance(warnings, list):
            if warning not in warnings:
                warnings.append(warning)
        elif warnings is None:
            valuation["warnings"] = [warning]


@dataclass(frozen=True)
class ModelPrice:
    """Precio del modelo en la divisa PRINCIPAL del listado, con su fecha."""

    value: float
    currency: str
    as_of: date | None
    source: str  # "market_close" | "intraday_quote" | "position_mark"
    # "declared": unidad explícita del proveedor con procedencia verificable.
    # "inferred": metadatos/defaults o filas en las que no se distingue su origen.
    currency_origin: str = "inferred"


def resolve_model_price(
    db: Session, company_id: int, as_of: date | None = None, today: date | None = None,
) -> ModelPrice | None:
    """El precio real mas FRESCO del valor, en unidad principal; None si no hay.

    Candidatos: el último cierre de ``MarketPrice`` hasta hoy o hasta un
    ``as_of`` anterior y el mark de una posicion ABIERTA (``quantity > 0``), con la fecha
    ``Position.as_of`` que escriben la reconstruccion, IBKR y el refresco de
    mercado. Gana el mas reciente; a igual fecha, el cierre oficial. Un mark
    sin fecha fiable (fila manual) solo sirve si no hay ningun cierre. Antes se
    preferia el mark de cualquier fila de posicion (incluida una cerrada,
    elegida con ``limit(1)`` sin orden) aunque hubiera un cierre mas nuevo.

    Unidades: el cierre se guarda como lo da el proveedor (Londres en
    peniques); aqui se pasa a la divisa principal del listado (GBX/100 ->
    GBP), igual que el mark (``Position.currency``). Con cutoff el mark no se
    usa: es el precio de la posicion HOY, no a esa fecha.
    """
    company = db.get(Company, company_id)
    ticker = getattr(company, "ticker", None)
    company_currency = getattr(company, "currency", None)
    quote_unit = listing_quote_unit(ticker, company_currency)

    close: ModelPrice | None = None
    today = today or local_today()
    cutoff = min(as_of, today) if as_of is not None else today
    price_query = select(MarketPrice).where(
        MarketPrice.company_id == company_id, MarketPrice.date <= cutoff,
    )
    market_price = db.scalar(price_query.order_by(desc(MarketPrice.date)).limit(1))
    if market_price and market_price.close and float(market_price.close) > 0:
        major = normalize_currency(quote_unit)[0] or "USD"
        converted = price_in_currency(
            market_price.close, quote_currency=market_price.quote_currency,
            target_currency=major, company=company,
        )
        price_currency = major
        if (
            converted is None
            and market_price.quote_currency
            and (market_price.source or "").lower() == "yfinance"
        ):
            # La divisa del precio es la de la COTIZACION que declara Yahoo
            # (SHEL.L: GBp), no la de las cuentas (USD). Se expresa en su
            # divisa principal y _reconcile_currency la pasa a la de las
            # cuentas con FX. Solo filas yfinance: las FMP/Finnhub antiguas
            # de emisores no-US llevan USD del gemelo americano (F159).
            listed = listing_price(
                market_price.close, quote_currency=market_price.quote_currency, company=company,
            )
            if listed is not None:
                converted, price_currency = listed
        if converted is not None:
            raw_source = (market_price.source or "").lower()
            source = (
                "intraday_quote"
                if any(token in raw_source for token in ("intraday", "spot", "quote"))
                else "market_close"
            )
            close = ModelPrice(
                value=float(converted),
                currency=price_currency,
                as_of=market_price.date,
                source=source,
                currency_origin=(
                    "declared"
                    if is_currency_code(market_price.quote_currency)
                    # Algunos caminos de refresco rellenan USD sin que el
                    # proveedor lo declare; esas filas son indistinguibles.
                    and not (price_currency == "USD" and raw_source.strip() in {"fmp", "finnhub"})
                    else "inferred"
                ),
            )

    mark: ModelPrice | None = None
    if as_of is None:
        position = db.scalar(
            select(Position)
            .where(
                Position.company_id == company_id,
                Position.quantity > 0,
                Position.market_price > 0,
                Position.as_of <= cutoff,
            )
            .order_by(desc(Position.as_of), desc(Position.id))
            .limit(1)
        )
        from app.services.portfolio_ledger_service import trade_price_fallbacks

        if position is not None and position.company_id in trade_price_fallbacks(
            db, [position], tenant_id=position.tenant_id
        ):
            # Sin cotización real el mark del ledger es el precio de tu propia
            # operación (auditoría A3): no es un precio de mercado.
            position = None
        if position is not None:
            converted = to_major_units(position.market_price, position.currency or quote_unit)
            if converted is not None and converted.value > 0:
                # Una fila "manual" toma ``as_of`` del default de la columna
                # (hoy al insertarla): no es la fecha del precio (F348). Solo
                # los marks del libro, IBKR o el refresco declaran fecha.
                dated = (position.source or "manual") != "manual"
                mark = ModelPrice(
                    value=converted.value,
                    currency=converted.currency,
                    as_of=position.as_of if dated else None,
                    source="position_mark",
                    # Position.currency tiene default ORM "USD": un valor no vacío
                    # NO prueba que la posición declarara su divisa (puede ser el
                    # default). Sin procedencia independiente, el mark nunca
                    # sostiene una afirmación denominada: siempre "inferred".
                    currency_origin="inferred",
                )

    if close is None:
        return mark
    if mark is None:
        return close
    if mark.as_of is not None and close.as_of is not None and mark.as_of > close.as_of:
        return mark
    return close


def _position_price(db: Session, company_id: int, as_of: date | None = None) -> float | None:
    """Return a real market price or None. Never invent a placeholder price.

    Ver :func:`resolve_model_price`: el mas fresco, en unidad principal."""
    resolved = resolve_model_price(db, company_id, as_of)
    return resolved.value if resolved is not None else None


def _position_price_as_of(db: Session, company_id: int, as_of: date | None = None) -> str | None:
    """Fecha (ISO) del precio que ``_position_price`` resuelve, con la misma
    precedencia. None si no hay precio o la fuente no declara fecha. La ficha
    lo usa para rotular el precio del modelo con su fecha, nunca como precio
    actual."""
    resolved = resolve_model_price(db, company_id, as_of)
    if resolved is None or resolved.as_of is None:
        return None
    return resolved.as_of.isoformat()


def _reconcile_currency(
    db: Session,
    context: ValuationContext,
    *,
    price_currency: str | None,
    on: date,
    extra_units: Iterable[str | None] = (),
) -> dict:
    """Comprueba que hechos y precio estan en la misma divisa o se pueden convertir.

    Devuelve ``status``:
    - ``"same"``: hechos y precio en la misma divisa;
    - ``"converted"``: distinta divisa con un tipo point-in-time valido
      (``price_to_reporting`` / ``reporting_to_listing`` son los factores);
    - ``"reporting_only"``: hechos en una divisa probada, sin precio comparable;
    - ``"unknown"``: no hay hechos monetarios en el snapshot (no hay nada que
      comparar; el motor dira que le faltan entradas);
    - ``"blocked"``: hechos en varias divisas entre si, o sin tipo de cambio
      valido (``missing_inputs`` dice cual).
    """
    facts = getattr(getattr(context, "snapshot", None), "facts", None) or {}
    # Estas métricas son ratios por contrato. Una fila corrupta que diga
    # "USD" no prueba que exista un importe USD ni impide el fallback de FCF.
    units = [getattr(fact, "unit", None) for metric, fact in facts.items()
             if metric not in {"fcf_margin", "revenue_growth"}]
    # Hechos que el motor lee fuera del snapshot (NAV publicado, segmentos).
    units.extend(extra_units)
    # Los motores consumen los valores crudos del snapshot. No se puede
    # etiquetar GBX como GBP sin escalar, ni mezclar ambos dentro del motor.
    heads = [str(unit or "").split("/", 1)[0].strip() for unit in units]
    units_by_scale = {
        normalize_currency(head): canonical_currency_code(head)
        for head in sorted(heads, reverse=True) if is_currency_code(head)
    }
    found = set(units_by_scale.values())
    base: dict = {
        "price_currency": price_currency,
        "reporting_currency": None,
        "fx": None,
        "fx_date": on.isoformat(),
    }
    if not found:
        return {**base, "status": "unknown"}
    if len(found) > 1:
        return {
            **base,
            "status": "blocked",
            "reason": "currency_mismatch_in_facts",
            "reporting_currencies": sorted(found),
            "missing_inputs": ["single_reporting_currency"],
        }
    reporting = next(iter(found))
    base["reporting_currency"] = reporting
    if price_currency is None:
        return {**base, "status": "reporting_only"}
    if reporting == canonical_currency_code(price_currency):
        return {**base, "status": "same"}
    to_reporting = resolve_fx(db, price_currency, reporting, on)
    if to_reporting is None:
        return {
            **base,
            "status": "blocked",
            "reason": "currency_mismatch_no_fx",
            "missing_inputs": [f"fx_rate:{reporting}/{price_currency.upper()}"],
        }
    return {
        **base,
        "status": "converted",
        "fx": to_reporting.as_trace(),
        "price_to_reporting": to_reporting.rate,
        "reporting_to_listing": 1.0 / to_reporting.rate,
    }


def _currency_blocked_result(engine: ValuationEngine, context: ValuationContext, gate: dict) -> dict:
    """Resultado bloqueado: sin valores ni margen de seguridad, con el motivo."""
    company = context.company
    if gate.get("reason") == "currency_mismatch_in_facts":
        reason = (
            "Los datos financieros estan en varias divisas "
            f"({', '.join(gate.get('reporting_currencies') or [])}): no se mezclan."
        )
    else:
        reason = (
            f"Los datos estan en {gate.get('reporting_currency')} y el precio en "
            f"{gate.get('price_currency')}, y no hay tipo de cambio a "
            f"{gate.get('fx_date')} (tabla BCE): no se compara un valor y un "
            "precio en divisas distintas."
        )
    return insufficient_result(
        ticker=company.ticker,
        model_type=company.valuation_model,
        engine_key=engine.key,
        current_price=context.current_price,
        missing_inputs=list(gate.get("missing_inputs") or []),
        reason=reason,
        snapshot=context.snapshot,
        extra_trace={"currency_gate": {k: v for k, v in gate.items()}},
    )


logger = logging.getLogger(__name__)


# Motores con su propio N/D honesto o ya genericos: sin respaldo por multiplos.
_NO_SECTOR_FALLBACK = frozenset(
    {"standard_dcf", "pre_revenue", "relative_multiples", "scenario", "nd_capital_markets"}
)
# Motores sobre flujo de caja libre con ingresos: llevan el contraste por
# múltiplos de comparables (el de escenarios parte del mismo DCF).
_RELATIVE_CROSS_CHECK_ENGINES = frozenset({"standard_dcf", "scenario"})
# Motores sectoriales cuyos ingresos/EBITDA/FCF consolidados no son del
# accionista (minoritarios, filiales cotizadas, reservas): su respaldo por
# comparables solo admite multiplos sobre el beneficio atribuible.
_CONSOLIDATED_FLOW_ENGINES = frozenset({"holding_company", "sotp", "insurer", "bank"})
_EQUITY_LEVEL_MULTIPLES = frozenset({"pe", "pb"})


def _scenario_engine_fallback(result: dict) -> dict | None:
    """El respaldo que declaró el motor de escenarios, si volvió a otro motor."""
    fallback = (result.get("trace") or {}).get("engine_fallback")
    if isinstance(fallback, dict) and fallback.get("reason") in SCENARIO_FALLBACK_REASONS:
        return fallback
    return None


def _resolved_model_type(result: dict, company: Company) -> str:
    """Modelo que se presenta/persiste: el motor que corrio, no el declarado.

    Con ``valuation_model="unassigned"`` (stub sin clasificar) el resultado
    salia con model_type «unassigned» y la ficha pintaba «Valoracion
    bloqueada: sin asignar» aunque un motor concreto (holding, DCF...) habia
    corrido y su clave viajaba en la traza. El declarado queda en
    trace.declared_model; model_type nombra el motor resuelto."""
    declared = str(result.get("model_type") or "").strip()
    if declared and declared.lower() != "unassigned":
        return declared
    trace = result.get("trace") if isinstance(result.get("trace"), dict) else {}
    resolved = trace.get("resolved_engine") or trace.get("engine")
    return str(resolved) if resolved else _engine_that_ran(result, company)


def _engine_that_ran(result: dict, company: Company) -> str:
    """Motor que de verdad corrió: el resuelto, o el respaldo del de escenarios."""
    fallback = _scenario_engine_fallback(result)
    if fallback is not None and fallback.get("resolved_engine"):
        return str(fallback["resolved_engine"])
    return resolve_engine_key(company)


#: Un valor orientativo del respaldo por múltiplos más de estas veces por encima
#: del precio no se publica: con los pares bien elegidos un holding sin SOTP no
#: vale 3x lo que cotiza; cuando sale así es el grupo de comparables (BABA:
#: mediana de PER de 369x) y la traza lo cuenta en vez de enseñarlo.
INDICATIVE_MAX_PRICE_RATIO = 3.0


def _indicative_value_to_price_ratio(margin: object) -> float | None:
    """Valor / precio a partir del margen de seguridad del motor relativo.

    El margen ya está en la base comparable (acción ordinaria frente a precio
    por ordinaria en ADR), ``margen = (valor - precio) / valor``, así que
    ``valor / precio = 1 / (1 - margen)`` sin volver a convertir divisas.
    """
    if not isinstance(margin, (int, float)) or isinstance(margin, bool) or not math.isfinite(margin):
        return None
    if margin >= 1:
        return math.inf
    return 1.0 / (1.0 - float(margin))


def _inferred_screen_fallback(
    cross: dict,
    insufficient: dict,
    *,
    sector_engine: str,
    allowed: frozenset[str] | None,
    price: float | None,
    withheld_reason: str,
) -> dict | None:
    """Valor INFERIDO orientativo desde una pantalla de múltiplos saneada.

    Orden del dueño (14-dic-2026): antes que un «Sin valor justo» mudo,
    inferir con el modelo y supuestos etiquetados a la vista, nunca como
    oficial. Cuando el múltiplo titular no sirve (consolidado en un
    holding, o mediana de pares absurda tipo BABA 369x), se busca otra
    pantalla del MISMO contraste (PER/P-VC primero: son sobre lo
    atribuible) cuyo valor implícito caiga en la banda de plausibilidad
    0,2x-3x el precio. Sin pantalla saneada no se inventa nada: None y el
    N/D original se sirve con su motivo.

    La cifra sale siempre ``publishable=False`` con bloqueos
    ``sector_engine_fallback`` + ``inferred_assumptions``, rango p25-p75 de
    los pares, confianza baja declarada y la procedencia del contraste
    (hechos, periodos, grupo de pares) en la traza.
    """
    screens = cross.get("screens")
    if not isinstance(screens, dict):
        return None
    preference = ("pe", "pb", "ev_to_ebitda", "p_to_fcf", "ev_to_sales")
    chosen: tuple[str, dict] | None = None
    for kind in preference:
        if allowed is not None and kind not in allowed:
            continue
        screen = screens.get(kind)
        if not isinstance(screen, dict):
            continue
        median = screen.get("median")
        if not isinstance(median, (int, float)) or isinstance(median, bool) or median <= 0:
            continue
        if price is not None and price > 0 and not (0.2 <= median / price <= INDICATIVE_MAX_PRICE_RATIO):
            continue
        chosen = (kind, screen)
        break
    if chosen is None:
        return None
    kind, screen = chosen
    median = float(screen["median"])
    bear = float(screen["p25"]) if isinstance(screen.get("p25"), (int, float)) and screen["p25"] > 0 else median
    bull = float(screen["p75"]) if isinstance(screen.get("p75"), (int, float)) and screen["p75"] > 0 else median
    bear, bull = min(bear, median), max(bull, median)
    # ADR: las pantallas van por acción ordinaria; el factor a la unidad
    # cotizada se deduce del propio contraste (listed/base), nunca se asume.
    listed = None
    if cross.get("adr_ratio"):
        listed_cross = cross.get("listed_share_values")
        base_cross = cross.get("base_value")
        if not (isinstance(listed_cross, dict) and isinstance(listed_cross.get("base"), (int, float))
                and isinstance(base_cross, (int, float)) and base_cross > 0):
            return None
        factor = float(listed_cross["base"]) / float(base_cross)
        listed = {"bear": bear * factor, "base": median * factor, "bull": bull * factor,
                  "expected": median * factor}
    label = RANGE_MULTIPLE_LABELS.get(kind, kind)
    peer_median = screen.get("peer_median_multiple")
    peer_count = screen.get("peer_set_size")
    assumptions = [
        f"múltiplo {label} de comparables aplicado a la cifra propia reportada",
        "rango = percentiles 25-75 de los pares; cifra central = mediana",
        f"el motor sectorial ({sector_engine}) no pudo calcular: {withheld_reason}",
    ]
    if isinstance(peer_median, (int, float)):
        assumptions.append(f"mediana de pares {label} = {float(peer_median):.1f}x".replace(".", ","))
    if isinstance(peer_count, int) and peer_count > 0:
        assumptions.append(f"{peer_count} comparables")
    missing = list(insufficient.get("missing_inputs") or [])
    result = dict(insufficient)
    result.update({
        "status": "partial",
        "publishable": False,
        "publication_blockers": ["sector_engine_fallback", "inferred_assumptions"],
        "missing_inputs": [],
        "bear_value": bear,
        "base_value": median,
        "bull_value": bull,
        "expected_value": median,
        "margin_of_safety": guarded_margin_of_safety(median, price)[0],
        "listed_share_values": listed,
        "adr_ratio": cross.get("adr_ratio"),
    })
    trace = dict(insufficient.get("trace") or {})
    trace.update({
        "engine": "relative_multiples",
        "status": "partial",
        "publishable": False,
        "publication_blockers": ["sector_engine_fallback", "inferred_assumptions"],
        "inferred_fallback": {
            "kind": kind,
            "label": label,
            "confidence": "baja",
            "assumptions": assumptions,
            "range": {"low": bear, "high": bull},
            "peer_median_multiple": peer_median,
            "peer_set_size": peer_count,
            "sector_engine": sector_engine,
            "sector_missing_inputs": missing,
            "withheld_headline": cross.get("headline_multiple"),
            "withheld_reason": withheld_reason,
            "sources": cross.get("provenance"),
        },
        "notice": (
            f"Valor INFERIDO orientativo por {label} de comparables (confianza baja, "
            f"supuestos a la vista): {withheld_reason}. No es un dato oficial."
        ),
    })
    result["trace"] = trace
    result.setdefault("cross_checks", {})["relative_multiples"] = cross
    result["estimated_inputs"] = [
        *(insufficient.get("estimated_inputs") or []),
        {
            "metric": "valor_justo_inferido",
            "status": "inferred_assumptions",
            "method": f"{label} de comparables (inferido, confianza baja)",
            "note": "; ".join(assumptions),
            "estimated": True,
        },
    ]
    return result


def _sector_fallback(
    db: Session,
    company: Company,
    context: ValuationContext,
    insufficient: dict,
    *,
    to_listing: float | None,
    price_currency: str | None,
    reporting_currency: str | None,
    listing_price: float | None = None,
) -> dict:
    """Respaldo ORIENTATIVO por multiplos de comparables cuando el motor
    sectorial (aseguradora, REIT, holding, banco...) no tiene sus datos.

    Owner 3-nov-2026: «que salgan las tesis» en vez de «datos insuficientes».
    El motor de multiplos se auto-rechaza sin acciones, precio o peers; si
    tampoco da cifra, se devuelve el N/D original intacto. Con cifra, el
    resultado es siempre orientativo (blocker ``sector_engine_fallback``) y
    la traza conserva por que el motor sectorial no pudo calcular.
    """
    cross = _relative_multiples_cross_check(
        db,
        company,
        context,
        resolved_engine="standard_dcf",
        to_listing=to_listing,
        price_currency=price_currency,
        reporting_currency=reporting_currency,
    )
    if not isinstance(cross, dict) or cross.get("status") == "insufficient_data":
        return insufficient
    if not any(
        isinstance(cross.get(key), (int, float)) and not isinstance(cross.get(key), bool)
        and math.isfinite(cross[key]) and cross[key] > 0
        for key in ("expected_value", "base_value")
    ):
        # Un respaldo con esperado/base no positivo es un escenario negativo
        # disfrazado de valor justo (pre-ingresos/quema): N/D original con su
        # motivo, nunca cifra negativa ni margen sobre ella.
        return insufficient
    sector_engine = (insufficient.get("trace") or {}).get("engine") or resolve_engine_key(company)
    headline = cross.get("headline_multiple")
    if sector_engine in _CONSOLIDATED_FLOW_ENGINES and headline not in _EQUITY_LEVEL_MULTIPLES:
        # BN (8-nov-2026): EV/Ventas 6,3x sobre 75.100 M de ingresos
        # CONSOLIDADOS daba 71/98/111 $ contra 41,38 $ de precio (bajista por
        # encima del precio). En un holding, una aseguradora o un banco los
        # ingresos, el EBITDA y el FCF consolidados incluyen lo que es de los
        # minoritarios y de las filiales cotizadas: no son del accionista. Solo
        # un multiplo sobre el beneficio o el patrimonio atribuibles (PER, P/VC)
        # sirve de respaldo; el resto se retiene y se dice por que.
        withheld = dict(insufficient)
        withheld_trace = dict(insufficient.get("trace") or {})
        withheld_trace["sector_engine_fallback_withheld"] = {
            "headline_multiple": headline,
            "peer_median": cross.get("peer_median"),
            "sector_engine": sector_engine,
            "allowed_multiples": sorted(_EQUITY_LEVEL_MULTIPLES),
            "indicative_values": {
                key: cross.get(key) for key in ("bear_value", "base_value", "bull_value")
            },
            "reason": (
                f"Valor orientativo por {RANGE_MULTIPLE_LABELS.get(str(headline), headline)} retenido: "
                f"en un {sector_engine} las cifras consolidadas incluyen la parte de "
                "minoritarios y filiales; solo el PER o el P/VC sobre lo atribuible "
                "sirven de respaldo."
            ),
        }
        # Antes de retener: una pantalla PER/P-VC del mismo contraste sí es
        # sobre lo atribuible; si da un valor saneado se sirve INFERIDO con
        # supuestos a la vista en vez del «Sin valor justo» (BN, 14-dic-2026).
        rescued = _inferred_screen_fallback(
            cross, insufficient, sector_engine=str(sector_engine),
            allowed=_EQUITY_LEVEL_MULTIPLES,
            price=listing_price if listing_price is not None else getattr(context, "current_price", None),
            withheld_reason=withheld_trace["sector_engine_fallback_withheld"]["reason"],
        )
        if rescued is not None:
            return rescued
        withheld["trace"] = withheld_trace
        return withheld
    ratio = _indicative_value_to_price_ratio(cross.get("margin_of_safety"))
    if ratio is None:
        # Sin margen (precio no comparable en la corrida del contraste) el
        # cociente se calcula valor/precio en la misma base cotizada; sin
        # esto un respaldo bloqueado publicaba cualquier escala (holding con
        # valor FCF 30x el precio) porque el unico freno era el margen.
        price = listing_price if listing_price is not None else getattr(context, "current_price", None)
        value = cross.get("expected_value") or cross.get("base_value")
        if (
            not cross.get("adr_ratio")
            and isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0
            and isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
        ):
            ratio = float(value) / float(price)
    if ratio is not None and not (0.2 <= ratio <= INDICATIVE_MAX_PRICE_RATIO):
        withheld = dict(insufficient)
        withheld_trace = dict(insufficient.get("trace") or {})
        withheld_trace["sector_engine_fallback_withheld"] = {
            "value_to_price_ratio": ratio,
            "max_price_ratio": INDICATIVE_MAX_PRICE_RATIO,
            "headline_multiple": cross.get("headline_multiple"),
            "peer_median": cross.get("peer_median"),
            "peer_set_fallback_only": cross.get("peer_set_fallback_only"),
            "reason": (
                f"Valor orientativo por múltiplos retenido: {ratio:.1f}x el precio "
                f"(banda 0,2x-{INDICATIVE_MAX_PRICE_RATIO:g}x). Un respaldo por comparables "
                "tan lejos del precio es un fallo de los pares, no una valoración."
            ),
        }
        # BABA: la mediana de pares del titular era absurda (369x), pero
        # otra pantalla del mismo contraste puede dar un valor saneado.
        # Se sirve INFERIDO (confianza baja, supuestos y rango a la vista);
        # sin pantalla en banda se retiene como antes, con su motivo.
        # En un motor consolidado (holding/banco/aseguradora/SOTP) solo
        # pantallas sobre lo atribuible (PER/P-VC): rescatar con EV/EBITDA
        # consolidado reintroduce el error de BN por la puerta de atrás.
        rescued = _inferred_screen_fallback(
            cross, insufficient, sector_engine=str(sector_engine),
            allowed=_EQUITY_LEVEL_MULTIPLES if sector_engine in _CONSOLIDATED_FLOW_ENGINES else None,
            price=listing_price if listing_price is not None else getattr(context, "current_price", None),
            withheld_reason=withheld_trace["sector_engine_fallback_withheld"]["reason"],
        )
        if rescued is not None:
            return rescued
        withheld["trace"] = withheld_trace
        return withheld
    missing = list(insufficient.get("missing_inputs") or [])
    result = dict(insufficient)
    for key in ("bear_value", "base_value", "bull_value", "expected_value", "margin_of_safety",
                "listed_share_values", "adr_ratio"):
        if key in cross:
            result[key] = cross[key]
    result["status"] = "partial"
    result["publishable"] = False
    result["publication_blockers"] = ["sector_engine_fallback"]
    result["missing_inputs"] = []
    trace = dict(insufficient.get("trace") or {})
    trace.update({
        "engine": "relative_multiples",
        "status": "partial",
        "publishable": False,
        "publication_blockers": ["sector_engine_fallback"],
        "sector_engine_fallback": {
            "sector_engine": sector_engine,
            "sector_missing_inputs": missing,
            "sector_reason": (insufficient.get("trace") or {}).get("reason"),
            "headline_multiple": cross.get("headline_multiple"),
            "peer_median": cross.get("peer_median"),
            "peer_set_fallback_only": cross.get("peer_set_fallback_only"),
        },
        "notice": (
            "Valoración orientativa por múltiplos de comparables: el motor "
            f"sectorial ({sector_engine}) no tiene sus datos ({', '.join(missing) or 'N/D'})."
        ),
    })
    result["trace"] = trace
    result.setdefault("cross_checks", {})["relative_multiples"] = cross
    result["estimated_inputs"] = [
        *(insufficient.get("estimated_inputs") or []),
        {
            "metric": "motor",
            "status": "sector_fallback",
            "method": "múltiplos de comparables (orientativo)",
            "note": f"faltan datos del motor sectorial {sector_engine}: {', '.join(missing) or 'N/D'}",
            "estimated": True,
        },
    ]
    return result


#: Motores sin respaldo sectorial que sí admiten el respaldo INFERIDO por
#: pantalla saneada cuando no dan cifra: un DCF estándar sin inputs
#: (CHTR/HIMS) o una quema de caja pre-ingresos sin margen objetivo con
#: fuente (ASTS/RKLB/ONDS/KRKNF) no tienen por qué salir «No evaluable»
#: si una pantalla de comparables con datos reales cae en banda. Solo la
#: pantalla inferida etiquetada (confianza baja, supuestos a la vista),
#: nunca el titular del contraste ni una cifra pre-revenue inventada:
#: sin pantalla en 0,2x-3x el precio se sirve el N/D original con su motivo.
#: ``scenario`` parte del mismo DCF y lleva el mismo contraste de pares.
_INFERRED_ONLY_ENGINES = frozenset({"standard_dcf", "pre_revenue", "scenario"})


def _result_has_positive_value(result: dict) -> bool:
    """¿El resultado trae una cifra por acción positiva comparable?

    Misma lectura que el valor justo canónico: esperado/base, o su versión
    por acción cotizada (``listed_share_values``) en un ADR.
    """
    listed = result.get("listed_share_values")
    candidates = [result.get("expected_value"), result.get("base_value")]
    if isinstance(listed, dict):
        candidates += [listed.get("expected"), listed.get("base")]
    return any(
        isinstance(value, (int, float)) and not isinstance(value, bool)
        and math.isfinite(value) and value > 0
        for value in candidates
    )


def _needs_inferred_fallback(result: dict, engine: str) -> bool:
    """Sin cifra del motor: respaldo inferido etiquetado, no N/D mudo.

    Cubre ``insufficient_data``/``quema_de_caja`` y también el ``partial``
    sin valor positivo (NVDA, auditoría 14-dic-2026: el DCF corría con
    datos, el esperado salía N/D explicado y la ficha quedaba «no
    publicable» sin respaldo, porque el respaldo solo saltaba con
    ``insufficient_data``). Un ``partial`` CON cifra orientativa (p. ej.
    bloqueos de trazabilidad) no se sustituye: ya se sirve etiquetado.
    """
    if engine not in _INFERRED_ONLY_ENGINES:
        return False
    if result.get("status") in ("insufficient_data", "quema_de_caja"):
        return True
    return (
        result.get("status") == "partial"
        and not result.get("publishable")
        and not _result_has_positive_value(result)
    )


def _inferred_only_fallback(
    db: Session,
    company: Company,
    context: ValuationContext,
    insufficient: dict,
    *,
    engine: str,
    to_listing: float | None,
    price_currency: str | None,
    reporting_currency: str | None,
    listing_price: float | None,
) -> dict:
    """Pantalla de múltiplos saneada como valor INFERIDO orientativo.

    Reusa el contraste de comparables (hechos reales de pares) y solo
    sirve la pantalla cuya mediana cae en 0,2x-3x el precio de listado;
    el resultado sale ``publishable=False`` con bloqueos
    ``sector_engine_fallback`` + ``inferred_assumptions`` y la traza de
    supuestos de ``_inferred_screen_fallback``. Sin pantalla saneada,
    el insuficiente original intacto.
    """
    if listing_price is None or listing_price <= 0:
        return insufficient
    cross = _relative_multiples_cross_check(
        db,
        company,
        context,
        resolved_engine="standard_dcf",
        to_listing=to_listing,
        price_currency=price_currency,
        reporting_currency=reporting_currency,
    )
    if not isinstance(cross, dict) or cross.get("status") == "insufficient_data":
        return insufficient
    missing = list(insufficient.get("missing_inputs") or [])
    # El motivo exacto viaja con el respaldo: en un ``partial`` sin cifra
    # (NVDA) no faltan inputs, el esperado salió N/D explicado en
    # ``scenario_notes`` y/o hay bloqueos de publicación registrados.
    notes = insufficient.get("scenario_notes") or {}
    detail = notes.get("expected") if isinstance(notes, dict) else None
    blockers = [str(item) for item in insufficient.get("publication_blockers") or [] if item]
    reason_parts = [f"el motor {engine} no dio cifra publicable"]
    if detail:
        reason_parts.append(str(detail).rstrip("."))
    if missing:
        reason_parts.append(f"faltan: {', '.join(missing)}")
    if blockers:
        reason_parts.append(f"bloqueos: {', '.join(blockers)}")
    rescued = _inferred_screen_fallback(
        cross,
        insufficient,
        sector_engine=engine,
        allowed=None,
        price=listing_price,
        withheld_reason="; ".join(reason_parts),
    )
    return rescued if rescued is not None else insufficient


def _relative_multiples_cross_check(
    db: Session,
    company: Company,
    context: ValuationContext,
    *,
    resolved_engine: str,
    to_listing: float | None,
    price_currency: str | None,
    reporting_currency: str | None,
) -> dict | None:
    """Contraste aditivo por multiplos de comparables junto al DCF estandar.

    Solo cuando el motor resuelto es ``standard_dcf``: en pre-revenue,
    holdings o ciclicas un multiplo relativo engana (lo demostro la evaluacion
    con datos reales: ASTS daba 3,05 frente a 40,97). El motor de multiplos se
    auto-rechaza con ADR sin ratio, sin acciones, sin precio o sin peers; en
    ese caso se adjunta solo el estado, nunca una cifra inventada. Nunca rompe
    la valoracion principal: cualquier error interno se registra y se omite.
    """
    if resolved_engine not in _RELATIVE_CROSS_CHECK_ENGINES:
        return None
    try:
        from app.valuation.engines.relative_multiples import RelativeMultiplesEngine

        relative_engine = RelativeMultiplesEngine()
        relative_context = relative_engine.build_context(
            db,
            company,
            context.current_price,
            context.as_of,
            price_as_of=context.price_as_of,
        )
        relative = apply_publication_blockers(relative_engine.value(relative_context))
    except Exception as exc:  # noqa: BLE001 - el contraste es opcional
        logger.warning(
            "Relative cross-check failed company_id=%s error=%s",
            getattr(company, "id", None),
            redact_secrets(type(exc).__name__),
        )
        return None

    # Una sola conversion: el motor relativo publica por accion ordinaria en
    # la divisa de las cuentas; aqui se escala UNA vez a la divisa del
    # listado (misma tasa que la valoracion principal, nunca dos veces).
    scale = to_listing if to_listing is not None else 1.0

    def _scaled(key: str) -> float | None:
        value = relative.get(key)
        return value * scale if isinstance(value, (int, float)) else None

    listed = relative.get("listed_share_values")
    listed_scaled = (
        {key: value * scale for key, value in listed.items() if isinstance(value, (int, float))}
        if isinstance(listed, dict)
        else None
    )
    trace = relative.get("trace") or {}
    rel = relative.get("relative") or {}
    cross = {
        "engine": "relative",
        "status": relative.get("status"),
        "headline_multiple": rel.get("headline_multiple"),
        "bear_value": _scaled("bear_value"),
        "base_value": _scaled("base_value"),
        "bull_value": _scaled("bull_value"),
        "expected_value": _scaled("expected_value"),
        "margin_of_safety": relative.get("margin_of_safety"),
        "peer_set_size": rel.get("peer_set_size"),
        "peer_median": rel.get("peer_median"),
        # Grupo de respaldo (sin PeerRelationship curadas): se etiqueta.
        "peer_set_fallback_only": (trace.get("peer_set") or {}).get("fallback_only"),
        # Moneda y base de cada cifra: los valores bear/base/bull/expected
        # van por accion ordinaria en la divisa del listado (tras UN unico
        # reescalado); listed_share_values van por ADR/unidad listada.
        "value_currency": price_currency,
        "engine_value_currency": reporting_currency,
        "scale_factor_to_listing": scale,
        "value_per_share_basis": relative.get("value_per_share_basis"),
        "adr_ratio": relative.get("adr_ratio"),
        "listed_share_values": listed_scaled,
        "publication_blockers": relative.get("publication_blockers") or [],
        "missing_inputs": relative.get("missing_inputs") or [],
        # Fuente y fecha por cifra: mismos ids/periodos de hechos SEC que
        # alimentan la cifra, mas la procedencia del peer set.
        "provenance": {
            "peer_set": trace.get("peer_set"),
            "fact_ids": trace.get("fact_ids"),
            "periods": trace.get("periods"),
            "snapshot": trace.get("snapshot"),
            "model_version": trace.get("model_version"),
        },
    }
    screens = _multiple_screens(trace.get("screens"), scale)
    if screens:
        # Valor implícito por múltiplo (p25/mediana/p75 de los peers), mismo
        # reescalado único: base del rango de valor razonable.
        cross["screens"] = screens
    return cross


#: Múltiplos que entran en el rango de contraste, en orden de lectura.
#: ``pb`` entra porque es, junto al PER, el único múltiplo sobre lo
#: atribuible que puede rescatar a un holding/banco/aseguradora cuando el
#: titular del contraste es un múltiplo consolidado (ver _sector_fallback).
RANGE_MULTIPLES = ("ev_to_ebitda", "p_to_fcf", "ev_to_sales", "pe", "pb")
RANGE_MULTIPLE_LABELS = {
    "ev_to_ebitda": "EV/EBITDA",
    "p_to_fcf": "P/FCF",
    "ev_to_sales": "EV/Ventas",
    "pe": "PER",
    "pb": "P/VC",
}


def _multiple_screens(screens: object, scale: float) -> dict:
    if not isinstance(screens, dict):
        return {}
    out: dict[str, dict] = {}
    for kind in RANGE_MULTIPLES:
        screen = screens.get(kind)
        if not isinstance(screen, dict) or screen.get("status") != "ok":
            continue
        implied = screen.get("implied_value_per_share")
        if not isinstance(implied, dict):
            continue
        values: dict[str, float] = {}
        for key in ("p25", "median", "p75"):
            raw = implied.get(key)
            if isinstance(raw, (int, float)) and raw > 0:
                values[key] = raw * scale
        if "median" not in values:
            continue
        stats = screen.get("peer_stats")
        if not isinstance(stats, dict):
            stats = {}
        out[kind] = {
            **values,
            "label": RANGE_MULTIPLE_LABELS[kind],
            "peer_median_multiple": stats.get("median"),
            "peer_set_size": stats.get("peer_set_size"),
        }
    return out


def _fmt_multiple_es(value: object) -> str:
    """Formatea un múltiplo de comparables en es-ES («23,9x»), nunca un float de 15 decimales."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "N/D"
    return f"{float(value):.1f}x".replace(".", ",")


def _fair_value_range(result: dict, cross: dict) -> dict | None:
    """Rango de valor: DCF + múltiplos de comparables (+ P/FCF con FCF normalizado).

    Solo cifras ya calculadas con fuente: el valor esperado del DCF, la
    mediana implícita de cada múltiplo con comparables válidos y, si el capex se
    normalizó, la mediana P/FCF de los comparables aplicada al FCF normalizado por
    acción. Sin al menos dos métodos no hay rango (uno solo no es contraste).
    """
    components: list[dict] = []
    dcf_value = result.get("expected_value")
    if isinstance(dcf_value, (int, float)) and dcf_value > 0:
        label = result.get("valuation_label")
        components.append(
            {"method": "dcf", "label": f"DCF ({label})" if label else "DCF", "value": dcf_value}
        )
    screens = cross.get("screens") or {}
    for kind, screen in screens.items():
        med_str = _fmt_multiple_es(screen.get("peer_median_multiple"))
        components.append(
            {
                "method": kind,
                "label": f"{screen['label']} de comparables (mediana {med_str})",
                "value": screen["median"],
                "low": screen.get("p25"),
                "high": screen.get("p75"),
            }
        )
    projection = (result.get("trace") or {}).get("projection") or {}
    per_share = projection.get("normalized_fcf_per_share")
    p_fcf = (screens.get("p_to_fcf") or {}).get("peer_median_multiple")
    scale = cross.get("scale_factor_to_listing") or 1.0
    if isinstance(per_share, (int, float)) and per_share > 0 and isinstance(p_fcf, (int, float)) and p_fcf > 0:
        components.append(
            {
                "method": "p_to_fcf_normalized",
                "label": f"P/FCF normalizado (capex de mantenimiento, mediana comparables {_fmt_multiple_es(p_fcf)})",
                "value": per_share * scale * p_fcf,
            }
        )
    if len(components) < 2:
        return None
    # Escala: un componente fuera de la banda 0,2x-5x del ancla (DCF si
    # existe; si no, la mediana de componentes) es un error de escala/base
    # de acciones, no un contraste: una pantalla P/FCF con denominador de
    # otra clase daba un extremo 30x el resto y el rango lo publicaba como
    # si fuera un metodo mas. Se excluye y queda declarado.
    anchor = dcf_value if isinstance(dcf_value, (int, float)) and dcf_value > 0 else None
    if anchor is None:
        ordered = sorted(item["value"] for item in components)
        anchor = ordered[len(ordered) // 2]
    kept = [item for item in components if 0.2 * anchor <= item["value"] <= 5.0 * anchor]
    excluded = [item for item in components if item not in kept]
    if len(kept) < 2:
        return None
    components = kept
    # Coherencia de cifra: sin divisa verificada no hay rango publicable.
    # Con la puerta de divisa bloqueada, cross.value_currency es None y los
    # componentes quedan en la divisa de las cuentas sin escalar: pintar
    # ese rango sin divisa lo hace leer en la divisa del listado.
    if not cross.get("value_currency"):
        return None
    values = [item["value"] for item in components]
    low_item = min(components, key=lambda item: item["value"])
    high_item = max(components, key=lambda item: item["value"])
    # H5 (auditorías 9/10/11): el rango 101,95–366,88 no casaba con el
    # escenario bajista (165,44) porque este rango NO es de escenarios:
    # es el contraste entre el DCF y las medianas de múltiplos de
    # comparables. Ahora cada extremo dice de qué método sale, y el rango
    # de escenarios viaja al lado para que la UI no los mezcle.
    scenarios = [positive_value(result.get(f"{name}_value")) for name in ("bear", "base", "bull")]
    complete = [value for value in scenarios if value is not None]
    scenario_range = {"low": min(complete), "high": max(complete)} if len(complete) == 3 else None
    return {
        "low": min(values),
        "high": max(values),
        "kind": "cross_method_contrast",
        "low_method": low_item["label"],
        "high_method": high_item["label"],
        "scenario_range": scenario_range,
        "components": components,
        **({"excluded_components": excluded} if excluded else {}),
        "currency": cross.get("value_currency"),
        "method": "dcf_plus_peer_multiples",
        "note_es": (
            "Rango entre el valor del DCF y el valor implícito por múltiplos de comparables "
            "(mediana de los peers aplicada a la cifra propia). Contraste, no valor publicado."
        ),
    }


def _scenario_probabilities(trace: dict) -> dict:
    """Probabilidades bear/base/bull de la corrida, venga del motor que venga.

    Cada familia las deja en un sitio: sectorial/múltiplos/DDM en
    ``trace.probabilities``, DCF/SOTP/escenarios declarados en
    ``trace.scenarios.<nombre>.definition.probability`` y el motor de
    escenarios además en ``trace.scenario_set.scenarios[]``. Sin esto la
    reconciliación oficial solo existía para standard_dcf y una
    aseguradora (BRK.B: base 268 frente a esperado 238) enseñaba el
    escenario base en Valoración sin la cifra oficial que Inicio y la
    ficha ya publicaban como valor justo.
    """
    for key in ("probabilities", "scenario_probabilities"):
        raw = trace.get(key)
        if isinstance(raw, dict) and any(raw.get(name) is not None for name in ("bear", "base", "bull")):
            return {name: raw.get(name) for name in ("bear", "base", "bull")}
    definitions = trace.get("scenarios")
    if isinstance(definitions, dict):
        probabilities = {
            name: ((definitions.get(name) or {}).get("definition") or {}).get("probability")
            if isinstance(definitions.get(name), dict) else None
            for name in ("bear", "base", "bull")
        }
        if any(value is not None for value in probabilities.values()):
            return probabilities
    scenario_set = trace.get("scenario_set")
    declared = scenario_set.get("scenarios") if isinstance(scenario_set, dict) else None
    if isinstance(declared, list):
        probabilities = {
            str(item.get("name")): item.get("probability")
            for item in declared if isinstance(item, dict)
        }
        return {name: probabilities.get(name) for name in ("bear", "base", "bull")}
    return {name: None for name in ("bear", "base", "bull")}


def _attach_engine_reconciliation(result: dict) -> None:
    """Attach the raw model audit before FX without changing the engine result contract.

    General para todo motor con escenarios (no solo standard_dcf): la
    cifra oficial es el esperado ponderado, la misma que la lectura
    canónica sirve en Inicio/ficha; el base es un escenario, no un
    segundo valor justo rival.
    """
    trace = result.get("trace")
    if not isinstance(trace, dict) or "expected_value" not in result:
        return
    if isinstance(trace.get("reconciliation"), dict):
        return
    engine = trace.get("engine") or trace.get("resolved_engine")
    if not isinstance(engine, str) or not engine:
        return
    reverse = result.get("reverse_dcf") or {}
    trace["reconciliation"] = build_reconciliation(
        engine=engine, official_key="expected_value",
        values={key: result.get(f"{key}_value") for key in ("bear", "base", "bull")},
        probabilities=_scenario_probabilities(trace), expected=result.get("expected_value"),
        reverse={**reverse, "method": (reverse.get("trace") or {}).get("method")} if reverse else None,
        expected_note=(result.get("scenario_notes") or {}).get("expected"),
    )


# Nombre histórico (tests y lectores de la auditoría DCF).
_attach_dcf_engine_reconciliation = _attach_engine_reconciliation


def _reconcile_margin_of_safety(result: dict) -> None:
    """Margen contra la MISMA cifra oficial que se publica, sin truncar.

    El margen persistido/servido debe salir del esperado por acción
    cotizada y del precio comparable finales (tras FX y respaldo
    sectorial), no del base ni de una corrida anterior: con base 268 y
    esperado 238 el margen del base y el del oficial son dos señales
    distintas con el mismo nombre. Un margen pequeño pero no nulo se
    conserva entero (float), nunca redondeado/truncado a 0.
    """
    listed = result.get("listed_share_values")
    if isinstance(listed, dict):
        official = positive_value(listed.get("expected"))
    elif result.get("adr_ratio"):
        official = None
    else:
        official = positive_value(result.get("expected_value"))
    price = positive_value(result.get("current_price"))
    if official is None or price is None:
        return
    margin, reason = guarded_margin_of_safety(official, price)
    result["margin_of_safety"] = margin
    trace = result.get("trace")
    if isinstance(trace, dict):
        if reason is not None:
            trace["margin_of_safety_unavailable_reason"] = reason
        else:
            trace.pop("margin_of_safety_unavailable_reason", None)


def _attach_reconciliation_display(result: dict, company: Company) -> None:
    """Expose the final units after FX, ADR selection and publication checks."""
    trace = result["trace"]
    reconciliation = trace.get("reconciliation")
    # Todo motor con escenarios, no solo standard_dcf: la proyección
    # oficial (esperado en base cotizada) es la cifra que Inicio/ficha
    # ya sirven; sin ella Valoración solo enseñaba el base (268) frente
    # al valor justo canónico (238) sin reconciliar.
    has_reconciliation = (
        isinstance(reconciliation, dict)
        and isinstance(reconciliation.get("engine"), str)
        and bool(reconciliation.get("engine"))
    )
    if has_reconciliation:
        reconciliation["display"] = None
    trace["valuation_units"] = None
    currency = verified_value_currency(result.get("value_currency"))
    listed = result.get("listed_share_values")
    listed_values = listed if isinstance(listed, dict) else None
    use_listed = listed_values is not None
    basis = listed_basis(company, result.get("value_per_share_basis"), result.get("adr_ratio"), used_listed_value=use_listed)
    if not currency or not basis:
        return
    values = {key: positive_value(listed_values.get(key) if listed_values is not None else result.get(f"{key}_value"))
              for key in ("bear", "base", "bull", "expected")}
    trace["valuation_units"] = {
        "currency": currency, "share_basis": basis,
        "scenarios": {key: values[key] for key in ("bear", "base", "bull")},
    }
    if not has_reconciliation or result.get("status") != "ok" or result.get("publishable") is not True or result.get("publication_blockers") or values["expected"] is None:
        return
    scenario_values = {key: value for key in ("bear", "base", "bull") if (value := values[key]) is not None}
    scenarios = list(scenario_values.values())
    base, expected = values["base"], values["expected"]
    if expected is None:  # ya garantizado por la guarda anterior; estrecha el tipo
        return
    probabilities = reconciliation.get("scenario_probabilities")
    keys = ("bear", "base", "bull")
    raw_weights = {key: probabilities.get(key) for key in keys} if isinstance(probabilities, dict) else {}
    weights: dict[str, float] = {}
    if len(raw_weights) == 3 and all(
        type(value) in (int, float) and isinstance(value, (int, float))
        and math.isfinite(value) and 0 <= value <= 1
        for value in raw_weights.values()
    ):
        weights = {
            key: float(value)
            for key, value in raw_weights.items()
            if isinstance(value, (int, float))
        }
    weighted_scenarios = None
    if len(scenarios) == 3 and len(weights) == 3 and math.isclose(
        sum(weights.values()), 1.0, rel_tol=0, abs_tol=1e-9
    ):
        reconstructed = sum(weights[key] * scenario_values[key] for key in keys)
        if math.isclose(reconstructed, expected, rel_tol=1e-9, abs_tol=1e-9):
            weighted_scenarios = {key: {"value": values[key], "weight": raw_weights[key]} for key in keys}
    reconciliation["display"] = {
        **trace["valuation_units"],
        "official_fair_value": values["expected"],
        "base_value": base,
        "difference_from_base": expected - base if base is not None else None,
        "weighted_scenarios": weighted_scenarios,
        "scenario_range": [min(scenarios), max(scenarios)] if len(scenarios) == 3 else None,
    }


class ValuationService:
    def value_company(self, db: Session, company: Company, *, as_of: date | None = None) -> dict:
        # Cache de lecturas acotada a esta llamada (app/valuation/call_cache.py):
        # los puentes, cross-checks y motores repiten las mismas consultas de
        # hechos y FX; la cache se borra SIEMPRE al salir, exito o error.
        with valuation_call_cache(db):
            return self._value_company(db, company, as_of=as_of)

    def _value_company(self, db: Session, company: Company, *, as_of: date | None = None) -> dict:
        today = local_today()
        price_cutoff = min(as_of, today) if as_of is not None else today
        price_error = None
        try:
            resolved_price = resolve_model_price(db, company.id, as_of, today)
        except Exception as exc:  # noqa: BLE001 - sin precio, la valoracion sigue sin MOS
            price_error = type(exc).__name__
            logger.warning("Model price lookup failed company_id=%s error=%s", company.id, price_error)
            resolved_price = None
        price_origin = resolved_price.currency_origin if resolved_price is not None else None
        price_currency_unproven = resolved_price is not None and price_origin != "declared"
        current_price = resolved_price.value if resolved_price is not None and not price_currency_unproven else None
        # Ultimo cierre anterior a un split ya efectivo: su base de acciones es
        # desconocida (vieja o ya ajustada por el proveedor). El valor por
        # accion va en la base actual y el precio no se compara: MOS y DCF
        # inverso N/D hasta que se guarde un cierre posterior al split.
        price_basis_unknown = resolved_price is not None and split_after_price(
            split_events_by_company(db, [company.id]).get(company.id, []),
            resolved_price.as_of,
            price_cutoff,
        )
        if price_basis_unknown:
            current_price = None
        price_currency = (
            resolved_price.currency
            if resolved_price is not None and current_price is not None
            else None
        )
        engine = resolve(company)
        # Acciones en la base del PRECIO: un cierre guardado antes de un split
        # (el refresco aun no ha pasado) sigue en la base vieja; ajustar las
        # acciones por ese split dividia el valor por accion entre el ratio.
        context = engine.build_context(
            db,
            company,
            current_price,
            as_of,
            price_as_of=(
                resolved_price.as_of
                if resolved_price is not None and current_price is not None
                else None
            ),
        )

        # Divisas: el motor trabaja en la divisa de REPORTE de los hechos (BABA:
        # CNY) y el precio esta en la del LISTADO (ADR en USD). Comparar ambos
        # sin convertir era el error ~7x. Se convierte con el tipo de cambio de
        # la fecha del precio (point-in-time) y, si no se puede reconciliar, se
        # bloquea la valoracion en vez de publicar un margen de seguridad falso.
        fx_date = (
            resolved_price.as_of
            if resolved_price is not None and resolved_price.as_of is not None
            else price_cutoff
        )
        currency_gate = _reconcile_currency(
            db,
            context,
            price_currency=price_currency,
            on=fx_date,
            extra_units=engine.currency_input_units(context),
        )
        gate_status = currency_gate["status"]
        price_comparable = current_price is not None and gate_status in {"same", "converted"}
        value_currency = None
        if gate_status != "blocked":
            value_currency = price_currency if price_comparable else currency_gate.get("reporting_currency")
        if current_price is not None and not price_comparable:
            context.current_price = None
        if gate_status == "blocked":
            result = _currency_blocked_result(engine, context, currency_gate)
        else:
            to_reporting = currency_gate.get("price_to_reporting")
            if to_reporting is not None and current_price is not None:
                # Precio traducido a la divisa de los hechos: el DCF, el margen
                # de seguridad y el DCF inverso se calculan en UNA sola divisa.
                context.current_price = current_price * to_reporting
            # Blocker enforcement lives here as well as in the engines: this is the
            # function every consumer goes through (thesis, red team, snapshot,
            # persistence), and a result that carries publication blockers must
            # never reach them labelled as a final valuation.
            try:
                result = apply_publication_blockers(engine.value(context))
            except TerminalFCFNotPositiveError:
                logger.warning(
                    "DCF no valido (FCF terminal <= 0) company_id=%s engine=%s",
                    getattr(company, "id", None),
                    context.engine_key,
                )
                result = insufficient_from_context(
                    context,
                    missing=["positive_terminal_fcf"],
                    reason=(
                        "El FCF terminal debe ser positivo para sostener una perpetuidad "
                        "de Gordon; este camino DCF no es valido."
                    ),
                )
            except WaccNotAboveTerminalGrowthError:
                # Red de seguridad para CUALQUIER motor: WACC <= g es una
                # condición de los datos, no un fallo. El camino DCF queda
                # «no válido» con su motivo y la valoración sigue (respaldo
                # sectorial / múltiplos) en vez de tumbar la tesis entera.
                logger.warning(
                    "DCF no valido (wacc <= g) company_id=%s engine=%s",
                    getattr(company, "id", None),
                    context.engine_key,
                )
                result = insufficient_from_context(
                    context,
                    missing=[WACC_ABOVE_TERMINAL_GROWTH],
                    reason=wacc_terminal_growth_reason(None, None),
                )
            invalid_dcf_inputs = (result.get("trace") or {}).get("unverified_dcf_monetary_inputs")
            if invalid_dcf_inputs:
                currency_gate.update(status="blocked", reason="unverified_dcf_monetary_inputs")
                price_comparable = False
                value_currency = None
            _attach_engine_reconciliation(result)
            to_listing = currency_gate.get("reporting_to_listing") if price_comparable else None
            if to_listing is not None:
                # Valores por accion de vuelta a la divisa del listado (misma
                # tasa, invertida): MOS y crecimientos son invariantes.
                scale_per_share_outputs(result, to_listing)
                result["current_price"] = current_price
            cross = _relative_multiples_cross_check(
                db,
                company,
                context,
                resolved_engine=_engine_that_ran(result, company),
                to_listing=to_listing if currency_gate["status"] != "blocked" else None,
                price_currency=value_currency,
                reporting_currency=currency_gate.get("reporting_currency"),
            )
            if cross is not None:
                result.setdefault("cross_checks", {})["relative_multiples"] = cross
                fair_range = _fair_value_range(result, cross)
                if fair_range is not None:
                    result["fair_value_range"] = fair_range
                    warning = result.get("plausibility_warning")
                    if isinstance(warning, dict):
                        # La guarda 0,2x–5x avisa y dispara el contraste: el
                        # rango viaja con el aviso, el valor no se borra.
                        warning["range"] = {
                            "low": fair_range["low"],
                            "high": fair_range["high"],
                            "currency": fair_range["currency"],
                        }
        if (
            currency_gate["status"] != "blocked"
            and result.get("status") in ("insufficient_data", "quema_de_caja")
            and _engine_that_ran(result, company) not in _NO_SECTOR_FALLBACK
        ):
            result = _sector_fallback(
                db,
                company,
                context,
                result,
                to_listing=currency_gate.get("reporting_to_listing"),
                price_currency=value_currency,
                reporting_currency=currency_gate.get("reporting_currency"),
                listing_price=current_price if price_comparable else None,
            )
        elif (
            currency_gate["status"] != "blocked"
            and _needs_inferred_fallback(result, _engine_that_ran(result, company))
            and price_comparable
        ):
            # Sin cifra del DCF/pre-ingresos (insufficient, quema o partial
            # con esperado N/D, caso NVDA): pantalla saneada INFERIDA
            # etiquetada antes que un «No evaluable» mudo; sin pantalla en
            # banda, el N/D original con su motivo (nada inventado).
            result = _inferred_only_fallback(
                db,
                company,
                context,
                result,
                engine=_engine_that_ran(result, company),
                to_listing=currency_gate.get("reporting_to_listing"),
                price_currency=value_currency,
                reporting_currency=currency_gate.get("reporting_currency"),
                listing_price=current_price,
            )
        if not price_comparable:
            result["current_price"] = None
            result["margin_of_safety"] = None
            result.pop("reverse_dcf", None)
        result["value_currency"] = value_currency
        result["currency"] = {
            key: value
            for key, value in currency_gate.items()
            if key not in {"price_to_reporting", "reporting_to_listing"}
        }

        result["currency"]["price_origin"] = price_origin
        result["currency"]["price_comparable"] = price_comparable

        # Cuánto pesar el número: historial medido del DCF estándar o, en una
        # empresa que quema caja (motor pre_revenue), por qué no hay valor fiable.
        track_record = dcf_track_record(result) or pre_revenue_track_record(result)
        if track_record is not None:
            result["track_record"] = track_record
            # Línea informativa: valor si se restaran los pagos en acciones (SBC).
            # Nunca cambia el valor publicado ni tumba la valoración.
            try:
                sbc = sbc_adjustment(
                    result, fy_history(db, company.id, as_of, metrics=SBC_HISTORY_METRICS)
                )
            except Exception:  # noqa: BLE001 - informativo, no puede romper la valoración
                logger.warning("sbc_adjustment failed company_id=%s", getattr(company, "id", None), exc_info=True)
                sbc = None
            if sbc is not None:
                result["sbc_adjustment"] = sbc
        # Línea informativa: crecimiento que descuenta el precio frente al histórico.
        implied = implied_growth_vs_history(result)
        if implied is not None:
            result["implied_growth"] = implied

        # Ensure contract fields always present for API / thesis consumers.
        result.setdefault("status", "ok")
        result.setdefault("publishable", result.get("status") == "ok")
        result.setdefault("missing_inputs", [])
        # Piezas del puente resueltas cruzando fuentes / cierres cercanos: la
        # tesis, la API y la UI las muestran etiquetadas, nunca como oficiales.
        provenance = getattr(getattr(context, "snapshot", None), "bridge_provenance", None) or {}
        if provenance:
            # Fusionar, no sustituir: la etiqueta de un valor inferido
            # (valor_justo_inferido) no puede desaparecer por el puente.
            existing = [dict(item) for item in result.get("estimated_inputs") or [] if isinstance(item, dict)]
            seen = {str(item.get("metric")) for item in existing}
            result["estimated_inputs"] = existing + [
                dict(item) for item in provenance.values() if str(item.get("metric")) not in seen
            ]
        result.setdefault("reverse_dcf", {})
        result.setdefault("sensitivity", {"rows": []})
        result.setdefault("moat", {})
        try:
            from app.services.moat_service import MoatService

            result["moat"] = MoatService().assess(db, company, persist=False)
        except Exception as exc:
            # Detalle completo al log (redactado); al cliente solo un codigo
            # estable (py/stack-trace-exposure).
            logger.warning(
                "moat assess %s fallo: %s: %s",
                company.ticker, type(exc).__name__, redact_secrets(str(exc))[:300],
            )
            result["moat"] = {
                "status": "unavailable",
                "moats": [],
                "error": "moat_no_disponible",
            }
        # Noticias como evidencia (W-G2, app/services/news_valuation.py):
        # pack con las ultimas noticias (RAG si esta disponible, si no BD),
        # sin tocar ningun numero. Sin noticias o con el RAG/DB caido, el
        # pack lo dice (no_news/unavailable) y la valoracion sigue intacta.
        try:
            from app.services.news_valuation import build_and_attach_news_evidence

            build_and_attach_news_evidence(db, company, result, as_of=as_of)
        except Exception:  # noqa: BLE001 - la evidencia nunca rompe la valoracion
            logger.warning(
                "news evidence attach failed company_id=%s",
                getattr(company, "id", None),
                exc_info=True,
            )
        result["trace"] = result.get("trace") or {}
        result["trace"].setdefault("engine", resolve_engine_key(company))
        result["trace"].setdefault("model_version", MODEL_VERSION)
        # Written only by a fresh computation, never added when reading history.
        result["trace"]["margin_of_safety_convention"] = MARGIN_OF_SAFETY_CONVENTION
        # Document the withheld percentage on the same listing basis and
        # in the same currency as the price; a missing ADR conversion is N/D.
        listed_values = result.get("listed_share_values")
        if isinstance(listed_values, dict):
            listed_expected = listed_values.get("expected")
        elif result.get("adr_ratio"):
            listed_expected = None
        else:
            listed_expected = result.get("expected_value")
        _, margin_reason = guarded_margin_of_safety(listed_expected, result.get("current_price"))
        if margin_reason == REASON_RATIO_OUT_OF_BAND:
            result["margin_of_safety"] = None
            result["trace"]["margin_of_safety_unavailable_reason"] = margin_reason
        scenario_fallback = _scenario_engine_fallback(result)
        result["trace"]["resolved_engine"] = _engine_that_ran(result, company)
        result["model_type"] = _resolved_model_type(result, company)
        # El método declarado viaja con el motor que corrió: si no coinciden,
        # el motivo queda en la traza (y en el modelo guardado) en vez de
        # presentar el declarado como si hubiera corrido (TSLA, KRKNF). Si el
        # motor de escenarios volvió a otro, su motivo es el que vale.
        result["trace"]["declared_model"] = getattr(company, "valuation_model", None)
        fallback = scenario_fallback or declared_engine_fallback(
            company, result["trace"]["resolved_engine"]
        )
        if fallback is not None:
            result["trace"]["engine_fallback"] = fallback
        else:
            result["trace"].pop("engine_fallback", None)
        free_data = _free_data_trace(db, company)
        if free_data is not None:
            result["trace"]["free_data"] = free_data
        # El guard se ejecuta aqui, antes de que el resultado llegue a thesis,
        # red team, snapshot o persistencia, y graba en el trace con que cutoff
        # se evaluo y con que precision se comprobo cada periodo.
        _assert_no_lookahead_guard(result, as_of=as_of)
        # Cobertura del corte por fecha de publicacion (V1): cuantos hechos
        # quedaron fuera por ser posteriores al corte o indemostrables. Sin
        # corte (filed_cutoff None) no se escribe nada.
        _snapshot = getattr(context, "snapshot", None)
        if _snapshot is not None and getattr(_snapshot, "filed_cutoff", None):
            _pit = result["trace"].get("point_in_time")
            if isinstance(_pit, MutableMapping):
                _pit["filed_cutoff"] = _snapshot.filed_cutoff
                _pit["filed_excluded_future"] = _snapshot.filed_excluded_future
                _pit["filed_excluded_unknown"] = _snapshot.filed_excluded_unknown

        if price_error is not None:
            result["trace"]["price_error"] = price_error

        if price_basis_unknown:
            result["trace"]["price_status"] = "price_basis_unknown_after_split"
            result["trace"]["price_basis_note"] = (
                "El ultimo cierre guardado es anterior a un split ya efectivo: "
                "no se sabe si esta en la base vieja o ya ajustada, asi que no "
                "se compara con el valor por accion (N/D hasta el primer cierre "
                "posterior al split)."
            )
        elif price_currency_unproven:
            result["trace"]["price_status"] = "market_price_currency_unverified"
        elif current_price is None:
            result["trace"]["price_status"] = "missing_market_price"
        elif not price_comparable:
            result["trace"]["price_status"] = "market_price_currency_not_comparable"
        else:
            result["trace"]["price_status"] = "ok"
        if not price_comparable and result.get("status") == "ok" and result.get("publishable"):
            result["trace"]["incomplete_without_price"] = True

        # El precio del modelo es un snapshot (posicion o ultimo cierre en
        # DB), no la cotizacion en vivo: la ficha lo rotula con esta fecha.
        # La fecha es best-effort: sin ella, None honesto (el precio ya esta).
        result["trace"]["currency"] = result["currency"]
        result["trace"]["price_as_of"] = (
            resolved_price.as_of.isoformat()
            if resolved_price is not None and resolved_price.as_of is not None
            else None
        )
        # Divisa PRINCIPAL del precio (CGEO.L: GBP, ya dividido entre 100) y
        # de donde sale: el cierre o el mark de la posicion, el mas fresco.
        result["trace"]["price_currency"] = price_currency
        result["trace"]["price_source"] = resolved_price.source if resolved_price is not None else None
        # Respaldo sectorial/inferido: su resultado sustituye al del motor
        # inicial y llegaba sin reconciliación; se adjunta sobre el
        # resultado final y el margen se recalcula contra esa misma
        # cifra oficial antes de proyectar unidades.
        _attach_engine_reconciliation(result)
        _reconcile_margin_of_safety(result)
        _attach_reconciliation_display(result, company)

        return result

    def persist_output(
        self,
        db: Session,
        company: Company,
        valuation: dict,
        *,
        commit: bool = True,
    ) -> ValuationModel | None:
        if not valuation.get("publishable") and valuation.get("status") in (
            "insufficient_data",
            "quema_de_caja",
        ):
            # Persist a draft trace so audits can show why valuation was blocked.
            status = valuation.get("status")
        else:
            status = "final" if valuation.get("publishable") else "draft"

        latest = db.scalar(
            select(ValuationModel)
            .where(ValuationModel.company_id == company.id)
            .order_by(desc(ValuationModel.version))
            .limit(1)
        )
        version = (latest.version + 1) if latest else 1
        model = ValuationModel(
            company_id=company.id,
            model_type=_resolved_model_type(valuation, company),
            version=version,
            status=status,
            calculation_trace=valuation.get("trace") or {},
        )
        db.add(model)
        db.flush()

        for scenario, key in [("bear", "bear_value"), ("base", "base_value"), ("bull", "bull_value")]:
            raw = valuation.get(key)
            if raw is None:
                continue
            db.add(
                ValuationOutput(
                    valuation_model_id=model.id,
                    scenario=scenario,
                    value_per_share=Decimal(str(raw)),
                    output_payload=valuation,
                )
            )
        if commit:
            db.commit()
            db.refresh(model)
        else:
            db.flush()
        return model
