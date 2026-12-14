"""Import/export portable de actividades con esquema versionado.

Patrón Ghostfolio/Wealthfolio (hueco comparable 6): el usuario puede
llevarse su libro de operaciones en un JSON con esquema y versión
explícitos y reimportarlo (aquí o en otra instancia) sin duplicar.

Documento v1:
    {"schema": "gerarai.activities", "schema_version": 1,
     "exported_at": iso, "activities": [{external_id, date, action,
     ticker, quantity, price, fees, currency, notes}]}

Cantidades como texto decimal (sin perder precisión en JSON). La vista
previa valida esquema/versión, convierte a las patas del import existente
(``ParsedTransaction``) y marca duplicados contra el libro actual con la
misma identidad que el commit: ``external_id`` si viene; si no, huella
económica (fecha, acción, ticker, cantidad, precio, comisión, divisa)
con conteo de ocurrencias, para que dos compras idénticas reales sigan
siendo dos. La confirmación reutiliza ``POST /import/commit``, que
deduplica otra vez al insertar: la previa informa, el commit manda.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, Transaction
from app.services.transaction_import_service import ParsedTransaction

SCHEMA = "gerarai.activities"
SCHEMA_VERSION = 1
MAX_ACTIVITIES = 20_000
# Acciones que el ledger admite como pata importable (compra/venta y caja).
ACTIONS = frozenset(
    {"buy", "sell", "dividend", "interest", "fee", "withholding", "cash_misc",
     "deposit", "withdrawal"}
)


def export_document(db: Session) -> dict[str, Any]:
    rows = db.execute(
        select(Transaction, Company.ticker)
        .outerjoin(Company, Transaction.company_id == Company.id)
        .where(*tenant_filters(db, Transaction))
        .order_by(Transaction.trade_date, Transaction.id)
        .limit(MAX_ACTIVITIES + 1)
    ).all()
    truncated = len(rows) > MAX_ACTIVITIES
    activities = []
    for tx, ticker in rows[:MAX_ACTIVITIES]:
        notes = (tx.raw_payload or {}).get("notes") if isinstance(tx.raw_payload, dict) else None
        activities.append(
            {
                "external_id": tx.external_id,
                "date": tx.trade_date.isoformat(),
                "action": tx.action,
                "ticker": ticker,
                "quantity": str(tx.quantity),
                "price": str(tx.price),
                "fees": str(tx.fees),
                "currency": tx.currency,
                "notes": notes if isinstance(notes, str) else None,
            }
        )
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "truncated": truncated,
        "activities": activities,
    }


def _fingerprint(date_iso: str, action: str, ticker: str, quantity: Decimal,
                 price: Decimal, fees: Decimal, currency: str) -> tuple:
    return (date_iso, action.lower(), ticker.upper(), quantity, price, fees, currency.upper())


def _existing_identities(db: Session) -> tuple[set[str], Counter]:
    rows = db.execute(
        select(Transaction, Company.ticker)
        .outerjoin(Company, Transaction.company_id == Company.id)
        .where(*tenant_filters(db, Transaction))
    ).all()
    external_ids: set[str] = set()
    fingerprints: Counter = Counter()
    for tx, ticker in rows:
        if tx.external_id:
            external_ids.add(tx.external_id)
        if ticker:
            fingerprints[
                _fingerprint(tx.trade_date.isoformat(), tx.action, ticker,
                             Decimal(tx.quantity), Decimal(tx.price),
                             Decimal(tx.fees), tx.currency)
            ] += 1
    return external_ids, fingerprints


def preview_document(db: Session, document: Any) -> dict[str, Any]:
    """Valida el documento y devuelve previa + duplicados, sin guardar nada."""
    if not isinstance(document, dict):
        raise ValueError("El documento portable debe ser un objeto JSON")
    if document.get("schema") != SCHEMA:
        raise ValueError(f"Esquema no reconocido: se esperaba {SCHEMA}")
    if document.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"Versión de esquema no soportada: {document.get('schema_version')!r} "
            f"(esta instancia lee la {SCHEMA_VERSION})"
        )
    activities = document.get("activities")
    if not isinstance(activities, list) or not activities:
        raise ValueError("El documento no trae actividades")
    if len(activities) > MAX_ACTIVITIES:
        raise ValueError(f"El documento supera las {MAX_ACTIVITIES} actividades por lote")

    external_ids, fingerprints = _existing_identities(db)
    seen_external: set[str] = set()
    seen_fingerprints: Counter = Counter()
    items: list[ParsedTransaction] = []
    errors: list[dict[str, Any]] = []
    duplicates = 0
    for index, raw in enumerate(activities, start=1):
        try:
            if not isinstance(raw, dict):
                raise ValueError("actividad no es un objeto")
            action = str(raw.get("action") or "").lower()
            if action not in ACTIONS:
                raise ValueError(f"acción no admitida: {action or '(vacía)'}")
            ticker = str(raw.get("ticker") or "").strip().upper()
            if not ticker:
                raise ValueError("sin ticker")
            day = date.fromisoformat(str(raw.get("date")))
            quantity = Decimal(str(raw.get("quantity")))
            price = Decimal(str(raw.get("price")))
            fees = Decimal(str(raw.get("fees") or "0"))
            currency = str(raw.get("currency") or "EUR").strip().upper()
            if quantity < 0 or fees < 0 or (action in {"buy", "sell"} and price < 0):
                raise ValueError("cantidad/precio/comisión negativos")
            if len(currency) != 3 or not currency.isalpha():
                raise ValueError(f"divisa no válida: {currency}")
        except (ValueError, InvalidOperation) as exc:
            errors.append(
                {"row_number": index, "field": "activity", "message": str(exc),
                 "raw_value": None}
            )
            continue

        external_id = raw.get("external_id")
        external_id = str(external_id)[:120] if external_id else None
        fingerprint = _fingerprint(day.isoformat(), action, ticker, quantity, price, fees, currency)
        seen_fingerprints[fingerprint] += 1
        is_duplicate = bool(
            (external_id and (external_id in external_ids or external_id in seen_external))
            or seen_fingerprints[fingerprint] <= fingerprints.get(fingerprint, 0)
        )
        if external_id:
            seen_external.add(external_id)
        if is_duplicate:
            duplicates += 1
        items.append(
            ParsedTransaction(
                row_number=index,
                ticker=ticker,
                date=day.isoformat(),
                action=action,
                quantity=float(quantity),
                price=float(price),
                fees=float(fees),
                currency=currency,
                notes=str(raw["notes"])[:2000] if raw.get("notes") else None,
                external_ref=external_id,
            )
        )

    return {
        "success": not errors,
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "total_rows": len(activities),
        "valid_rows_count": len(items),
        "invalid_rows_count": len(errors),
        "duplicates_count": duplicates,
        "new_rows_count": len(items) - duplicates,
        "detected_columns": {"format": "gerarai.activities v1"},
        "preview_items": [item.model_dump() for item in items],
        "errors": errors,
        "warnings": [],
        "reconciliation": None,
    }
