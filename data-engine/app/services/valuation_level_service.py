"""Evaluacion diaria de niveles por valoracion (margen de seguridad).

Recorre watchlist + cartera del tenant en UNA pasada (el mismo recorrido
que la pasada DCA del scheduler), resuelve el valor justo canonico por
lotes (``fair_value_service.resolve_fair_values``: precedencia tesis/motor
ya resuelta, sin recalcular el motor) y el ultimo cierre asentado, y pasa
las lecturas por el esqueleto ``entry_level_alerts``:

* solo se avisa al SUBIR a un nivel >= 2 desde el ultimo nivel guardado en
  ``valuation_level_states`` (primera lectura >= 2 tambien avisa: es la
  semantica del esqueleto, distinta del DCA, que siembra en silencio);
* la huella es por MES de senal: el mismo nivel en el mismo mes no se repite;
* sin valor justo publicable (o desactualizado) no hay lectura ni estado:
  nunca se inventa un nivel, y el motivo queda en ``skipped``.

El envio usa ``NotificationService`` tras el commit, como el DCA. Con
``VALUATION_ALERTS_ENABLED=false`` (por defecto) se sigue evaluando y se
guarda el estado, solo se callan los avisos.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.i18n import generation_language
from app.core.tenancy import tenant_filters
from app.models import AlertDelivery, ResearchAlert, ValuationLevelState
from app.services import entry_level_alerts as ela
from app.services import valuation_alert_copy
from app.services.dca_signal_service import tracked_symbols
from app.services.valuation_level_provider import (
    DEFAULT_PARAMS,
    ValuationLevelParams,
    ValuationSnapshot,
    margin_of_safety,
)

logger = logging.getLogger(__name__)

ALERT_TYPE = "valuation_level"
SEVERITY_BY_LEVEL = {4: "critical", 3: "high", 2: "medium"}
_ALLOWED_CHANNELS = ("in_app", "email", "push")

_NY = ZoneInfo("America/New_York")


def _parse_date(value: object) -> date | None:
    """date/datetime o texto ISO -> date; cualquier otra cosa es «sin fecha».

    ``resolve_fair_values`` y ``get_prices_batch`` devuelven ``as_of`` como
    texto ISO, y ``local_date.as_date`` no acepta texto.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _alert_channels(settings: Any) -> list[str]:
    raw = str(getattr(settings, "valuation_alert_channels", "in_app") or "in_app")
    channels = [c.strip() for c in raw.split(",") if c.strip() in _ALLOWED_CHANNELS]
    return list(dict.fromkeys(channels)) or ["in_app"]


def _default_snapshots(
    db: Session, companies: list[Any], *, today: date
) -> dict[str, ValuationSnapshot | None]:
    """Valor justo canonico + ultimo cierre por ticker (por lotes)."""
    from app.services.cached_market_data import CachedMarketDataService
    from app.services.decision_valuation_units import value_currency
    from app.services.fair_value_service import resolve_fair_values
    from app.valuation.currency import monetary_amount_scale

    readings = resolve_fair_values(db, companies, today=today)
    prices = CachedMarketDataService().get_prices_batch(
        db, tuple(int(company.id) for company in companies), as_of=today
    )
    out: dict[str, ValuationSnapshot | None] = {}
    for company in companies:
        ticker = str(company.ticker).upper()
        reading = readings.get(int(company.id)) or {}
        price_row = prices.get(int(company.id)) or {}
        value = reading.get("value")
        raw_price = price_row.get("price")
        currency = value_currency(reading.get("currency"))
        unit = monetary_amount_scale(price_row.get("currency"))
        # Sólo subunidades de la misma moneda. No hay FX fechado aquí:
        # nunca etiquetar USD como EUR ni comparar GBp crudos contra GBP.
        price = (
            float(raw_price) / unit[1]
            if raw_price is not None and unit is not None and unit[0] == currency
            else None
        )
        out[ticker] = ValuationSnapshot(
            fair_value=float(value) if value is not None else None,
            fair_value_as_of=_parse_date(reading.get("as_of")),
            fair_value_source=str(reading.get("source") or ""),
            fair_value_stale=bool(reading.get("stale")),
            price=price,
            price_comparable=raw_price is None or price is not None,
            fair_value_publishable=reading.get("publishable") is True,
            price_as_of=_parse_date(price_row.get("as_of")),
            price_source=str(price_row.get("source") or "market_prices"),
            currency=currency,
            thesis_version=reading.get("thesis_version"),
        )
    return out


# Una lectura que ya no es publicable o comparable invalida el nivel
# anterior. Las ausencias transitorias (sin_precio, sin_datos) lo conservan.
_STATE_INVALIDATING_REASONS = frozenset({
    "valor_desactualizado", "valor_no_plausible", "valor_no_publicable",
    "divisa_no_comparable", "fecha_valor_no_valida", "fecha_precio_no_valida",
})


def _valuation_payload(
    symbol: str,
    reading: ela.LevelReading,
    snapshot: ValuationSnapshot,
    *,
    company_name: str | None,
    previous_level: int | None,
    sources: list[str],
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "company_name": company_name,
        "level": reading.level,
        "previous_level": previous_level,
        "margin": margin_of_safety(snapshot.fair_value, snapshot.price),
        "fair_value": snapshot.fair_value,
        "fair_value_as_of": snapshot.fair_value_as_of.isoformat() if snapshot.fair_value_as_of else None,
        "fair_value_source": snapshot.fair_value_source,
        "thesis_version": snapshot.thesis_version,
        "close": snapshot.price,
        "currency": snapshot.currency,
        "status": reading.status,
        "signal_date": reading.signal_date.isoformat(),
        "params_version": reading.model_version,
        "sources": list(sources),
    }


def _emit_alert_row(
    db: Session, val: dict[str, Any], *, company_id: int | None, settings: Any
) -> tuple[str, ResearchAlert | int]:
    """Inserta la alerta SIN commit: va en la misma transaccion que el estado."""
    from app.services.review_alert_service import ReviewAlertService

    service = ReviewAlertService()
    parts = [ALERT_TYPE, val["symbol"], ela.signal_period(date.fromisoformat(val["signal_date"])), str(val["level"])]
    fingerprint = service.fingerprint_for(db, parts)
    exists = db.scalar(
        select(ResearchAlert.id).where(ResearchAlert.fingerprint == fingerprint, *tenant_filters(db, ResearchAlert))
    )
    if exists is not None:
        return "duplicate", exists
    language = generation_language(db)
    metadata: dict[str, Any] = {"valuation": val}
    if language != "es":
        metadata["language"] = language
    alert = service.emit_alert(
        db,
        company_id=company_id,
        alert_type=ALERT_TYPE,
        severity=SEVERITY_BY_LEVEL.get(int(val["level"]), "low"),
        title=valuation_alert_copy.title(val, language),
        message=valuation_alert_copy.message_text(val, language),
        fingerprint_parts=parts,
        channels=_alert_channels(settings),
        metadata=metadata,
    )
    # Intencion de entrega DURABLE: una fila 'pending' por canal externo en la
    # misma transaccion que la alerta (mismo patron que el DCA).
    for channel in alert.channels or []:
        if channel in ("in_app", "telegram"):
            continue
        already = db.scalar(
            select(AlertDelivery.id).where(AlertDelivery.alert_id == alert.id, AlertDelivery.channel == channel)
        )
        if already is None:
            db.add(AlertDelivery(tenant_id=alert.tenant_id, alert_id=alert.id, channel=channel))
    db.flush()
    return "alerted", alert


def _dispatch_alert(db: Session, alert: ResearchAlert) -> dict:
    """Entrega tras el commit; un fallo de canal no pierde la alerta."""
    from app.services.notification_service import NotificationService

    try:
        deliveries = NotificationService().dispatch(db, alert)
    except Exception:  # noqa: BLE001 - el aviso queda en la app aunque falle un canal
        logger.warning("valuation dispatch failed alert_id=%s", alert.id, exc_info=True)
        db.rollback()
        deliveries = {"error": "dispatch_error"}
    return {
        "status": "alerted",
        "alert_id": alert.id,
        "deliveries": {k: v.get("status") if isinstance(v, dict) else v for k, v in deliveries.items()},
    }


def evaluate_valuation_levels(
    db: Session,
    *,
    today: date | None = None,
    now: datetime | None = None,
    params: ValuationLevelParams = DEFAULT_PARAMS,
    symbols: set[str] | None = None,
    snapshots: dict[str, ValuationSnapshot | None] | None = None,
) -> dict[str, Any]:
    """Evalua watchlist + cartera del tenant de la sesion. Devuelve un resumen.

    ``snapshots`` (opcional) inyecta el valor justo + precio por ticker
    (clave = ticker en mayusculas); sin el, se resuelven de la base de datos
    por lotes. Es la costura que usan los tests para no depender de tesis ni
    de precios reales.
    """
    from app.services.valuation_level_provider import ValuationLevelProvider

    settings = get_settings()
    now = now or datetime.now(UTC)
    today = today or now.astimezone(_NY).date()
    tenant_id = db.info.get("tenant_id")
    tenant_int = int(tenant_id) if tenant_id is not None else 0
    tracked = tracked_symbols(db)
    summary: dict[str, Any] = {
        "tracked": len(tracked),
        "evaluated": 0,
        "alerted": [],
        "skipped": [],
        "errors": [],
        "alerts_enabled": bool(settings.valuation_alerts_enabled),
        "params_version": params.version,
    }
    companies = []
    for symbol, item in tracked.items():
        if symbols is not None and symbol not in symbols:
            continue
        if item.company is None:
            summary["skipped"].append({"symbol": symbol, "reason": "sin_empresa"})
            continue
        companies.append(item.company)
    if snapshots is None:
        snapshots = _default_snapshots(db, companies, today=today)
    provider = ValuationLevelProvider(
        load_snapshot=lambda t: snapshots.get(t.strip().upper()),
        params=params,
        today=today,
    )
    tickers = sorted(tracked)
    if symbols is not None:
        tickers = [t for t in tickers if t in symbols]
    readings = ela.collect_readings(provider, tickers)
    states = {
        str(row.symbol).upper(): row
        for row in db.scalars(select(ValuationLevelState).where(*tenant_filters(db, ValuationLevelState)))
    }
    last_levels = {symbol: row.level for symbol, row in states.items()}
    events, _new_state = ela.plan_events(tenant_int, readings, last_levels)
    events_by_ticker = {event.reading.ticker: event for event in events}
    reading_by_ticker = {
        reading.ticker: reading for reading in readings if reading is not None
    }
    for symbol, reading in reading_by_ticker.items():
        snapshot = snapshots.get(symbol)
        if snapshot is None:
            # Inalcanzable (sin snapshot no hay lectura), pero nunca se rompe
            # la pasada por un estado inconsistente.
            summary["skipped"].append({"symbol": symbol, "reason": "sin_datos"})
            continue
        item = tracked.get(symbol)
        state = states.get(symbol)
        if state is None:
            state = ValuationLevelState(tenant_id=tenant_id, symbol=symbol)
            db.add(state)
            states[symbol] = state
        elif state.level != reading.level:
            state.previous_level = state.level
        state.company_id = item.company.id if item is not None and item.company is not None else None
        state.level = reading.level
        state.status = reading.status
        state.period = ela.signal_period(reading.signal_date)
        state.signal_date = reading.signal_date
        state.close = Decimal(str(round(reading.close, 6))) if reading.close is not None else None
        state.fair_value = (
            Decimal(str(snapshot.fair_value)) if snapshot.fair_value is not None else None
        )
        margin = margin_of_safety(snapshot.fair_value, snapshot.price)
        state.margin = Decimal(str(margin)) if margin is not None else None
        state.fair_value_source = snapshot.fair_value_source or None
        state.params_version = params.version
        state.evaluated_at = now
        state.data_source = f"{snapshot.fair_value_source or 'sin-fuente'}:{snapshot.price_source}"[:40]
        db.flush()
        summary["evaluated"] += 1
        event = events_by_ticker.get(symbol)
        if (
            event is None
            and settings.valuation_alerts_enabled
            and state.last_alerted_level is None
            and reading.level >= ela.DEFAULT_MIN_LEVEL
        ):
            # Transicion avisos off->on: con los avisos apagados el nivel se
            # guarda en silencio, y sin este evento sintetico encenderlos se
            # tragaría el nivel vigente (la lectura ya no «sube» respecto al
            # estado). Al encender, el primer nivel existente SI avisa, una
            # vez (decision de producto 2026-12-08). Solo si NUNCA se aviso
            # del ticker (last_alerted_level NULL): una subida silenciada
            # despues de un aviso previo sigue la semantica del esqueleto.
            event = ela.EntryEvent(
                reading=reading,
                previous_level=None,
                fingerprint=ela.fingerprint(tenant_int, reading),
            )
        if event is None:
            continue
        if not settings.valuation_alerts_enabled:
            continue
        val = _valuation_payload(
            symbol,
            reading,
            snapshot,
            company_name=item.company.name if item is not None and item.company is not None else None,
            previous_level=event.previous_level,
            sources=list(item.sources) if item is not None else [],
        )
        # Estado y alerta en UNA transaccion: un fallo entre ambos deja el nivel
        # sin guardar y el reintento vuelve a emitir el aviso.
        try:
            status, emitted = _emit_alert_row(db, val, company_id=state.company_id, settings=settings)
            state.last_alerted_level = reading.level
            state.last_alerted_period = state.period
            db.commit()
        except Exception:
            db.rollback()
            raise
        if status == "alerted":
            # "alerted" solo llega con la fila recien creada; el duplicado
            # devuelve el id y nunca pasa por aqui.
            assert isinstance(emitted, ResearchAlert)
            outcome = _dispatch_alert(db, emitted)
            summary["alerted"].append({"symbol": symbol, "level": reading.level, **outcome})
    for symbol, reading in zip(tickers, readings):
        if reading is None:
            item = tracked.get(symbol)
            if item is None or item.company is None:
                continue  # ya registrado como sin_empresa
            snapshot = snapshots.get(symbol)
            reason = (snapshot.skip_reason(today) or "sin_lectura") if snapshot else "sin_datos"
            summary["skipped"].append({"symbol": symbol, "reason": reason})
            if reason in _STATE_INVALIDATING_REASONS and symbol in states:
                # A21: sin lectura por valor desactualizado/no plausible,
                # el nivel anterior se quedaba en BD y la watchlist lo
                # seguia mostrando como vigente (PRM nivel 4 con valor
                # 26x el precio). Sin lectura valida no hay estado.
                db.delete(states.pop(symbol))
    # Los tickers que ya no se siguen dejan de mostrarse.
    for symbol, state in states.items():
        if symbol not in tracked:
            db.delete(state)
    db.commit()
    return summary
