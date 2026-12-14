"""Seguimiento automatizado de operaciones simuladas frente a las reales.

Compara, dentro de UN tenant, dos cohortes simuladas (la cuenta demo manual
del usuario y las propuestas de paper trading del LLM) con sus operaciones
reales importadas de broker o introducidas a mano. Cómputo al leer: no
persiste nada.

Reglas duras del módulo:

- Aislamiento de tenant: toda carga ORM usa ``tenant_filters`` (segunda capa
  sobre el loader criteria) y límite de filas. Ninguna lectura cruza tenants.
- Sin deduplicación por semejanza: dos fills reales idénticos en importe y
  fecha son dos operaciones válidas. La deduplicación la hace el origen con
  identidad estable (``external_id`` único por tenant en ``transactions``,
  ``proposal_key`` en ``paper_trades``, ``clientOrderId`` en la demo manual);
  aquí jamás se descartan filas.
- Semántica de posición: no se equipara compra/venta con largo/corto sin
  efecto de posición. Las reales se tratan como cartera larga (compra =
  apertura/aumento, venta = cierre/reducción) y esa suposición se EXPONE en
  la salida; las aperturas de corto simuladas no tienen contraparte real y
  quedan sin emparejar con motivo.
- Divisa: el delta de precio de entrada solo se calcula cuando ambos lados
  del par declaran la MISMA divisa. Con divisas distintas o ausentes no hay
  ratio sin unidad que valide la comparación sin tipo de cambio fechado:
  se etiqueta "divisa_distinta"/"sin_dato", nunca se convierte.
- Ventana de emparejamiento acotada (``PAIRING_WINDOW_DAYS``): más allá no
  hay par; se cuenta "fuera_de_ventana". Los empates de cercanía se resuelven
  determinista (fecha, luego identidad estable) y se cuentan como ambiguos.
- Nada de P&L comparable inventado: no hay rentabilidad cruzada entre
  cohortes ni sumas de divisas. Cobertura incompleta explícita.
- La cohorte demo manual llega de la capa Next (dueña de Mongo) y se
  etiqueta como declarada por el cliente, no verificada por el servidor.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models.entities import Company, Transaction
from app.models.paper_trading import PaperTrade

COHORT_REAL = "real"
COHORT_SIM_DEMO = "sim_demo_manual"
COHORT_SIM_LLM = "sim_llm"

#: Ventana máxima de emparejamiento entre operación simulada y real.
PAIRING_WINDOW_DAYS = 30

#: Límite defensivo de filas por carga (petición y consulta acotadas).
MAX_ROWS_PER_LOAD = 5000

#: Cota de complejidad del emparejamiento: por encima, la cohorte no se
#: empareja y se expone como excedida (O(simuladas x reales) acotado).
MAX_OPS_PER_COHORT = 2000

#: Zona del día civil del tenant: los epoch ms de la demo se convierten al
#: día Europe/Madrid, el mismo marco que las fechas de las operaciones reales.
TENANT_TZ = ZoneInfo("Europe/Madrid")

#: Cotas defensivas del wire demo: nada anterior a 2020 ni futuro, y solo ms
#: (los segundos se rechazan como en los guards de Next).
_DEMO_MIN_MS = 1_577_836_800_000  # 2020-01-01T00:00:00Z
_MS_MAX_FUTURE_SLACK = 86_400_000  # 1 día de margen


def _finite_decimal(value: object) -> Decimal | None:
    """Decimal finito o None: sin NaN, inf ni entradas inválidas."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        candidate = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return candidate if candidate.is_finite() else None


def _parse_demo_day(executed_at: object) -> date | None:
    """Día Europe/Madrid de un executedAt del wire: ms epoch, ISO o datetime.

    Segundos (magnitud < 1e12), valores anteriores a 2020, futuros más allá
    del margen y cualquier forma desconocida: None, nunca una fecha
    reinterpretada a otra escala.
    """
    moment: datetime | None = None
    if isinstance(executed_at, datetime):
        moment = executed_at
    elif isinstance(executed_at, bool):
        return None
    elif isinstance(executed_at, (int, float)):
        if isinstance(executed_at, float) and not math.isfinite(executed_at):
            return None
        ms = executed_at
        if ms < _DEMO_MIN_MS or ms >= 1e13:
            return None  # segundos u otra escala: fuera
        now_ms = datetime.now(UTC).timestamp() * 1000
        if ms > now_ms + _MS_MAX_FUTURE_SLACK:
            return None  # futuro: fuera
        moment = datetime.fromtimestamp(ms / 1000, UTC)
    elif isinstance(executed_at, str):
        try:
            moment = datetime.fromisoformat(executed_at.replace("Z", "+00:00"))
        except ValueError:
            return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    day = moment.astimezone(TENANT_TZ).date()
    return day if day >= date(2020, 1, 1) else None

#: Supuesto de cartera larga para las reales, expuesto en la salida.
_EFFECT_BY_REAL_DIRECTION = {"buy": "open", "sell": "close"}

_SOURCE_LABELS = {
    COHORT_REAL: "operación real",
    COHORT_SIM_DEMO: "cuenta demo manual (simulada, declarada por el cliente, no verificada por el servidor)",
    COHORT_SIM_LLM: "paper trading LLM (simulada)",
}


@dataclass(frozen=True)
class TradeEvent:
    """Operación normalizada de cualquier cohorte.

    ``position_effect``: 'open' | 'close' | 'open_short'. Las reales se
    mapean por la suposición de cartera larga expuesta en la salida.
    ``stable_id`` es la identidad estable del origen; ``None`` significa
    "sin referencia estable" y nunca se usa para descartar la fila.
    """

    cohort: str
    ticker: str
    direction: str  # normalizado: 'buy' | 'sell'
    position_effect: str  # 'open' | 'close' | 'open_short'
    day: date | None
    price: Decimal | None
    currency: str | None
    source: str
    stable_id: str | None
    quantity: Decimal | None = None

    def to_row(self) -> dict:
        return {
            "cohort": self.cohort,
            "cohort_label": _SOURCE_LABELS.get(self.cohort, self.cohort),
            "ticker": self.ticker,
            "direction": self.direction,
            "position_effect": self.position_effect,
            "date": self.day.isoformat() if self.day else None,
            "price": str(self.price) if self.price is not None else None,
            "quantity": str(self.quantity) if self.quantity is not None else None,
            "currency": self.currency,
            "source": self.source,
            "stable_id": self.stable_id,
        }


def _norm_ticker(ticker: str | None) -> str | None:
    """Clave de comparación: ticker canónico en mayúsculas recortado.

    Lo que no tiene ticker legible NO se empareja por semejanza: queda fuera
    con etiqueta explícita en la cobertura.
    """
    if not isinstance(ticker, str) or not ticker:
        return None
    cleaned = ticker.strip().upper()
    return cleaned or None


def real_source_label(external_id: str | None) -> str:
    """Origen de una operación real a partir de su referencia estable."""
    if not external_id:
        return "manual"
    prefix = external_id.split(":", 1)[0].strip().lower()
    return f"importada:{prefix}" if prefix else "manual"


def real_event_from_row(row: Transaction, ticker: str | None) -> TradeEvent | None:
    """Normaliza una compraventa real; las patas de caja quedan fuera.

    Efecto de posición por supuesto de cartera larga (expuesto): compra =
    apertura/aumento, venta = cierre/reducción.
    """
    action = (row.action or "").lower()
    effect = _EFFECT_BY_REAL_DIRECTION.get(action)
    canonical = _norm_ticker(ticker)
    if effect is None or canonical is None:
        return None
    return TradeEvent(
        cohort=COHORT_REAL,
        ticker=canonical,
        direction=action,
        position_effect=effect,
        day=row.trade_date,
        price=row.price if row.price and row.price > 0 else None,
        currency=row.currency,
        source=real_source_label(row.external_id),
        stable_id=row.external_id,
        quantity=row.quantity,
    )


def llm_event_from_row(row: PaperTrade) -> TradeEvent | None:
    """Normaliza una propuesta LLM ejecutada (con entrada observada).

    Largo = apertura larga (comparable con compras reales). Corto = apertura
    de corto: sin contraparte real en una cartera larga, queda sin emparejar.
    Las pendientes aún no son operaciones simuladas.
    """
    if row.entry_at is None:
        return None
    direction_raw = (row.direction or "").lower()
    canonical = _norm_ticker(row.ticker)
    if canonical is None:
        return None
    if direction_raw == "long":
        direction, effect = "buy", "open"
    elif direction_raw == "short":
        direction, effect = "sell", "open_short"
    else:
        return None
    return TradeEvent(
        cohort=COHORT_SIM_LLM,
        ticker=canonical,
        direction=direction,
        position_effect=effect,
        day=row.entry_at.date(),
        price=row.entry_price if row.entry_price and row.entry_price > 0 else None,
        currency=row.currency or row.proposal_currency,
        source=f"paper llm ({row.price_source or 'sin fuente de precio'})",
        stable_id=row.proposal_key,
        quantity=row.quantity,
    )


def demo_event_from_payload(payload: dict) -> TradeEvent | None:
    """Normaliza una fila del historial de la cuenta demo manual (Mongo).

    La capa Next posee Mongo y entrega filas ya leídas del usuario
    autenticado; el servidor no las verifica y la cohorte se etiqueta así.
    La demo SÍ registra efecto de posición (open/close) y tipo de fila
    (kind): solo entran acciones; opciones, FX y splits no son comparables
    con compraventas de acciones reales y quedan excluidos.

    Defensiva: cualquier valor inesperado (tipos, no finitos, decimales
    inválidos) descarta la fila entera; nunca lanza ni fabrica.
    """
    if not isinstance(payload, dict):
        return None
    if payload.get("status") != "filled":
        return None
    if payload.get("kind", "accion") != "accion":  # opcion/fx/split: fuera
        return None
    side = payload.get("side")
    open_close = payload.get("openClose")
    if not isinstance(side, str) or not isinstance(open_close, str):
        return None
    side = side.lower()
    open_close = open_close.lower()
    canonical = _norm_ticker(payload.get("symbol"))
    if side not in ("buy", "sell") or canonical is None:
        return None
    effect = "open" if open_close == "open" else "close" if open_close == "close" else None
    if effect is None:
        return None
    stable_id = payload.get("clientOrderId")
    if not isinstance(stable_id, str) or not stable_id:
        stable_id = None
    price = _finite_decimal(payload.get("fillPrice"))
    if price is not None and price <= 0:
        price = None
    currency = payload.get("currency")
    if not isinstance(currency, str) or not currency.strip():
        currency = None
    return TradeEvent(
        cohort=COHORT_SIM_DEMO,
        ticker=canonical,
        direction=side,
        position_effect=effect,
        day=_parse_demo_day(payload.get("executedAt")),
        price=price,
        currency=currency,
        source="demo manual (fill manual-simulado)",
        stable_id=stable_id,
        quantity=_finite_decimal(payload.get("quantity")),
    )


def load_real_events(db: Session, limit: int = MAX_ROWS_PER_LOAD) -> list[TradeEvent]:
    """Compraventas reales del tenant activo con su ticker canónico."""
    return load_real_events_counted(db, limit)[0]


def load_real_events_counted(
    db: Session, limit: int = MAX_ROWS_PER_LOAD
) -> tuple[list[TradeEvent], dict[str, int]]:
    """Compraventas reales + exclusiones contadas por motivo.

    Outerjoin: una compraventa sin empresa/ticker resoluble no desaparece en
    silencio: se cuenta como exclusion real_sin_empresa_o_ticker.
    """
    stmt = (
        select(Transaction, Company.ticker)
        .outerjoin(Company, Transaction.company_id == Company.id)
        .where(Transaction.action.in_(("buy", "sell")))
        .where(*tenant_filters(db, Transaction))
        .order_by(Transaction.trade_date, Transaction.id)
        .limit(limit)
    )
    events: list[TradeEvent] = []
    exclusions: dict[str, int] = defaultdict(int)
    for row, ticker in db.execute(stmt).all():
        event = real_event_from_row(row, ticker)
        if event is None:
            exclusions["real_sin_empresa_o_ticker"] += 1
            continue
        events.append(event)
    return events, dict(exclusions)


def demo_exclusion_reason(payload: dict) -> str | None:
    """Motivo de exclusión de una fila demo, o None si es comparable."""
    if not isinstance(payload, dict):
        return "demo_malformada"
    if payload.get("status") != "filled":
        return "demo_estado_no_filled"
    if payload.get("kind", "accion") != "accion":
        return "demo_no_accion"
    side = payload.get("side")
    open_close = payload.get("openClose")
    if not isinstance(side, str) or not isinstance(open_close, str):
        return "demo_malformada"
    if side.lower() not in ("buy", "sell"):
        return "demo_malformada"
    if open_close.lower() not in ("open", "close"):
        return "demo_sin_efecto_posicion"
    if _norm_ticker(payload.get("symbol")) is None:
        return "demo_sin_ticker"
    return None


def load_llm_events(db: Session, limit: int = MAX_ROWS_PER_LOAD) -> list[TradeEvent]:
    """Propuestas LLM ya ejecutadas del tenant activo."""
    return load_llm_events_counted(db, limit)[0]


def load_llm_events_counted(
    db: Session, limit: int = MAX_ROWS_PER_LOAD
) -> tuple[list[TradeEvent], dict[str, int]]:
    """Propuestas ejecutadas + exclusiones contadas por motivo."""
    stmt = (
        select(PaperTrade)
        .where(PaperTrade.entry_at.is_not(None))
        .where(*tenant_filters(db, PaperTrade))
        .order_by(PaperTrade.entry_at, PaperTrade.id)
        .limit(limit)
    )
    events: list[TradeEvent] = []
    exclusions: dict[str, int] = defaultdict(int)
    for row in db.execute(stmt).scalars().all():
        if llm_event_from_row(row) is None:
            exclusions["llm_direccion_o_ticker_no_resoluble"] += 1
            continue
        events.append(llm_event_from_row(row))
    return events, dict(exclusions)


def _pair_cohort(
    simulated: list[TradeEvent],
    real: list[TradeEvent],
    window_days: int,
) -> tuple[list[tuple[TradeEvent, TradeEvent, list[str | None]]], list[dict], list[dict], int]:
    """Empareja 1:1 por (ticker, dirección, efecto) al día más cercano en ventana.

    Cada operación entra como mucho en un par. Empates de cercanía: se elige
    por (fecha, identidad estable) de forma determinista y se cuentan como
    ambiguos. Lo no emparejado vuelve con motivo: sin_candidato,
    fuera_de_ventana o sin_contraparte_semantica.
    """
    pairs: list[tuple[TradeEvent, TradeEvent]] = []
    ambiguous = 0
    used_real: set[int] = set()
    sim_sorted = sorted(simulated, key=lambda e: (e.day or date.min, e.stable_id or ""))
    real_sorted = sorted(real, key=lambda e: (e.day or date.min, e.stable_id or ""))
    unpaired: list[dict] = []
    unresolved: list[dict] = []

    for sim in sim_sorted:
        if sim.day is None:
            # Sin fecha no hay emparejamiento: va aparte como no resuelto.
            unresolved.append({"event": sim.to_row(), "motivo": "sin_cronologia"})
            continue
        if sim.position_effect == "open_short":
            unpaired.append({"event": sim.to_row(), "motivo": "sin_contraparte_semantica"})
            continue
        dated: list[tuple[int, int]] = []  # (idx, delta días) con fecha en ambos lados
        for idx, other in enumerate(real_sorted):
            if idx in used_real or other.day is None:
                continue  # las reales sin fecha tampoco emparejan
            if (
                sim.ticker != other.ticker
                or sim.direction != other.direction
                or sim.position_effect != other.position_effect
            ):
                continue
            delta = abs((other.day - sim.day).days)
            if delta <= window_days:
                dated.append((idx, delta))
        candidates = dated
        if not candidates:
            hubo_fuera = any(
                sim.ticker == o.ticker
                and sim.direction == o.direction
                and sim.position_effect == o.position_effect
                for o in real_sorted
            )
            unpaired.append(
                {
                    "event": sim.to_row(),
                    "motivo": "fuera_de_ventana" if (hubo_fuera and sim.day is not None) else "sin_candidato",
                }
            )
            continue
        best_delta = min(d for _, d in candidates)
        tied = [idx for idx, d in candidates if d == best_delta]
        tie_ids: list[str | None] = []
        if len(tied) > 1:
            # Empate de cercanía: elección determinista expuesta, jamás
            # presentada como orden real de ejecución.
            ambiguous += 1
            tie_ids = [real_sorted[i].stable_id for i in tied]
        chosen = min(
            tied,
            key=lambda i: (real_sorted[i].day or date.min, real_sorted[i].stable_id or ""),
        )
        used_real.add(chosen)
        pairs.append((sim, real_sorted[chosen], tie_ids))
    return pairs, unpaired, unresolved, ambiguous


def _pair_metrics(sim: TradeEvent, real: TradeEvent) -> dict:
    """Deltas comparables de un par; nunca P&L cruzado ni conversión FX."""
    if sim.price is None or real.price is None:
        price_delta_pct, price_status = None, "sin_dato"
    elif not sim.currency or not real.currency:
        price_delta_pct, price_status = None, "sin_divisa"
    elif sim.currency != real.currency:
        # Sin tipo de cambio fechado no hay comparación válida: no se convierte.
        price_delta_pct, price_status = None, "divisa_distinta"
    elif sim.price > 0:
        price_delta_pct = float((real.price - sim.price) / sim.price * 100)
        price_status = "ok"
    else:
        price_delta_pct, price_status = None, "sin_dato"
    days_delta = None
    if sim.day is not None and real.day is not None:
        days_delta = (real.day - sim.day).days
    return {
        "ticker": sim.ticker,
        "direction": sim.direction,
        "position_effect": sim.position_effect,
        "simulated": sim.to_row(),
        "real": real.to_row(),
        "entry_price_delta_pct": price_delta_pct,
        "days_delta": days_delta,
        "price_delta_status": price_status,
        "timing_status": "ok" if days_delta is not None else "sin_dato",
    }


def compare(
    events: list[TradeEvent],
    window_days: int = PAIRING_WINDOW_DAYS,
    max_ops_per_cohort: int = MAX_OPS_PER_COHORT,
    exclusions: dict[str, int] | None = None,
) -> dict:
    """Comparación completa por cohorte e instrumento.

    Entrada: eventos ya normalizados de las cohortes que existan (cualquiera
    puede faltar: la cobertura lo refleja). Salida JSON-serializable.
    """
    by_cohort: dict[str, list[TradeEvent]] = {c: [] for c in _SOURCE_LABELS}
    for event in events:
        if event.cohort in by_cohort:
            by_cohort[event.cohort].append(event)

    real = by_cohort[COHORT_REAL]
    tickers = sorted({e.ticker for e in events})

    cohorts_out = []
    paired_real_ids: dict[str, set[str | None]] = {COHORT_SIM_DEMO: set(), COHORT_SIM_LLM: set()}
    for cohort in (COHORT_SIM_DEMO, COHORT_SIM_LLM):
        simulated = by_cohort[cohort]
        if len(simulated) > max_ops_per_cohort or len(real) > max_ops_per_cohort:
            # Cota de complejidad: no se empareja; se expone excedida.
            cohorts_out.append(
                {
                    "cohort": cohort,
                    "cohort_label": _SOURCE_LABELS[cohort],
                    "status": "excede_cota_complejidad",
                    "simulated_ops": len(simulated),
                    "real_ops": len(real),
                    "cota": max_ops_per_cohort,
                    "paired_ops": 0,
                    "unpaired": [],
                    "sin_cronologia": [],
                    "ambiguous_pairings": 0,
                    "pairs": [],
                }
            )
            continue
        pairs, unpaired, unresolved, ambiguous = _pair_cohort(simulated, real, window_days)
        pair_rows = []
        for s, r, tie_ids in pairs:
            row = _pair_metrics(s, r)
            if tie_ids:
                row["empate_expuesto"] = tie_ids
            pair_rows.append(row)
            paired_real_ids[cohort].add(r.stable_id)
        price_deltas = [p["entry_price_delta_pct"] for p in pair_rows if p["entry_price_delta_pct"] is not None]
        day_deltas = [p["days_delta"] for p in pair_rows if p["days_delta"] is not None]
        cohorts_out.append(
            {
                "cohort": cohort,
                "cohort_label": _SOURCE_LABELS[cohort],
                "status": "ok",
                "simulated_ops": len(simulated),
                "paired_ops": len(pair_rows),
                "unpaired": unpaired,
                "sin_cronologia": unresolved,
                "ambiguous_pairings": ambiguous,
                "pairs": pair_rows,
                "median_entry_price_delta_pct": median(price_deltas) if price_deltas else None,
                "median_days_delta": median(day_deltas) if day_deltas else None,
                "basis": (
                    f"emparejamiento 1:1 por ticker, dirección y efecto de posición, "
                    f"a lo sumo {window_days} días naturales; delta de precio = "
                    f"(real - simulada) / simulada en % SOLO con la misma divisa "
                    f"declarada en ambos lados; no es P&L ni rentabilidad comparable"
                ),
            }
        )

    # Una misma operación real emparejada en AMBAS cohortes se expone aparte:
    # no son dos seguimientos independientes de dos reales distintas.
    compartidas = sorted(
        sid for sid in paired_real_ids[COHORT_SIM_DEMO] & paired_real_ids[COHORT_SIM_LLM] if sid
    )

    per_ticker = []
    for ticker in tickers:
        counts = {c: sum(1 for e in by_cohort[c] if e.ticker == ticker) for c in _SOURCE_LABELS}
        coverage = (
            "emparejado"
            if counts[COHORT_REAL] and (counts[COHORT_SIM_DEMO] or counts[COHORT_SIM_LLM])
            else "solo_real"
            if counts[COHORT_REAL]
            else "solo_simulado"
        )
        per_ticker.append({"ticker": ticker, "coverage": coverage, "ops": counts})

    return {
        "mode": "seguimiento_simulado_vs_real",
        "pairing_window_days": window_days,
        "exclusiones_por_motivo": exclusions or {},
        "assumptions": [
            "cartera larga: compra real = apertura/aumento, venta real = cierre/reducción",
            "largo simulado se compara con compra real; apertura de corto simulada no tiene contraparte real",
            "delta de precio solo con divisa idéntica declarada en ambos lados; sin conversión FX",
        ],
        "cohorts": cohorts_out,
        "real_ops": len(real),
        "real_unpaired_note": (
            "las operaciones reales sin par simulado se conservan todas; "
            "no se deduplican por importe ni fecha"
        ),
        "real_compartida_entre_cohortes": {
            "conteo": len(compartidas),
            "stable_ids": compartidas[:50],
            "nota": "la misma operación real emparejada con ambas cohortes simuladas",
        },
        "coverage": {
            "instrumentos": len(tickers),
            "emparejados": len([t for t in per_ticker if t["coverage"] == "emparejado"]),
            "solo_real": len([t for t in per_ticker if t["coverage"] == "solo_real"]),
            "solo_simulado": len([t for t in per_ticker if t["coverage"] == "solo_simulado"]),
            "por_instrumento": per_ticker,
        },
        "basis": "cohortes separadas; P&L nunca se cruza ni se suman divisas; huecos etiquetados",
    }
