"""Historial único de movimientos de cartera, mezclado en servidor.

Compras y ventas (``transactions``) y aportaciones/retiradas del plan
(``plan_contributions``) en una sola lista paginada con orden estable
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

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, literal, select, union_all
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, PlanContribution, Transaction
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
        page = self._page_keys(db, kind=kind, limit=limit, offset=offset)
        total = self._total(db, kind=kind)
        base_currency = self.fx.base_currency(db)
        items = [
            self._item(db, source=source, row_id=row_id, base_currency=base_currency)
            for source, row_id in page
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

    def _union(self, db: Session, *, kind: str):
        """(source, id, fecha, creado) de ambas fuentes ya filtradas."""
        selects = []
        if kind in ("all", "buy", "sell"):
            actions = ["buy", "sell"] if kind == "all" else [kind]
            selects.append(
                select(
                    literal("transaction").label("source"),
                    Transaction.id.label("row_id"),
                    Transaction.trade_date.label("row_date"),
                    Transaction.created_at.label("row_created"),
                ).where(
                    Transaction.action.in_(actions),
                    *tenant_filters(db, Transaction),
                )
            )
        if kind in ("all", "contribution", "withdrawal"):
            kinds = (
                ["contribution", "withdrawal"] if kind == "all" else [kind]
            )
            selects.append(
                select(
                    literal("plan").label("source"),
                    PlanContribution.id.label("row_id"),
                    PlanContribution.date.label("row_date"),
                    PlanContribution.created_at.label("row_created"),
                ).where(
                    # Filas anteriores a 0196: kind contribution por default;
                    # el coalesce cubre una BD local aún sin migrar el dato.
                    func.coalesce(PlanContribution.kind, "contribution").in_(kinds),
                    *tenant_filters(db, PlanContribution),
                )
            )
        return union_all(*selects).subquery()

    def _page_keys(
        self, db: Session, *, kind: str, limit: int, offset: int
    ) -> list[tuple[str, int]]:
        merged = self._union(db, kind=kind)
        rows = db.execute(
            select(merged.c.source, merged.c.row_id)
            .order_by(
                merged.c.row_date.desc(),
                merged.c.row_created.desc(),
                merged.c.source.desc(),
                merged.c.row_id.desc(),
            )
            .limit(limit)
            .offset(offset)
        ).all()
        return [(row.source, row.row_id) for row in rows]

    def _total(self, db: Session, *, kind: str) -> int:
        merged = self._union(db, kind=kind)
        return db.scalar(select(func.count()).select_from(merged)) or 0

    def _item(
        self, db: Session, *, source: str, row_id: int, base_currency: str
    ) -> dict | None:
        if source == "transaction":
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
                ),
                "amount": _money(-net if tx.action == "buy" else net),
            }
        movement = db.scalar(
            select(PlanContribution).where(
                PlanContribution.id == row_id,
                *tenant_filters(db, PlanContribution),
            )
        )
        if movement is None:
            return None
        kind = movement.kind or "contribution"
        return {
            "id": movement.id,
            "kind": kind,
            "date": movement.date.isoformat(),
            "symbol": None,
            "name": None,
            "isin": None,
            "quantity": None,
            "price": None,
            "gross": _money(movement.amount),
            "net": _money(movement.amount),
            "fees": 0.0,
            "currency": (movement.currency or "").upper(),
            "fx_rate": self._fx_rate(
                db,
                currency=(movement.currency or "").upper(),
                base_currency=base_currency,
                as_of=movement.date,
            ),
            "amount": _money(
                -movement.amount if kind == "withdrawal" else movement.amount
            ),
        }

    def _fx_rate(
        self, db: Session, *, currency: str, base_currency: str, as_of
    ) -> float | None:
        if not currency:
            return None
        if currency == base_currency:
            return 1.0
        rate = self.fx.rate(
            db,
            quote_currency=currency,
            base_currency=base_currency,
            as_of=as_of,
            max_age_days=MAX_FX_AGE_DAYS,
        )
        return float(rate) if rate is not None else None
