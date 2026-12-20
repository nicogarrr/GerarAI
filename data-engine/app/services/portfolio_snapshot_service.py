from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import delete, desc, func, select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import (
    CashBalance,
    CashDailySnapshot,
    Portfolio,
    PortfolioDailySnapshot,
    Position,
    PositionDailySnapshot,
    Transaction,
)
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService, currency_key


class _CashAggregate(NamedTuple):
    """Una divisa, sumando duplicados antiguos antes de escribir la foto.

    ``CashDailySnapshot`` es único por (foto, divisa); dos filas de caja de la
    misma divisa rompían la captura con IntegrityError.
    """

    currency: str
    balance: Decimal
    as_of: date
    source: str


# Una caja arrastrada (cash_carried_forward) deja de valer como dato fresco
# pasados 3 dias habiles (lu-vi; festivos no modelados): ese dia la caja
# cuenta como dato ausente (cobertura < 1) y el retorno queda bloqueado en
# vez de publicarse con una caja obsoleta.
CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS = 3


def ranked_daily_snapshots(
    db: Session,
    portfolio_ids,
    *,
    tenant_id: int | None = None,
    before: date | None = None,
    max_rank: int = 1,
) -> dict[int, list[PortfolioDailySnapshot]]:
    """Últimas fotos diarias por cartera en UNA consulta (P12, anti N+1).

    ``rn=1`` es la foto más reciente de cada cartera y ``rn=2`` la anterior
    (única por tenant/cartera/fecha, así que el orden fecha+id es total).
    Con ``before`` el ranking se calcula solo sobre fotos anteriores a esa
    fecha: ``rn=1`` pasa a ser «la foto previa a ``before``». Antes Inicio
    y el Cerebro lanzaban una consulta por cartera para la foto anterior
    (y otra por cartera para la última en el Cerebro): con multicuenta el
    coste crecía lineal en consultas por petición.

    Devuelve ``{portfolio_id: [foto rn=1, foto rn=2, ...]}``; una cartera
    sin fotos simplemente no aparece (nunca una foto inventada).
    """
    ids = sorted({int(pid) for pid in portfolio_ids})
    if not ids or max_rank < 1:
        return {}
    filters = (
        [PortfolioDailySnapshot.tenant_id == tenant_id]
        if tenant_id is not None
        else tenant_filters(db, PortfolioDailySnapshot)
    )
    ranked = select(
        PortfolioDailySnapshot.id.label("id"),
        PortfolioDailySnapshot.portfolio_id.label("portfolio_id"),
        func.row_number()
        .over(
            partition_by=PortfolioDailySnapshot.portfolio_id,
            order_by=(
                PortfolioDailySnapshot.snapshot_date.desc(),
                PortfolioDailySnapshot.id.desc(),
            ),
        )
        .label("rn"),
    ).where(PortfolioDailySnapshot.portfolio_id.in_(ids), *filters)
    if before is not None:
        ranked = ranked.where(PortfolioDailySnapshot.snapshot_date < before)
    ranked = ranked.subquery()
    rows = db.execute(
        select(PortfolioDailySnapshot, ranked.c.rn)
        .join(ranked, ranked.c.id == PortfolioDailySnapshot.id)
        .where(ranked.c.rn <= max_rank)
        .order_by(ranked.c.portfolio_id, ranked.c.rn)
    ).all()
    by_portfolio: dict[int, list[PortfolioDailySnapshot]] = {}
    for snapshot, _rn in rows:
        by_portfolio.setdefault(int(snapshot.portfolio_id), []).append(snapshot)
    return by_portfolio


class PortfolioSnapshotService:
    """Persist end-of-day position, cash and valuation inputs for reproducible returns."""

    @staticmethod
    def _business_days_between(start: date, end: date) -> int:
        """Dias habiles (lu-vi) en (start, end]. Festivos no modelados."""
        days = 0
        current = start
        while current < end:
            current += timedelta(days=1)
            if current.weekday() < 5:
                days += 1
        return days

    def __init__(self) -> None:
        self.fx = PortfolioFXService()

    def capture(
        self,
        db: Session,
        *,
        as_of: date | None = None,
        source: str = "market_refresh",
    ) -> PortfolioDailySnapshot:
        # Fecha por defecto = hoy en Madrid (local_today), no el dia UTC del
        # servidor: prod corre TZ=UTC y tras medianoche Madrid date.today() aun
        # es ayer; la foto se pisaba con la del dia anterior y los lectores
        # (proactividad, plan) filtran por local_today().
        snapshot_date = as_of or local_today()
        portfolio = self.fx.ensure_portfolio(db)
        db.flush()  # autoflush=False: incluir posiciones/caja pendientes del caller
        # EV-5013: dos capturas del mismo dia a la vez (refresco intradia y horario
        # o manual) borraban e insertaban los hijos entrelazados y la segunda
        # chocaba con uq_position_daily_snapshot_company. El lock de fila del
        # portfolio las serializa con FOR NO KEY UPDATE (no choca con el FOR KEY SHARE
        # que Postgres toma en cada INSERT de hijo con FK, p.ej. ibkr_import en su
        # tx larga; sin deadlock). La segunda espera al commit de la primera y
        # lee posiciones/foto ya actualizadas). Cubre tambien la creacion de la
        # foto del dia. No-op en SQLite.
        db.execute(
            select(Portfolio.id).where(Portfolio.id == portfolio.id).with_for_update(key_share=True)
        ).all()
        positions = list(
            db.scalars(
                select(Position)
                .where(Position.portfolio_id == portfolio.id)
                .order_by(Position.company_id)
            ).all()
        )
        raw_cash_rows = list(
            db.scalars(select(CashBalance).order_by(CashBalance.currency, CashBalance.id)).all()
        )
        grouped_cash: dict[str, list[CashBalance]] = {}
        for row in raw_cash_rows:
            grouped_cash.setdefault(currency_key(row.currency), []).append(row)
        cash_rows = [
            _CashAggregate(
                currency=rows[0].currency,
                balance=sum((row.balance for row in rows), Decimal("0")),
                as_of=max(row.as_of for row in rows),
                source=rows[0].source,
            )
            for rows in grouped_cash.values()
        ]
        existing = db.scalar(
            select(PortfolioDailySnapshot).where(
                PortfolioDailySnapshot.portfolio_id == portfolio.id,
                PortfolioDailySnapshot.snapshot_date == snapshot_date,
            )
        )
        if existing:
            db.execute(
                delete(PositionDailySnapshot).where(
                    PositionDailySnapshot.portfolio_snapshot_id == existing.id
                )
            )
            db.execute(
                delete(CashDailySnapshot).where(
                    CashDailySnapshot.portfolio_snapshot_id == existing.id
                )
            )
            snapshot = existing
        else:
            snapshot = PortfolioDailySnapshot(
                portfolio_id=portfolio.id,
                snapshot_date=snapshot_date,
                base_currency=portfolio.base_currency,
                positions_value_base=Decimal("0"),
                cash_value_base=Decimal("0"),
                total_value_base=Decimal("0"),
                metadata_={},
            )
            db.add(snapshot)
            db.flush()

        position_values: list[tuple[Position, Decimal | None, Decimal | None]] = []
        positions_value = Decimal("0")
        missing_pricing: list[dict[str, Any]] = []
        positions_carried_forward: list[dict[str, Any]] = []
        positions_stale_forward: list[dict[str, Any]] = []
        # Precio del último cierre arrastrado (fin de semana/festivo): la
        # foto horaria de un domingo fechaba las posiciones al viernes y
        # las marcaba sin valorar, rompiendo el tramo y el XIRR cada fin
        # de semana. Se arrastra como la caja: <=3 días hábiles y sin
        # operaciones de esa empresa tras la fecha del precio (con compra
        # posterior, cantidad actual x precio viejo no es el valor).
        carried_price_companies: set[int] = set()
        old_price_positions = [
            position for position in positions
            if position.as_of is not None and position.as_of < snapshot_date
            and not position.valuation_hold_reason
        ]
        if old_price_positions:
            moved_after: dict[int, list[date]] = {}
            for company_id, trade_date in db.execute(
                select(Transaction.company_id, Transaction.trade_date).where(
                    Transaction.company_id.in_({p.company_id for p in old_price_positions}),
                    Transaction.action.in_(["buy", "sell", "split", "transfer"]),
                    Transaction.trade_date <= snapshot_date,
                    *tenant_filters(db, Transaction),
                )
            ).all():
                moved_after.setdefault(int(company_id), []).append(trade_date)
            for position in old_price_positions:
                if any(day > position.as_of for day in moved_after.get(int(position.company_id), [])):
                    continue
                if self._business_days_between(position.as_of, snapshot_date) <= CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS:
                    carried_price_companies.add(int(position.company_id))
                    positions_carried_forward.append({
                        "company_id": position.company_id,
                        "valuation_date": position.as_of.isoformat(),
                    })
                else:
                    positions_stale_forward.append({
                        "company_id": position.company_id,
                        "valuation_date": position.as_of.isoformat(),
                    })
        # Lote FX: 1 query para todas las posiciones (anti N+1).
        position_rates = self.fx.rates_for(
            db,
            quote_currencies={position.currency for position in positions},
            base_currency=portfolio.base_currency,
            as_of=snapshot_date,
            max_age_days=MAX_FX_AGE_DAYS,
        )
        for position in positions:
            native = position.quantity * position.market_price
            rate = position_rates.get(currency_key(position.currency))
            base = native * rate if rate is not None and position.market_price > 0 else None
            if base is None or position.valuation_hold_reason or (
                position.as_of != snapshot_date
                and int(position.company_id) not in carried_price_companies
            ):
                missing_pricing.append(
                    {
                        "company_id": position.company_id,
                        "currency": position.currency,
                        "valuation_date": position.as_of.isoformat(),
                    }
                )
            else:
                positions_value += base
            position_values.append((position, rate, base))

        cash_values: list[tuple[_CashAggregate, Decimal | None, Decimal | None]] = []
        cash_value = Decimal("0")
        # Lote FX: 1 query para todas las cajas (anti N+1).
        cash_rates = self.fx.rates_for(
            db,
            quote_currencies={cash.currency for cash in cash_rows},
            base_currency=portfolio.base_currency,
            as_of=snapshot_date,
            max_age_days=MAX_FX_AGE_DAYS,
        )
        cash_carried_forward: list[dict[str, Any]] = []
        cash_stale_forward: list[dict[str, Any]] = []
        cash_reconciled_from_ledger: list[dict[str, Any]] = []
        cash_reconciliation_blockers: list[dict[str, Any]] = []
        reconciled_cash: dict[str, Decimal] = {}
        known_cash_currencies = {currency_key(row.currency) for row in cash_rows}
        for cash in cash_rows:
            rate = cash_rates.get(currency_key(cash.currency))
            # Extracto anterior a la foto: se reconcilia con los
            # movimientos ya importados (compra/venta/dividendo/depósito/
            # conversión) en vez de excluir la caja y romper el XIRR.
            # Sin movimientos es el arrastre de siempre; con un movimiento
            # ambiguo, bloqueado y declarado, nunca estimado.
            derived_balance = cash.balance
            carried = False
            if cash.as_of < snapshot_date:
                from app.services.portfolio_cash_reconciliation import reconcile_cash

                reconciliation = reconcile_cash(
                    db,
                    currency=cash.currency,
                    balance=cash.balance,
                    statement_as_of=cash.as_of,
                    as_of=snapshot_date,
                    known_currencies=known_cash_currencies,
                )
                if reconciliation.balance is not None:
                    derived_balance = reconciliation.balance
                    carried = True
                    if reconciliation.movements:
                        cash_reconciled_from_ledger.append({
                            "cash_currency": cash.currency,
                            "statement_date": cash.as_of.isoformat(),
                            "movements": reconciliation.movements,
                        })
                else:
                    cash_reconciliation_blockers.append({
                        "cash_currency": cash.currency,
                        "valuation_date": cash.as_of.isoformat(),
                        "blocker": reconciliation.blocker,
                    })
            reconciled_cash[currency_key(cash.currency)] = derived_balance
            base = derived_balance * rate if rate is not None else None
            if carried and self._business_days_between(cash.as_of, snapshot_date) > CASH_CARRY_FORWARD_MAX_BUSINESS_DAYS:
                carried = False
                cash_stale_forward.append(
                    {"cash_currency": cash.currency, "valuation_date": cash.as_of.isoformat()}
                )
            if carried and not any(
                entry["cash_currency"] == cash.currency
                for entry in cash_reconciled_from_ledger
            ):
                cash_carried_forward.append(
                    {"cash_currency": cash.currency, "valuation_date": cash.as_of.isoformat()}
                )
            if base is None or (cash.as_of != snapshot_date and not carried):
                missing_pricing.append(
                    {
                        "cash_currency": cash.currency,
                        "valuation_date": cash.as_of.isoformat(),
                    }
                )
            else:
                cash_value += base
            cash_values.append((cash, rate, base))

        total_value = positions_value + cash_value
        previous = db.scalar(
            select(PortfolioDailySnapshot)
            .where(
                PortfolioDailySnapshot.portfolio_id == portfolio.id,
                PortfolioDailySnapshot.snapshot_date < snapshot_date,
            )
            .order_by(desc(PortfolioDailySnapshot.snapshot_date))
            .limit(1)
        )
        net_flow, ambiguous_flows = self._external_flows(
            db,
            portfolio_id=portfolio.id,
            as_of=snapshot_date,
            base_currency=portfolio.base_currency,
            after=previous.snapshot_date if previous else None,
        )
        # Una foto manual de caja puede cambiar el patrimonio sin ser una
        # aportación/retirada registrada. Si no hay NINGUNA operación en la
        # ventana, ese salto no es rentabilidad: se bloquea la TWR en vez de
        # publicar un +50 % falso. Con operaciones no se atribuye a ciegas.
        manual_cash_change = False
        # Lo mismo con la caja de CUALQUIER fuente (p. ej. ibkr_flex): un
        # deposito real que nunca se capturo como Transaction cambia la caja
        # sin operacion en la ventana, y sin cap de magnitud no se puede
        # distinguir flujo externo de P&L: retorno bloqueado, no publicado.
        unexplained_cash_delta = False
        unexplained_cash_delta_currencies: list[str] = []
        if previous is not None:
            previous_cash = {
                row.currency: row.balance_native
                for row in db.scalars(
                    select(CashDailySnapshot).where(
                        CashDailySnapshot.portfolio_snapshot_id == previous.id
                    )
                )
                if row.balance_native is not None
            }
            has_window_transactions = db.scalar(
                select(Transaction.id)
                .where(
                    Transaction.portfolio_id == portfolio.id,
                    Transaction.trade_date > previous.snapshot_date,
                    Transaction.trade_date <= snapshot_date,
                    *tenant_filters(db, Transaction),
                )
                .limit(1)
            ) is not None
            manual_cash_change = not has_window_transactions and any(
                cash.source == "manual"
                and (
                    cash.currency not in previous_cash
                    or abs(
                        reconciled_cash.get(currency_key(cash.currency), cash.balance)
                        - previous_cash[cash.currency]
                    ) > Decimal("0.005")
                )
                for cash in cash_rows
            )
            # Una divisa de caja que DESAPARECE entre fotos (la anterior tenia
            # EUR 1000 y hoy no hay fila) es el espejo del deposito fantasma:
            # publicaria la caida como perdida de cartera. Tambien bloquea.
            current_currencies = {cash.currency for cash in cash_rows}
            disappeared_cash_currencies = {
                currency
                for currency, balance in previous_cash.items()
                if currency not in current_currencies and abs(balance) > Decimal("0.005")
            }
            unexplained_cash_delta_currencies = sorted(
                {
                    cash.currency
                    for cash in cash_rows
                    if cash.currency not in previous_cash
                    or abs(
                        reconciled_cash.get(currency_key(cash.currency), cash.balance)
                        - previous_cash[cash.currency]
                    ) > Decimal("0.005")
                }
                | disappeared_cash_currencies
            )
            unexplained_cash_delta = (
                not has_window_transactions and bool(unexplained_cash_delta_currencies)
            )
        observations = len(position_values) + len(cash_values)
        pricing_coverage = Decimal(observations - len(missing_pricing)) / Decimal(
            observations or 1
        )
        daily_return: Decimal | None = None
        cumulative_twr: Decimal | None = None
        interval_days = (snapshot_date - previous.snapshot_date).days if previous else None
        intermediate_flows = 0
        if previous is not None and interval_days and interval_days > 1:
            # Flujos en dias sin foto: sin valoracion en ese punto no se puede
            # enlazar sub-periodos; se bloquea el retorno en vez de aproximarlo.
            intermediate_flows = len(
                db.scalars(
                    select(Transaction.id).where(
                        Transaction.portfolio_id == portfolio.id,
                        Transaction.trade_date > previous.snapshot_date,
                        Transaction.trade_date < snapshot_date,
                        Transaction.action.in_(["deposit", "withdrawal", "cash_misc"]),
                        *tenant_filters(db, Transaction),
                    )
                ).all()
            )
        previous_is_base = False
        if previous is not None and previous.cumulative_twr is None:
            # Solo la primera foto de la serie es una base genuina; si hay fotos
            # anteriores y falta el acumulado, la serie esta rota y no se reinicia.
            # Excepcion declarada: la primera foto real tras una serie
            # reconstruida solo-posiciones (twr_rebuild) es base nueva, porque
            # encadenarla mezclaria posiciones+caja con solo-posiciones.
            previous_is_base = bool((previous.metadata_ or {}).get("twr_base_after_scope_change")) or (
                db.scalar(
                    select(PortfolioDailySnapshot.id)
                    .where(
                        PortfolioDailySnapshot.portfolio_id == portfolio.id,
                        PortfolioDailySnapshot.snapshot_date < previous.snapshot_date,
                        *tenant_filters(db, PortfolioDailySnapshot),
                    )
                    .limit(1)
                )
                is None
            )
        if previous is not None and not previous_is_base:
            previous_is_base = self._restart_base(db, portfolio.id, previous)
        previous_positions_only = previous is not None and bool(
            (previous.metadata_ or {}).get("positions_only")
        )
        if (
            previous
            and not previous_positions_only
            and previous.total_value_base > 0
            and previous.pricing_coverage == Decimal("1")
            and previous.base_currency == portfolio.base_currency
            and pricing_coverage == Decimal("1")
            and not ambiguous_flows
            and not intermediate_flows
            and not manual_cash_change
            and not unexplained_cash_delta
            and (previous.cumulative_twr is not None or previous_is_base)
        ):
            daily_return = (
                total_value - net_flow
            ) / previous.total_value_base - Decimal("1")
            prior_cumulative = previous.cumulative_twr or Decimal("0")
            cumulative_twr = (
                (Decimal("1") + prior_cumulative) * (Decimal("1") + daily_return)
                - Decimal("1")
            )

        snapshot.base_currency = portfolio.base_currency
        snapshot.positions_value_base = positions_value
        snapshot.cash_value_base = cash_value
        snapshot.total_value_base = total_value
        snapshot.net_external_flow_base = net_flow
        snapshot.daily_return = daily_return
        snapshot.cumulative_twr = cumulative_twr
        snapshot.pricing_coverage = pricing_coverage
        snapshot.source = source
        snapshot.metadata_ = {
            "missing_pricing": missing_pricing,
            "cash_carried_forward": cash_carried_forward,
            "cash_stale_forward": cash_stale_forward,
            "cash_reconciled_from_ledger": cash_reconciled_from_ledger,
            "cash_reconciliation_blockers": cash_reconciliation_blockers,
            "positions_carried_forward": positions_carried_forward,
            "positions_stale_forward": positions_stale_forward,
            "ambiguous_external_flows": ambiguous_flows,
            "manual_cash_change": manual_cash_change,
            "unexplained_cash_delta": unexplained_cash_delta,
            "unexplained_cash_delta_currencies": unexplained_cash_delta_currencies,
            "flow_timing": "end_of_day",
            "interval_days": interval_days,
            "unvalued_intermediate_flows": intermediate_flows,
            "twr_blocked_by_gap_flows": bool(intermediate_flows),
            "twr_blocked_by_scope_change": bool(previous_positions_only),
            "twr_base_after_scope_change": bool(previous_positions_only),
            "flow_window": "after_previous_snapshot_through_as_of",
            "flow_fx_policy": "rate_at_as_of",
            "position_as_of_dates": sorted(
                {position.as_of.isoformat() for position, _, _ in position_values}
            ),
        }
        db.flush()

        # Auditoria A: con caja neta negativa (margen) el NAV es menor que las
        # posiciones y base/NAV daba pesos de 133 %. Igual que el panel de
        # riesgo (portfolio_risk.weight_basis="gross_equity"), con margen el
        # peso se calcula sobre la exposicion bruta de las posiciones valoradas;
        # la caja/margen queda aparte con su signo en cash_value_base.
        gross_positions = sum(
            (abs(base) for _, _, base in position_values if base is not None),
            Decimal("0"),
        )
        gross_basis = cash_value < 0 and gross_positions > 0
        weight_denominator = gross_positions if gross_basis else total_value
        snapshot.metadata_ = {
            **(snapshot.metadata_ or {}),
            "weight_basis": "gross_positions" if gross_basis else "total_with_cash",
        }
        for position, rate, base in position_values:
            db.add(
                PositionDailySnapshot(
                    portfolio_snapshot_id=snapshot.id,
                    portfolio_id=portfolio.id,
                    company_id=position.company_id,
                    snapshot_date=snapshot_date,
                    quantity=position.quantity,
                    market_price_native=position.market_price,
                    currency=position.currency,
                    fx_rate=rate,
                    market_value_native=position.quantity * position.market_price,
                    market_value_base=base,
                    weight=(base / weight_denominator if base is not None and weight_denominator else None),
                    source=source,
                )
            )
        for cash, rate, base in cash_values:
            db.add(
                CashDailySnapshot(
                    portfolio_snapshot_id=snapshot.id,
                    portfolio_id=portfolio.id,
                    snapshot_date=snapshot_date,
                    currency=cash.currency,
                    balance_native=reconciled_cash.get(currency_key(cash.currency), cash.balance),
                    fx_rate=rate,
                    balance_base=base,
                    source=source,
                )
            )
        db.flush()
        # A new historical snapshot changes the next snapshot's predecessor
        # just as a recapture changes its value. Relink both cases, using only
        # saved valuations (never today's balances for a later historical day).
        self._relink_following(db, portfolio.id, snapshot_date)
        return snapshot

    @staticmethod
    def _restart_base(db: Session, portfolio_id: int, previous: PortfolioDailySnapshot) -> bool:
        """``previous`` abre un tramo nuevo tras un tramo no valorable.

        La foto esta completa pero sin acumulado porque la suya anterior no se
        podia valorar (cobertura < 1 o valor <= 0). Sirve de base del tramo
        nuevo; NO se une con el tramo roto (no hay retorno entre ambos).
        """
        if (
            previous.cumulative_twr is not None
            or previous.pricing_coverage != Decimal("1")
            or previous.total_value_base <= 0
        ):
            return False
        before = db.scalar(
            select(PortfolioDailySnapshot)
            .where(
                PortfolioDailySnapshot.portfolio_id == portfolio_id,
                PortfolioDailySnapshot.snapshot_date < previous.snapshot_date,
                *tenant_filters(db, PortfolioDailySnapshot),
            )
            .order_by(desc(PortfolioDailySnapshot.snapshot_date))
            .limit(1)
        )
        return before is not None and (
            before.pricing_coverage != Decimal("1") or before.total_value_base <= 0
        )


    def _relink_following(self, db: Session, portfolio_id: int, after: date) -> None:
        following = list(
            db.scalars(
                select(PortfolioDailySnapshot)
                .where(
                    PortfolioDailySnapshot.portfolio_id == portfolio_id,
                    PortfolioDailySnapshot.snapshot_date >= after,
                )
                .order_by(PortfolioDailySnapshot.snapshot_date)
            ).all()
        )
        for previous, current in zip(following, following[1:], strict=False):
            meta = current.metadata_ or {}
            if meta.get("positions_only") or current.source == "twr_rebuild":
                # Foto reconstruida (twr_rebuild), solo-posiciones o con
                # contabilidad completa: su cadena la calcula la herramienta
                # desde el libro y los cierres, con su propio contrato de
                # flujos (externos descontados, internos en el NAV); no tiene
                # el contrato de ventana de capture() y relinkearla aquí la
                # borraría entera. Una foto REAL posterior a una reconstruida
                # completa sí encadena (mismo alcance NAV+caja); tras una
                # solo-posiciones queda base nueva, como siempre.
                continue
            # Misma regla que capture() (#2890): un día real tras una foto
            # solo-posiciones no encadena y queda como base nueva declarada.
            previous_positions_only = bool((previous.metadata_ or {}).get("positions_only"))
            if bool(meta.get("twr_base_after_scope_change")) != previous_positions_only:
                meta = {
                    **meta,
                    "twr_blocked_by_scope_change": previous_positions_only,
                    "twr_base_after_scope_change": previous_positions_only,
                }
                current.metadata_ = meta
            previous_is_base = bool(
                (previous.metadata_ or {}).get("twr_base_after_scope_change")
            ) or previous.cumulative_twr is None and (
                db.scalar(
                    select(PortfolioDailySnapshot.id)
                    .where(
                        PortfolioDailySnapshot.portfolio_id == portfolio_id,
                        PortfolioDailySnapshot.snapshot_date < previous.snapshot_date,
                        *tenant_filters(db, PortfolioDailySnapshot),
                    )
                    .limit(1)
                )
                is None
            ) or self._restart_base(db, portfolio_id, previous)
            # Only snapshots with an explicit interval-flow contract may
            # have their window recomputed. A legacy snapshot without that
            # evidence never proves zero flow and stays unlinked.
            intermediate = meta.get("unvalued_intermediate_flows")
            window_proven = (
                meta.get("flow_window") == "after_previous_snapshot_through_as_of"
                and isinstance(intermediate, int)
                and not isinstance(intermediate, bool)
                and intermediate >= 0
                and "ambiguous_external_flows" in meta
            )
            if window_proven:
                # A backfill narrows (previous, current]. Reusing the old
                # net flow would subtract a deposit twice, or keep a resolved
                # gap blocked. Recompute the flow window, not the valuation.
                net_flow, ambiguous = self._external_flows(
                    db, portfolio_id=portfolio_id, as_of=current.snapshot_date,
                    base_currency=current.base_currency,
                    after=previous.snapshot_date,
                )
                interval_days = (current.snapshot_date - previous.snapshot_date).days
                # Agregación en SQL (P12): contar en la BD, no hidratar
                # todos los ids del intervalo para hacer len() en Python.
                intermediate = (db.scalar(select(func.count(Transaction.id)).where(
                    Transaction.portfolio_id == portfolio_id,
                    Transaction.trade_date > previous.snapshot_date,
                    Transaction.trade_date < current.snapshot_date,
                    Transaction.action.in_(["deposit", "withdrawal", "cash_misc"]),
                    *tenant_filters(db, Transaction),
                )) or 0) if interval_days > 1 else 0
                current.net_external_flow_base = net_flow
                meta = {
                    **meta,
                    "ambiguous_external_flows": ambiguous,
                    "interval_days": interval_days,
                    "unvalued_intermediate_flows": intermediate,
                    "twr_blocked_by_gap_flows": bool(intermediate),
                }
                current.metadata_ = meta
            linkable = (
                window_proven
                and intermediate == 0
                and not previous_positions_only
                and previous.total_value_base > 0
                and previous.pricing_coverage == Decimal("1")
                and previous.base_currency == current.base_currency
                and current.pricing_coverage == Decimal("1")
                and not meta.get("ambiguous_external_flows")
                and not meta.get("manual_cash_change")
                and not meta.get("unexplained_cash_delta")
                and (previous.cumulative_twr is not None or previous_is_base)
            )
            if linkable:
                net_flow = current.net_external_flow_base or Decimal("0")
                daily = (current.total_value_base - net_flow) / previous.total_value_base - Decimal("1")
                prior = previous.cumulative_twr or Decimal("0")
                current.daily_return = daily
                current.cumulative_twr = (Decimal("1") + prior) * (Decimal("1") + daily) - Decimal("1")
            else:
                current.daily_return = None
                current.cumulative_twr = None
        db.flush()

    def count_history(
        self,
        db: Session,
        *,
        start: date | None = None,
    ) -> int:
        """Count total snapshots matching the filter."""
        portfolio = self.fx.portfolio(db)
        if portfolio is None:
            return 0
        statement = select(func.count()).select_from(PortfolioDailySnapshot).where(
            PortfolioDailySnapshot.portfolio_id == portfolio.id
        )
        if start:
            statement = statement.where(PortfolioDailySnapshot.snapshot_date >= start)
        return db.scalar(statement) or 0

    def history(
        self,
        db: Session,
        *,
        start: date | None = None,
        page: int = 1,
        page_size: int | None = 20,
        offset: int | None = None,
    ) -> list[PortfolioDailySnapshot]:
        """Historial ascendente; ``page_size=None`` devuelve la ventana entera.

        El endpoint pagina (20 por defecto). Los consumidores internos que
        calculan rentabilidad (portfolio_intelligence_service) necesitan TODA
        la ventana: con el default recibian las 20 sesiones mas antiguas y un
        TWR de un mes se publicaba como el de la ventana completa.
        """
        portfolio = self.fx.portfolio(db)
        if portfolio is None:
            return []
        statement = select(PortfolioDailySnapshot).where(
            PortfolioDailySnapshot.portfolio_id == portfolio.id
        )
        if start:
            statement = statement.where(PortfolioDailySnapshot.snapshot_date >= start)
        statement = statement.order_by(PortfolioDailySnapshot.snapshot_date)
        if page_size is not None:
            # offset explicito (contrato limit/offset) gana a la pagina
            # derivada: la division entera pierde desplazamientos no
            # multiplos de limit.
            if offset is None:
                offset = (page - 1) * page_size
            statement = statement.limit(page_size).offset(offset)
        return list(db.scalars(statement).all())

    def _external_flows(
        self,
        db: Session,
        *,
        portfolio_id: int,
        as_of: date,
        base_currency: str,
        after: date | None = None,
    ) -> tuple[Decimal, list[int]]:
        conditions = [
            Transaction.portfolio_id == portfolio_id,
            Transaction.trade_date <= as_of,
            Transaction.action.in_(["deposit", "withdrawal", "cash_misc"]),
        ]
        # Ventana (anterior, as_of]: si falta una foto intermedia, todos los
        # flujos del intervalo se descuentan, no solo los del dia actual.
        conditions.append(
            Transaction.trade_date > after if after is not None else Transaction.trade_date == as_of
        )
        transactions = db.scalars(select(Transaction).where(*conditions)).all()
        total = Decimal("0")
        ambiguous: list[int] = []
        # Lote FX: 1 query para todos los flujos (anti N+1), pero cada flujo
        # se convierte con el tipo de SU fecha (ventana unica), no con el de
        # la foto: un deposito de hace un mes no vale el EUR/USD de hoy.
        flow_table = self.fx.fx_table(
            db,
            currencies={transaction.currency for transaction in transactions if transaction.currency},
            base_currency=base_currency,
            as_of_max=as_of,
        )
        for transaction in transactions:
            if transaction.action == "cash_misc":
                ambiguous.append(transaction.id)
                continue
            rate = PortfolioFXService.rate_from_table(
                flow_table,
                quote_currency=transaction.currency,
                base_currency=base_currency,
                as_of=transaction.trade_date,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                ambiguous.append(transaction.id)
                continue
            amount = transaction.quantity * transaction.price * rate
            # El import IBKR guarda la retirada con importe NEGATIVO y la manual
            # con importe positivo: una retirada resta siempre, sea cual sea el
            # signo guardado (antes la importada sumaba y falseaba el TWR).
            total += amount if transaction.action == "deposit" else -abs(amount)
        return total, ambiguous
