"""Patrones de comportamiento observados en las operaciones reales del tenant.

Análisis determinista y al leer, sin persistencia ni LLM. Cada patrón se
publica con definición exacta, muestra y ventana. Nunca es un diagnóstico del
inversor: son recuentos y medias sobre sus propias operaciones, con
"sin_datos_suficientes" por debajo del umbral y "no_calculable" cuando falta
una entrada (p. ej. histórico de precios).

Aislamiento: las cargas ORM usan ``tenant_filters``; los cálculos son
funciones puras sobre eventos ya cargados del tenant activo.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import mean, median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import Company, DecisionJournalEntry
from app.services.sim_vs_real_service import (
    COHORT_REAL,
    TradeEvent,
    real_event_from_row,
)

#: Mínimo de operaciones por lado para publicar un patrón; por debajo se
#: etiqueta "sin_datos_suficientes" y no se fabrica muestra.
MIN_SAMPLES = 3

#: Ventana de recompra tras vender con pérdida: alineada con la regla
#: fiscal de los 2 meses ya modelada en impuestos (61 días + margen de
#: cómputo por ambos lados de la venta).
REPURCHASE_WINDOW_DAYS = 62

#: Umbrales del patrón de compra tras subida (persecución). Solo se calcula
#: con un lookup de variación previa aportado por el llamador.
CHASE_THRESHOLD_PCT = 10.0
CHASE_LOOKBACK_DAYS = 5

_PATTERN_DISPOSITION = "mantener_perdedoras_vs_ganadoras"
_PATTERN_REPURCHASE = "recompra_tras_perdida"
_PATTERN_FOLLOW_THROUGH = "seguimiento_de_decisiones"
_PATTERN_RHYTHM = "ritmo_de_operaciones"
_PATTERN_CHASE = "compra_tras_subida"


@dataclass(frozen=True)
class JournalDecision:
    """Decisión del diario normalizada (empresa, decisión, fecha)."""

    ticker: str
    decision: str
    day: date


# ---------------------------------------------------------------------------
# FIFO interno de solo lectura
# ---------------------------------------------------------------------------


def _realized_sales(events: list[TradeEvent]) -> list[dict]:
    """Ventas realizadas por FIFO interno sobre compraventas reales.

    Solo lectura: no toca posiciones ni el ledger. Cada venta aporta signo
    del resultado frente al coste FIFO y días de mantenimiento ponderados por
    cantidad. Las patas sin precio positivo se ignoran con recuento.
    """
    ordered = sorted(
        (e for e in events if e.cohort == COHORT_REAL and e.day is not None),
        key=lambda e: (e.day, e.stable_id or ""),
    )
    # Mismo día con compra y venta del mismo valor: el orden intradía es
    # desconocido (trade_date es solo fecha). No se fabrica un desenlace FIFO
    # a partir del orden léxico del identificador: esas ventas se etiquetan
    # ambiguas y se excluyen de los patrones.
    dias_mixtos: dict[str, set] = defaultdict(set)
    for e in ordered:
        dias_mixtos[e.ticker].add((e.day, e.direction))
    tickers_ambiguos = {
        t for t, pares in dias_mixtos.items() if len({d for d, _ in pares}) < len(pares)
        and {"buy", "sell"} <= {dir_ for _, dir_ in pares}
    }
    dias_ambiguos = {
        (t, d)
        for t, pares in dias_mixtos.items()
        for d, _ in pares
        if (t in tickers_ambiguos)
        and ("buy" in {dir_ for dd, dir_ in pares if dd == d})
        and ("sell" in {dir_ for dd, dir_ in pares if dd == d})
    }
    lots: dict[str, deque] = defaultdict(deque)
    sales: list[dict] = []
    for event in ordered:
        if event.price is None or event.quantity is None or event.quantity <= 0:
            continue
        if event.direction == "buy":
            lots[event.ticker].append([event.quantity, event.price, event.day, event.currency])
            continue
        if (event.ticker, event.day) in dias_ambiguos:
            sales.append(
                {
                    "ticker": event.ticker,
                    "day": event.day,
                    "status": "orden_mismo_dia_ambiguo",
                    "currency": event.currency,
                }
            )
            continue
        dias_ambiguos_ticker = {d for (t, d) in dias_ambiguos if t == event.ticker}
        if dias_ambiguos_ticker and any(
            lot_day in dias_ambiguos_ticker for _, _, lot_day, _ in lots[event.ticker]
        ):
            # La cola contiene un lote comprado un día de orden intradía
            # desconocido: no es base FIFO fiable para esta venta posterior.
            sales.append(
                {
                    "ticker": event.ticker,
                    "day": event.day,
                    "status": "base_fifo_ambigua",
                    "currency": event.currency,
                }
            )
            continue
        remaining = Decimal(event.quantity)
        cost = Decimal(0)
        held_numerator = Decimal(0)
        consumed = Decimal(0)
        divisa_mezclada = False
        queue = lots[event.ticker]
        while remaining > 0 and queue:
            lot_qty, lot_price, lot_day, lot_currency = queue[0]
            if lot_currency != event.currency:
                # Sin tipo de cambio fechado no hay signo comparable: se
                # etiqueta y se excluye, nunca se convierte.
                divisa_mezclada = True
                break
            take = min(remaining, lot_qty)
            cost += take * lot_price
            held_numerator += take * (event.day - lot_day).days
            consumed += take
            remaining -= take
            if take == lot_qty:
                queue.popleft()
            else:
                queue[0][0] = lot_qty - take
        if divisa_mezclada:
            sales.append(
                {
                    "ticker": event.ticker,
                    "day": event.day,
                    "status": "divisa_mezclada",
                    "currency": event.currency,
                }
            )
            continue
        if consumed <= 0:
            # Venta sin compras registradas: no hay coste FIFO comparable.
            sales.append(
                {
                    "ticker": event.ticker,
                    "day": event.day,
                    "status": "sin_coste_fifo",
                    "currency": event.currency,
                }
            )
            continue
        avg_cost = cost / consumed
        proceeds_unit = event.price
        holding_days = float(held_numerator / consumed)
        pnl_unit = proceeds_unit - avg_cost
        sales.append(
            {
                "ticker": event.ticker,
                "day": event.day,
                "status": "ok",
                "result": "ganadora" if pnl_unit > 0 else "perdedora" if pnl_unit < 0 else "plana",
                "holding_days": holding_days,
                "quantity": float(consumed),
                "currency": event.currency,
            }
        )
    return sales


# ---------------------------------------------------------------------------
# Patrones (funciones puras)
# ---------------------------------------------------------------------------


def disposition_pattern(events: list[TradeEvent]) -> dict:
    """Días medios de mantenimiento de ganadoras frente a perdedoras (FIFO)."""
    all_sales = _realized_sales(events)
    sales = [s for s in all_sales if s["status"] == "ok"]
    excluidas: dict[str, int] = defaultdict(int)
    for s in all_sales:
        if s["status"] != "ok":
            excluidas[s["status"]] += 1
    winners = [s["holding_days"] for s in sales if s["result"] == "ganadora"]
    losers = [s["holding_days"] for s in sales if s["result"] == "perdedora"]
    base = {
        "pattern": _PATTERN_DISPOSITION,
        "ventas_excluidas_por_motivo": dict(excluidas),
        "definicion": (
            "días medios de mantenimiento FIFO de ventas con ganancia frente a "
            "ventas con pérdida, por operación real"
        ),
        "ventana": "todo el historial importado",
    }
    if len(winners) < MIN_SAMPLES or len(losers) < MIN_SAMPLES:
        return {
            **base,
            "status": "sin_datos_suficientes",
            "muestra": {"ganadoras": len(winners), "perdedoras": len(losers)},
            "minimo_requerido_por_lado": MIN_SAMPLES,
        }
    return {
        **base,
        "status": "observado",
        "muestra": {"ganadoras": len(winners), "perdedoras": len(losers)},
        "metricas": {
            "dias_medios_ganadoras": mean(winners),
            "dias_medios_perdedoras": mean(losers),
            "dias_medianos_ganadoras": median(winners),
            "dias_medianos_perdedoras": median(losers),
            "ratio_medias_perdedoras_sobre_ganadoras": (mean(losers) / mean(winners))
            if mean(winners) > 0
            else None,
        },
    }


def repurchase_pattern(events: list[TradeEvent], window_days: int = REPURCHASE_WINDOW_DAYS) -> dict:
    """Ventas con pérdida FIFO seguidas de recompra del mismo valor en ventana."""
    sales = [
        s
        for s in _realized_sales(events)
        if s["status"] == "ok" and s["result"] == "perdedora"
    ]
    buys: dict[str, list[date]] = defaultdict(list)
    for e in events:
        if e.cohort == COHORT_REAL and e.direction == "buy" and e.day is not None:
            buys[e.ticker].append(e.day)
    casos = []
    for sale in sales:
        posteriores = sorted(
            d for d in buys.get(sale["ticker"], []) if 0 < (d - sale["day"]).days <= window_days
        )
        if posteriores:
            casos.append(
                {
                    "ticker": sale["ticker"],
                    "venta": sale["day"].isoformat(),
                    "primera_recompra": posteriores[0].isoformat(),
                    "dias_hasta_recompra": (posteriores[0] - sale["day"]).days,
                }
            )
    base = {
        "pattern": _PATTERN_REPURCHASE,
        "definicion": (
            f"ventas reales con pérdida FIFO y recompra del mismo valor en "
            f"{window_days} días naturales (ventana de la regla de 2 meses)"
        ),
        "ventana": f"{window_days} días tras cada venta con pérdida",
    }
    if len(sales) < MIN_SAMPLES:
        return {
            **base,
            "status": "sin_datos_suficientes",
            "muestra": {"ventas_con_perdida": len(sales)},
            "minimo_requerido": MIN_SAMPLES,
        }
    return {
        **base,
        "status": "observado",
        "muestra": {"ventas_con_perdida": len(sales), "con_recompra_en_ventana": len(casos)},
        "evidencia": casos[:20],
    }


_EXPECTED_DIRECTION = {
    "ampliar": {"buy"},
    "reducir": {"sell"},
    "salir": {"sell"},
    "mantener": set(),
    "vigilar": set(),
}


def follow_through_pattern(
    decisions: list[JournalDecision], events: list[TradeEvent]
) -> dict:
    """Coherencia observable entre decisión del diario y operación posterior.

    Clasifica cada decisión con la primera operación posterior del mismo
    valor: dirección esperada ("coherente"), dirección contraria ("contraria")
    o ausencia. Mantener/vigilar no esperan operación: una operación posterior
    se cuenta como "operacion_no_anunciada", sin juicio.
    """
    by_ticker: dict[str, list[TradeEvent]] = defaultdict(list)
    for e in events:
        if e.cohort == COHORT_REAL and e.day is not None:
            by_ticker[e.ticker].append(e)
    for rows in by_ticker.values():
        rows.sort(key=lambda e: e.day)

    counts: dict[str, int] = defaultdict(int)
    per_decision: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for entry in decisions:
        esperadas = _EXPECTED_DIRECTION.get(entry.decision)
        if esperadas is None:
            counts["decision_desconocida"] += 1
            continue
        posteriores = [e for e in by_ticker.get(entry.ticker, []) if e.day > entry.day]
        primera = posteriores[0] if posteriores else None
        if esperadas:
            if primera is None:
                clase = "sin_operacion_posterior"
            elif primera.direction in esperadas:
                clase = "coherente"
            else:
                clase = "contraria"
        else:
            clase = "coherente" if primera is None else "operacion_no_anunciada"
        counts[clase] += 1
        per_decision[entry.decision][clase] += 1

    base = {
        "pattern": _PATTERN_FOLLOW_THROUGH,
        "definicion": (
            "primera operación real posterior a cada decisión del diario, "
            "clasificada contra la dirección que la decisión implica"
        ),
        "ventana": "todo el historial posterior a cada decisión",
    }
    if not decisions:
        return {**base, "status": "sin_datos_suficientes", "muestra": {"decisiones": 0}}
    return {
        **base,
        "status": "observado",
        "muestra": {"decisiones": len(decisions)},
        "metricas": {
            "totales": dict(counts),
            "por_decision": {k: dict(v) for k, v in sorted(per_decision.items())},
        },
    }


def rhythm_pattern(events: list[TradeEvent]) -> dict:
    """Ritmo de compraventas reales por mes natural: mediana y máximo."""
    by_month: dict[str, int] = defaultdict(int)
    for e in events:
        if e.cohort == COHORT_REAL and e.day is not None:
            by_month[f"{e.day.year:04d}-{e.day.month:02d}"] += 1
    base = {
        "pattern": _PATTERN_RHYTHM,
        "definicion": "compraventas reales por mes natural; mediana y mes de máxima actividad",
        "ventana": "todo el historial importado",
    }
    if len(by_month) < MIN_SAMPLES:
        return {
            **base,
            "status": "sin_datos_suficientes",
            "muestra": {"meses_con_operaciones": len(by_month)},
            "minimo_requerido": MIN_SAMPLES,
        }
    counts = sorted(by_month.values())
    max_month = max(by_month.items(), key=lambda kv: kv[1])
    return {
        **base,
        "status": "observado",
        "muestra": {"meses_con_operaciones": len(by_month)},
        "metricas": {
            "mediana_ops_mes": median(counts),
            "max_ops_mes": max_month[1],
            "mes_max": max_month[0],
            "ratio_max_sobre_mediana": (max_month[1] / median(counts)) if median(counts) > 0 else None,
        },
    }


def chase_pattern(
    events: list[TradeEvent],
    prior_change_pct=None,
    *,
    threshold_pct: float = CHASE_THRESHOLD_PCT,
    lookback_days: int = CHASE_LOOKBACK_DAYS,
) -> dict:
    """Compras tras subida previa >= umbral. Requiere lookup de variación.

    ``prior_change_pct(ticker, day) -> float | None``: variación % del precio
    en los ``lookback_days`` naturales anteriores. Sin lookup o sin dato para
    una compra concreta, esa compra queda fuera del denominador y se cuenta
    aparte: nunca se supone 0 %.
    """
    base = {
        "pattern": _PATTERN_CHASE,
        "definicion": (
            f"compras reales precedidas de una subida >= {threshold_pct}% en los "
            f"{lookback_days} días naturales anteriores"
        ),
        "ventana": f"{lookback_days} días previos a cada compra",
    }
    if prior_change_pct is None:
        return {
            **base,
            "status": "no_calculable",
            "motivo": "sin histórico de precios aportado",
        }
    evaluadas = 0
    sin_dato = 0
    casos = []
    for e in events:
        if e.cohort != COHORT_REAL or e.direction != "buy" or e.day is None:
            continue
        cambio = prior_change_pct(e.ticker, e.day)
        if cambio is None:
            sin_dato += 1
            continue
        evaluadas += 1
        if cambio >= threshold_pct:
            casos.append(
                {"ticker": e.ticker, "dia": e.day.isoformat(), "subida_previa_pct": round(cambio, 2)}
            )
    if evaluadas < MIN_SAMPLES:
        return {
            **base,
            "status": "sin_datos_suficientes",
            "muestra": {"compras_evaluadas": evaluadas, "compras_sin_dato_previo": sin_dato},
            "minimo_requerido": MIN_SAMPLES,
        }
    return {
        **base,
        "status": "observado",
        "muestra": {
            "compras_evaluadas": evaluadas,
            "compras_sin_dato_previo": sin_dato,
            "tras_subida_umbral": len(casos),
        },
        "metricas": {
            "pct_compras_tras_subida": round(len(casos) / evaluadas * 100, 2),
        },
        "evidencia": casos[:20],
    }


def analyze(
    events: list[TradeEvent],
    decisions: list[JournalDecision] | None = None,
    prior_change_pct=None,
    journal_load_report: dict | None = None,
) -> dict:
    """Panel completo de patrones observados. Sin persistencia."""
    return {
        "mode": "patrones_comportamiento",
        "aviso": (
            "patrones observados sobre las propias operaciones del tenant con "
            "definición exacta y muestra; no son diagnóstico ni recomendación"
        ),
        "carga_diario": journal_load_report,
        "patterns": [
            disposition_pattern(events),
            repurchase_pattern(events),
            follow_through_pattern(decisions or [], events),
            rhythm_pattern(events),
            chase_pattern(events, prior_change_pct),
        ],
    }


# ---------------------------------------------------------------------------
# Cargas acotadas al tenant activo
# ---------------------------------------------------------------------------


#: Cota defensiva de decisiones del diario por carga (petición acotada).
MAX_JOURNAL_ROWS = 5000


def load_journal_decisions(
    db: Session, limit: int = MAX_JOURNAL_ROWS
) -> tuple[list[JournalDecision], dict[str, int | bool]]:
    """Decisiones del diario del tenant activo + informe de carga.

    Acotada con ``limit``; las filas sin empresa/ticker o sin fecha no
    desaparecen en silencio: se cuentan en el informe.
    """
    stmt = (
        select(DecisionJournalEntry, Company.ticker)
        .outerjoin(Company, DecisionJournalEntry.company_id == Company.id)
        .where(*tenant_filters(db, DecisionJournalEntry))
        .order_by(DecisionJournalEntry.decision_date, DecisionJournalEntry.id)
        .limit(limit)
    )
    decisions: list[JournalDecision] = []
    excluidas = 0
    total = 0
    for row, ticker in db.execute(stmt).all():
        total += 1
        if not ticker or row.decision_date is None:
            excluidas += 1
            continue
        decisions.append(
            JournalDecision(
                ticker=ticker.strip().upper(),
                decision=(row.decision or "").strip().lower(),
                day=row.decision_date,
            )
        )
    return decisions, {
        "cargadas": len(decisions),
        "excluidas_sin_ticker_o_fecha": excluidas,
        "limite": limit,
        "limite_alcanzado": total >= limit,
    }
