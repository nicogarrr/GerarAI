"""Huella de los datos de cartera que alimentan un informe fiscal persistido.

Un ``TaxReport`` guarda las cifras del momento en que se generó. Si después se
añade, edita o borra una operación, un movimiento de caja, un dividendo, una
conversión de divisa o un tipo de cambio BCE (o cambia la divisa base), el
informe guardado ya no describe la cartera actual: un informe generado el
18-oct no puede seguir leyéndose como vigente en diciembre porque el backfill
de tipos BCE llegó después. Esta huella permite
detectarlo al leer sin recalcular el informe y sin borrarlo: se guarda junto al
``TaxReport`` y se compara con la que producen los datos de hoy.

Solo lectura: no calcula cifras fiscales ni escribe en la base de datos.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import CashBalance, FXRate, FxConversion, Portfolio, Transaction

#: Versión del formato de huella. Al cambiarlo, los informes guardados con una
#: versión anterior se consideran desactualizados (nunca vigentes por error).
FINGERPRINT_VERSION = 2

#: Acciones que el informe fiscal trata como dividendo/retención. Se comparan
#: por subcadena en el servicio; aquí se replica para separar el grupo visible.
_DIVIDEND_ACTIONS = frozenset({"dividend", "div", "cash_dividend", "withholding"})


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


def _canonical(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=_json_default
    )


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _max_updated(rows) -> str | None:
    stamps = [row.updated_at for row in rows if row.updated_at is not None]
    return _iso(max(stamps)) if stamps else None


def _is_dividend(action: str | None) -> bool:
    normalized = (action or "").lower()
    return (
        normalized in _DIVIDEND_ACTIONS
        or "dividend" in normalized
        or "withholding" in normalized
    )


def _transaction_payload(row) -> dict:
    return {
        "id": row.id,
        "action": row.action,
        "trade_date": _iso(row.trade_date),
        "quantity": row.quantity,
        "price": row.price,
        "fees": row.fees,
        "currency": row.currency,
        "company_id": row.company_id,
        "external_id": row.external_id,
        "raw_payload": row.raw_payload or {},
        "updated_at": _iso(row.updated_at),
    }


def _fx_conversion_payload(row) -> dict:
    return {
        "id": row.id,
        "trade_date": _iso(row.trade_date),
        "disposed_currency": row.disposed_currency,
        "disposed_amount": row.disposed_amount,
        "acquired_currency": row.acquired_currency,
        "acquired_amount": row.acquired_amount,
        "external_id": row.external_id,
        "raw_payload": row.raw_payload or {},
        "updated_at": _iso(row.updated_at),
    }


def _fx_rate_payload(row) -> dict:
    return {
        "id": row.id,
        "base_currency": row.base_currency,
        "quote_currency": row.quote_currency,
        "rate": row.rate,
        "rate_date": _iso(row.rate_date),
        "source": row.source,
        "updated_at": _iso(row.updated_at),
    }


def _cash_payload(row) -> dict:
    return {
        "id": row.id,
        "currency": row.currency,
        "balance": row.balance,
        "settled_cash": row.settled_cash,
        "as_of": _iso(row.as_of),
        "source": row.source,
        "updated_at": _iso(row.updated_at),
    }


def _group(rows, payload) -> dict:
    data = [payload(row) for row in rows]
    return {
        "count": len(data),
        "hash": _digest(data),
        "max_updated_at": _max_updated(rows),
    }


def data_fingerprint(db: Session, fiscal_year: int) -> dict:
    """Huella de las filas relevantes para el informe de ``fiscal_year``.

    Transacciones (todas las anteriores al cierre: el FIFO arrastra lotes de
    ejercicios previos) y caja se agrupan aparte de dividendos/retenciones
    para que el diagnóstico sea legible. Cada grupo lleva hash, número de filas
    y su ``updated_at`` más reciente; ``digest`` combina los tres.
    """
    end = date(fiscal_year, 12, 31)
    tx_rows = db.execute(
        select(
            Transaction.id,
            Transaction.action,
            Transaction.trade_date,
            Transaction.quantity,
            Transaction.price,
            Transaction.fees,
            Transaction.currency,
            Transaction.company_id,
            Transaction.external_id,
            Transaction.raw_payload,
            Transaction.updated_at,
        )
        .where(
            Transaction.trade_date <= end,
            *tenant_filters(db, Transaction),
        )
        .order_by(Transaction.id)
    ).all()
    cash_rows = db.execute(
        select(
            CashBalance.id,
            CashBalance.currency,
            CashBalance.balance,
            CashBalance.settled_cash,
            CashBalance.as_of,
            CashBalance.source,
            CashBalance.updated_at,
        )
        .where(*tenant_filters(db, CashBalance))
        .order_by(CashBalance.id)
    ).all()
    dividend_rows = [row for row in tx_rows if _is_dividend(row.action)]
    other_rows = [row for row in tx_rows if not _is_dividend(row.action)]
    # Conversiones reales y tipos BCE: alimentan el libro de divisas y la
    # conversión a EUR de cada operación. Sin ellos en la huella, un
    # backfill de tipos posterior a la generación no marcaba stale.
    fx_conversion_rows = db.execute(
        select(
            FxConversion.id,
            FxConversion.trade_date,
            FxConversion.disposed_currency,
            FxConversion.disposed_amount,
            FxConversion.acquired_currency,
            FxConversion.acquired_amount,
            FxConversion.external_id,
            FxConversion.raw_payload,
            FxConversion.updated_at,
        )
        .where(
            FxConversion.trade_date <= end,
            *tenant_filters(db, FxConversion),
        )
        .order_by(FxConversion.id)
    ).all()
    fx_rate_rows = db.execute(
        select(
            FXRate.id,
            FXRate.base_currency,
            FXRate.quote_currency,
            FXRate.rate,
            FXRate.rate_date,
            FXRate.source,
            FXRate.updated_at,
        )
        .where(
            FXRate.rate_date <= end,
            *tenant_filters(db, FXRate),
        )
        .order_by(FXRate.id)
    ).all()
    portfolio = db.scalar(
        select(Portfolio)
        .where(Portfolio.is_default.is_(True), *tenant_filters(db, Portfolio))
        .order_by(Portfolio.id)
        .limit(1)
    )
    body = {
        "version": FINGERPRINT_VERSION,
        "transactions": _group(other_rows, _transaction_payload),
        "cash": _group(cash_rows, _cash_payload),
        "dividends": _group(dividend_rows, _transaction_payload),
        "fx_conversions": _group(fx_conversion_rows, _fx_conversion_payload),
        "fx_rates": _group(fx_rate_rows, _fx_rate_payload),
        "base_currency": (portfolio.base_currency if portfolio else "EUR").upper(),
    }
    return {**body, "digest": _digest(body)}


def fingerprint_digest(fingerprint: Any) -> str | None:
    """``digest`` de una huella guardada, o None si no tiene el formato actual."""
    if not isinstance(fingerprint, dict):
        return None
    # Huellas de versiones anteriores se aceptan como digest guardado: al
    # compararlas con la huella actual (otra versión, otro cuerpo) difieren
    # y el informe queda stale, nunca vigente por error.
    if fingerprint.get("version") not in (1, FINGERPRINT_VERSION):
        return None
    digest = fingerprint.get("digest")
    return digest if isinstance(digest, str) and digest else None


