"""Historial único de movimientos de cartera, mezclado en servidor.

Compras y ventas (``transactions``) y aportaciones/retiradas externas
(libro único manual + extracto deduplicado, ``external_contributions``)
en una sola lista paginada con orden estable
(fecha, creación, origen e id descendentes), para que el cliente no tenga
que mezclar dos listados ni paginar a ciegas.

``amount`` es el flujo de caja firmado hacia la cuenta del bróker:
compra negativa (sale caja), venta positiva, aportación positiva y
retirada negativa. ``gross``/``net`` son magnitudes positivas (en compra
net = gross + comisiones; en venta net = gross - comisiones; en
aportación/retirada gross = net = importe y comisiones 0). ``fx_rate``
convierte la divisa del movimiento a la base de la cartera con el tipo
fechado en su fecha y fresco; sin tipo queda ``None``, nunca 1 inventado
(salvo misma divisa, donde 1 es el tipo real). El ISIN es el real de la
compañía o ``None`` si no consta o no tiene formato de ISIN.
"""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, Transaction
from app.services.external_contributions import ExternalMovement, external_movements
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService

_KINDS = ("all", "buy", "sell", "contribution", "withdrawal")


def _num(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _real_isin(raw: str | None) -> str | None:
    isin = (raw or "").strip().upper()
    if len(isin) != 12 or not isin.isascii() or not isin.isalnum():
        return None
    if not isin[:2].isalpha():
        return None
    return isin


# Códigos de la leyenda del extracto IBKR publicada en su Reporting
# Reference (Codes - Default Activity Statement, sitio de guias con marca
# Interactive Brokers LLC: ibkrguides.com/reportingreference/reportguide/
# codes_default.htm, actualizada 2025-03-20), unidos con las variantes que
# recoge el análisis de tipos ib-flex (github.com/clifton/ib-flex,
# TYPES_ANALYSIS.md). Ambos documentan el campo Flex Trade.notes como códigos
# de máquina (O = Opening Trade, P = Partial Execution...), con ";".
IBKR_NOTE_CODES = frozenset({
    # Leyenda oficial (ibkrguides)
    "A", "AEx", "Adj", "Al", "Aw", "B", "Bo", "C", "CD", "CP", "Ca",
    "Co", "Cx", "ETF", "Ep", "Ex", "G", "GEA", "HC", "HFI", "HFR",
    "I", "IA", "INV", "L", "LD", "LI", "LT", "Lo", "M", "MEx", "ML",
    "MLG", "MLL", "MSG", "MSL", "O", "P", "PI", "Po", "Pr", "R", "Rb",
    "RED", "Re", "Ri", "RI", "SI", "SL", "SO", "SS", "ST", "SY", "T",
    # Variantes ib-flex (distinta capitalización y códigos extra, p. ej. W)
    "Ae", "Af", "Cd", "Cp", "Cr", "Cs", "D", "Et", "Hc", "Hi", "Hr",
    "Ia", "Iv", "Li", "Ln", "Lt", "Ml", "Mn", "Ms", "Mi", "Mx", "Pt",
    "Fr", "Fp", "Pi", "Pa", "Rd", "Rv", "Si", "Sp", "So", "Ss", "St",
    "Sy", "W",
})

# Identidad de bróker en raw_payload: la fila vino de un extracto, no del alta
# manual (mismos marcadores que usa la conciliación de costes IBKR).
BROKER_IDENTITY_KEYS = ("tradeID", "ibExecID", "transactionID")


def user_notes_and_broker_codes(raw: dict) -> tuple:
    """Separa la nota del usuario de los códigos de máquina del bróker.

    Las importaciones Flex nuevas guardan los códigos en ``ibkr_notes``; las
    filas históricas los llevan volcados en ``notes``, el campo del usuario.
    Una fila con identidad de bróker cuyo ``notes`` son solo códigos de la
    leyenda oficial no tiene nota del usuario: la API sirve notes=None y
    expone los códigos aparte (el front pintaba una «P» a pelo). Un texto
    cualquiera, aunque la fila sea del bróker, es nota del usuario y se sirve.
    Autoría explícita: el alta y la edición manual marcan
    ``notes_author="user"`` y su nota no se suprime nunca, ni aunque sea un
    código de la leyenda (caso límite: una nota histórica "P" sin marcar en
    fila de bróker sigue ocultándose; basta editarla una vez para fijarla).
    """
    notes = raw.get("notes")
    if raw.get("notes_author") == "user":
        codes_raw = raw.get("ibkr_notes")
        codes = (
            [part.strip() for part in codes_raw.split(";") if part.strip()]
            if isinstance(codes_raw, str) and codes_raw.strip()
            else None
        )
        return notes, codes
    codes_raw = raw.get("ibkr_notes")
    codes = None
    if isinstance(codes_raw, str) and codes_raw.strip():
        codes = [part.strip() for part in codes_raw.split(";") if part.strip()]
    elif (
        isinstance(notes, str)
        and notes.strip()
        and any(raw.get(key) for key in BROKER_IDENTITY_KEYS)
    ):
        parts = [part.strip() for part in notes.split(";") if part.strip()]
        if parts and all(part in IBKR_NOTE_CODES for part in parts):
            codes = parts
            notes = None
    return notes, codes



class PortfolioHistoryService:
    def __init__(self) -> None:
        self.fx = PortfolioFXService()

    def history(
        self,
        db: Session,
        *,
        kind: str = "all",
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        if kind not in _KINDS:
            raise ValueError(f"kind debe ser uno de {', '.join(_KINDS)}")
        if kind in ("buy", "sell"):
            # Estos filtros no mezclan efectivo: paginar sus claves en SQL
            # no altera la unión deduplicada de Todo/entradas/salidas.
            filters = (Transaction.action == kind, *tenant_filters(db, Transaction))
            total = db.scalar(select(func.count()).select_from(Transaction).where(*filters)) or 0
            rows = db.execute(
                select(Transaction.id, Transaction.trade_date, Transaction.created_at)
                .where(*filters)
                .order_by(Transaction.trade_date.desc(), Transaction.created_at.desc().nulls_last(), Transaction.id.desc())
                .limit(limit)
                .offset(offset)
            ).all()
            page = [(row.trade_date, row.created_at, "transaction", row.id, None) for row in rows]
        else:
            # Claves de ambas fuentes ya deduplicadas (el depósito del
            # extracto con gemela manual cuenta una vez, como en Plan y en
            # el flujo). Solo viajan claves; la fila completa se lee por
            # página.
            keys: list[tuple] = []
            trade_total_delta = 0
            if kind == "all":
                filters = (Transaction.action.in_(("buy", "sell")), *tenant_filters(db, Transaction))
                trade_total = db.scalar(select(func.count()).select_from(Transaction).where(*filters)) or 0
                # A trade below this prefix cannot enter the mixed page:
                # enough trades alone already precede it in the same order.
                rows = db.execute(
                    select(Transaction.id, Transaction.trade_date, Transaction.created_at)
                    .where(*filters)
                    .order_by(Transaction.trade_date.desc(), Transaction.created_at.desc().nulls_last(), Transaction.id.desc())
                    .limit(offset + limit)
                ).all()
                trade_total_delta = trade_total - len(rows)
                keys.extend(
                    (row.trade_date, row.created_at, "transaction", row.id, None)
                    for row in rows
                )
            if kind in ("all", "contribution", "withdrawal"):
                keys.extend(
                    (m.date, m.created_at, m.source, m.id, m)
                    for m in external_movements(db)
                    if kind == "all" or m.kind == kind
                )
            keys.sort(
                key=lambda k: (k[0], k[1] or datetime.min, k[2], k[3]),
                reverse=True,
            )
            total = len(keys) + trade_total_delta
            page = keys[offset : offset + limit]
        base_currency = self.fx.base_currency(db)
        tx_ids = [
            row_id
            for _date, _created, source, row_id, _movement in page
            if source == "transaction"
        ]
        tx_rows = (
            {
                tx.id: (tx, company)
                for tx, company in db.execute(
                    select(Transaction, Company)
                    .outerjoin(Company, Transaction.company_id == Company.id)
                    .where(
                        Transaction.id.in_(tx_ids),
                        *tenant_filters(db, Transaction),
                    )
                ).all()
            }
            if tx_ids
            else {}
        )
        currencies: set[str] = set()
        as_of_dates = []
        for _date, _created, source, row_id, movement in page:
            if source == "transaction":
                loaded = tx_rows.get(row_id)
                if loaded is not None:
                    tx, _company = loaded
                    curr = (tx.currency or "").upper()
                    if curr and curr != base_currency:
                        currencies.add(curr)
                        as_of_dates.append(tx.trade_date)
            elif movement is not None and movement.currency and movement.currency != base_currency:
                currencies.add(movement.currency)
                as_of_dates.append(movement.date)
        fx_table = (
            self.fx.fx_table(
                db,
                currencies=currencies,
                base_currency=base_currency,
                as_of_max=max(as_of_dates),
            )
            if currencies and as_of_dates
            else {}
        )
        fx_cache: dict[tuple[str, Any], float | None] = {}
        items = [
            self._item(
                db,
                source=source,
                row_id=row_id,
                movement=movement,
                base_currency=base_currency,
                tx_rows=tx_rows,
                fx_table=fx_table,
                fx_cache=fx_cache,
            )
            for _date, _created, source, row_id, movement in page
        ]
        items = [item for item in items if item is not None]
        next_offset = offset + len(page)
        has_more = next_offset < total
        return {
            "items": items,
            "total": total,
            "has_more": has_more,
            "next_offset": next_offset if has_more else None,
        }

    def _item(
        self,
        db: Session,
        *,
        source: str,
        row_id: int,
        movement: ExternalMovement | None,
        base_currency: str,
        tx_rows: dict[int, tuple[Transaction, Company | None]] | None = None,
        fx_table: dict | None = None,
        fx_cache: dict[tuple[str, Any], float | None] | None = None,
    ) -> dict | None:
        if source == "transaction":
            if tx_rows is not None:
                row = tx_rows.get(row_id)
            else:
                row = db.execute(
                    select(Transaction, Company)
                    .outerjoin(Company, Transaction.company_id == Company.id)
                    .where(
                        Transaction.id == row_id,
                        *tenant_filters(db, Transaction),
                    )
                ).one_or_none()
            if row is None:
                return None
            tx, company = row
            gross = tx.quantity * tx.price
            net = gross + tx.fees if tx.action == "buy" else gross - tx.fees
            return {
                "id": tx.id,
                "source": "transaction",
                "kind": tx.action,
                "date": tx.trade_date.isoformat(),
                "symbol": company.ticker if company else None,
                "name": company.name if company else None,
                "isin": _real_isin(company.isin if company else None),
                "quantity": _num(tx.quantity),
                "price": _num(tx.price),
                "gross": _money(gross),
                "net": _money(net),
                "fees": _num(tx.fees),
                "currency": (tx.currency or "").upper(),
                "fx_rate": self._fx_rate(
                    db,
                    currency=(tx.currency or "").upper(),
                    base_currency=base_currency,
                    as_of=tx.trade_date,
                    fx_table=fx_table,
                    fx_cache=fx_cache,
                ),
                "amount": _money(-net if tx.action == "buy" else net),
                # La edición compra/venta necesita las notas registradas:
                # sin ellas, guardar desde la fila las borraría.
                "notes": user_notes_and_broker_codes(tx.raw_payload or {})[0] or "",
            }
        if movement is None:
            return None
        return {
            "id": movement.id,
            "source": movement.source,
            "kind": movement.kind,
            "date": movement.date.isoformat(),
            "symbol": None,
            "name": None,
            "isin": None,
            "quantity": None,
            "price": None,
            "gross": _money(movement.amount),
            "net": _money(movement.amount),
            "fees": 0.0,
            "currency": movement.currency,
            "fx_rate": self._fx_rate(
                db,
                currency=movement.currency,
                base_currency=base_currency,
                as_of=movement.date,
                fx_table=fx_table,
                fx_cache=fx_cache,
            ),
            "amount": _money(movement.signed_amount),
            "notes": movement.note,
        }

    def _fx_rate(
        self,
        db: Session,
        *,
        currency: str,
        base_currency: str,
        as_of,
        fx_table: dict | None = None,
        fx_cache: dict[tuple[str, Any], float | None] | None = None,
    ) -> float | None:
        if not currency:
            return None
        if currency == base_currency:
            return 1.0
        cache_key = (currency, as_of)
        if fx_cache is not None and cache_key in fx_cache:
            return fx_cache[cache_key]
        if fx_table is not None:
            rate = self.fx.rate_from_table(
                fx_table,
                quote_currency=currency,
                base_currency=base_currency,
                as_of=as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
        else:
            rate = self.fx.rate(
                db,
                quote_currency=currency,
                base_currency=base_currency,
                as_of=as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
        value = float(rate) if rate is not None else None
        if fx_cache is not None:
            fx_cache[cache_key] = value
        return value
