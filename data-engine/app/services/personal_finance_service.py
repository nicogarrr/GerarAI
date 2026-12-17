"""Finanzas personales: saldo fuera del bróker, ingresos/gastos y colchón.

Tres datos que no se mezclan con la cartera:

- El saldo fuera del bróker declarado por el usuario (``settings``) no es
  la caja del bróker ni patrimonio manual; de él sale el colchón objetivo
  (gastos esenciales mensuales x meses) y lo disponible para invertir
  (saldo por encima del colchón).
- Ingresos y gastos declarados (``entries``) alimentan resumen, serie
  mensual y Sankey del periodo pedido.
- Las aportaciones/retiradas del plan cuentan como flujo hacia/desde el
  bróker: el ahorro del periodo es ingresos menos gastos, y el resto es
  ese ahorro menos las aportaciones netas. La inversión no se cuenta dos
  veces: comprar valores dentro del bróker no es un gasto personal.

Divisas: el resumen va en la divisa de ``settings`` (o la base de la
cartera si aún no hay settings). Cada importe en otra divisa se convierte
con el FX fechado en su fecha y fresco (misma ventana que el plan); sin
tipo, el total afectado queda ``None`` en vez de sumarse a la par.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import PersonalFinanceEntry, PersonalFinanceSettings, PlanContribution
from app.services.finance_snapshot import invalidate_finance_snapshot
from app.services.investment_plan_service import InvestmentPlanService
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService

_CENT = Decimal("0.01")
_ZERO = Decimal("0")


def _money(value: Decimal | None) -> float | None:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP)) if value is not None else None


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


class PersonalFinanceService:
    def __init__(self) -> None:
        self.fx = PortfolioFXService()
        self.plan = InvestmentPlanService()

    # -- settings ---------------------------------------------------------

    def get_settings(self, db: Session) -> PersonalFinanceSettings | None:
        return db.scalar(
            select(PersonalFinanceSettings)
            .where(*tenant_filters(db, PersonalFinanceSettings))
            .order_by(PersonalFinanceSettings.id)
            .limit(1)
        )

    def upsert_settings(
        self,
        db: Session,
        *,
        outside_broker_balance: Decimal,
        currency: str,
        balance_date: date,
        essential_monthly: Decimal,
        cushion_months: int,
        pending_reviewed: bool = False,
    ) -> PersonalFinanceSettings:
        outside_broker_balance = _cents(outside_broker_balance)
        essential_monthly = _cents(essential_monthly)
        if outside_broker_balance < 0:
            raise ValueError("El saldo fuera del bróker no puede ser negativo.")
        if essential_monthly < 0:
            raise ValueError("Los gastos esenciales mensuales no pueden ser negativos.")
        if not 0 <= cushion_months <= 24:
            raise ValueError("Los meses de colchón deben estar entre 0 y 24.")
        today = local_today()
        if pending_reviewed and balance_date != today:
            raise ValueError("Confirma los gastos pendientes con el saldo de hoy.")
        if balance_date > today:
            raise ValueError("La fecha del saldo no puede ser futura.")
        values = {
            "outside_broker_balance": outside_broker_balance,
            "currency": currency.upper(),
            "balance_date": balance_date,
            "essential_monthly": essential_monthly,
            "cushion_months": cushion_months,
            "pending_reviewed": pending_reviewed,
        }
        tenant_id = session_tenant_id(db)
        dialect = db.bind.dialect.name if db.bind is not None else ""
        if tenant_id is not None and dialect in ("postgresql", "sqlite"):
            # Upsert atómico sobre UNIQUE(tenant_id): dos PUT simultáneos del
            # mismo tenant se serializan en la BD, sin 500 por el constraint.
            insert = pg_insert if dialect == "postgresql" else sqlite_insert
            now = datetime.now(UTC)
            stmt = insert(PersonalFinanceSettings).values(
                tenant_id=tenant_id, created_at=now, updated_at=now, **values
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[PersonalFinanceSettings.tenant_id],
                set_={**values, "updated_at": now},
            )
            db.execute(stmt)
            db.commit()
            settings = self.get_settings(db)
            assert settings is not None  # recién upsertado en esta sesión
            db.refresh(settings)
            return settings
        # Sin tenant (dev/test legacy): UNIQUE no arbitra NULLs; get-or-create
        # con reintento si otro escritor ganó la carrera.
        settings = self.get_settings(db)
        if settings is None:
            settings = PersonalFinanceSettings(**values)
            db.add(settings)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                settings = self.get_settings(db)
                if settings is None:
                    raise
                for key, value in values.items():
                    setattr(settings, key, value)
                db.commit()
        else:
            for key, value in values.items():
                setattr(settings, key, value)
            db.commit()
        db.refresh(settings)
        return settings

    # -- entries ----------------------------------------------------------

    def create_entry(
        self,
        db: Session,
        *,
        kind: str,
        category: str,
        essential: bool,
        amount: Decimal,
        currency: str | None,
        date_: date,
        note: str,
        pending: bool = False,
    ) -> PersonalFinanceEntry:
        if currency is None:
            settings = self.get_settings(db)
            currency = settings.currency if settings else "EUR"
        entry = PersonalFinanceEntry(
            kind=kind,
            category=category.strip(),
            essential=essential,
            amount=_cents(amount),
            currency=currency.upper(),
            date=date_,
            note=note,
            pending=pending,
        )
        self._validate_entry(entry)
        db.add(entry)
        invalidate_finance_snapshot(db)
        db.commit()
        db.refresh(entry)
        return entry

    def update_entry(self, db: Session, entry_id: int, fields: dict) -> PersonalFinanceEntry | None:
        entry = self._get_entry(db, entry_id)
        if entry is None:
            return None
        for key, value in fields.items():
            if key == "amount":
                value = _cents(value)
            elif key == "currency":
                value = value.upper()
            elif key == "category":
                value = value.strip()
            setattr(entry, key, value)
        self._validate_entry(entry)
        invalidate_finance_snapshot(db)
        db.commit()
        db.refresh(entry)
        return entry

    def delete_entry(self, db: Session, entry_id: int) -> bool:
        entry = self._get_entry(db, entry_id)
        if entry is None:
            return False
        db.delete(entry)
        invalidate_finance_snapshot(db)
        db.commit()
        return True

    def _get_entry(self, db: Session, entry_id: int) -> PersonalFinanceEntry | None:
        # Select con filtro de tenant, no db.get: la carga por clave
        # primaria no pasa por el criteria de tenant.
        return db.scalar(
            select(PersonalFinanceEntry).where(
                PersonalFinanceEntry.id == entry_id,
                *tenant_filters(db, PersonalFinanceEntry),
            )
        )

    @staticmethod
    def _validate_entry(entry: PersonalFinanceEntry) -> None:
        if entry.kind not in ("income", "expense"):
            raise ValueError("El tipo debe ser ingreso o gasto.")
        if not entry.category:
            raise ValueError("La categoría no puede estar vacía.")
        if entry.kind == "income" and entry.essential:
            raise ValueError("Un ingreso no puede marcarse como gasto esencial.")
        if entry.amount <= 0:
            raise ValueError("El importe debe ser positivo con precisión de céntimos.")
        if entry.pending and entry.kind != "expense":
            raise ValueError("Solo los gastos pueden registrarse como pendientes.")
        if not entry.pending and entry.date > local_today():
            raise ValueError("Solo un gasto pendiente puede tener una fecha futura.")

    # -- overview ---------------------------------------------------------

    def overview(
        self,
        db: Session,
        *,
        date_from: date,
        date_to: date,
        today: date | None = None,
    ) -> dict:
        today = today or local_today()
        settings = self.get_settings(db)
        currency = settings.currency.upper() if settings else self.fx.base_currency(db)

        week_end = today + timedelta(days=6 - today.weekday())
        month_end = today.replace(day=monthrange(today.year, today.month)[1])
        # El rango del historial no cambia las obligaciones que cubre el margen.
        # Incluye los pendientes relevantes aunque el rango elegido acabe ayer.
        entries = list(
            db.scalars(
                select(PersonalFinanceEntry)
                .where(
                    or_(
                        PersonalFinanceEntry.date.between(date_from, date_to),
                        and_(
                            PersonalFinanceEntry.pending.is_(True),
                            PersonalFinanceEntry.date <= max(week_end, month_end),
                        ),
                    ),
                    *tenant_filters(db, PersonalFinanceEntry),
                )
                .order_by(PersonalFinanceEntry.date, PersonalFinanceEntry.id)
            )
        )
        plan = self.plan.get_plan(db)
        movements = (
            list(
                db.scalars(
                    select(PlanContribution)
                    .where(
                        PlanContribution.plan_id == plan.id,
                        PlanContribution.date >= date_from,
                        PlanContribution.date <= date_to,
                        *tenant_filters(db, PlanContribution),
                    )
                    .order_by(PlanContribution.date, PlanContribution.id)
                )
            )
            if plan is not None
            else []
        )

        # Cubos del resumen y de cada mes: None = algún importe sin FX, el
        # total no se inventa sumándolo a la par.
        buckets: dict[str, dict[str, Decimal | None]] = {}

        def bucket(key: str) -> dict[str, Decimal | None]:
            return buckets.setdefault(
                key,
                {
                    "income": _ZERO,
                    "essential": _ZERO,
                    "nonessential": _ZERO,
                    "contributions": _ZERO,
                    "withdrawals": _ZERO,
                },
            )

        def add(key: str, field: str, converted: Decimal | None) -> None:
            current = bucket(key)[field]
            bucket(key)[field] = None if current is None or converted is None else current + converted

        for entry in entries:
            if entry.pending or entry.date > today:
                continue
            converted = self._convert(
                db,
                amount=entry.amount,
                from_currency=entry.currency.upper(),
                to_currency=currency,
                as_of=entry.date,
            )
            field = "income" if entry.kind == "income" else "essential" if entry.essential else "nonessential"
            add("summary", field, converted)
            add(entry.date.strftime("%Y-%m"), field, converted)
        for movement in movements:
            if movement.date > today:
                continue
            converted = self._convert(
                db,
                amount=movement.amount,
                from_currency=(movement.currency or "").upper(),
                to_currency=currency,
                as_of=movement.date,
            )
            field = "withdrawals" if movement.kind == "withdrawal" else "contributions"
            add("summary", field, converted)
            add(movement.date.strftime("%Y-%m"), field, converted)

        total = bucket("summary")
        income = total["income"]
        essential = total["essential"]
        nonessential = total["nonessential"]
        expenses = essential + nonessential if essential is not None and nonessential is not None else None
        savings = income - expenses if income is not None and expenses is not None else None
        contributions = total["contributions"]
        withdrawals = total["withdrawals"]
        net_contributions = (
            contributions - withdrawals if contributions is not None and withdrawals is not None else None
        )
        remainder = (
            savings - net_contributions if savings is not None and net_contributions is not None else None
        )

        cushion_target = (
            settings.essential_monthly * settings.cushion_months if settings is not None else None
        )
        ready = bool(settings and settings.balance_date == today and settings.pending_reviewed)

        def horizon(end: date) -> tuple[dict, Decimal | None]:
            due = [
                entry for entry in entries if entry.pending and entry.kind == "expense" and entry.date <= end
            ]
            # Un vencimiento de otra divisa no puede valorarse a la par ni con
            # un cambio especulativo. Solo invalida el horizonte que lo incluye.
            comparable = bool(settings) and all(entry.currency.upper() == currency for entry in due)
            owed = sum((entry.amount for entry in due), _ZERO) if comparable else None
            available = (
                max(_ZERO, settings.outside_broker_balance - cushion_target - owed)
                if ready and settings is not None and cushion_target is not None and owed is not None
                else None
            )
            return {
                "end": end.isoformat(),
                "pending_expenses": _money(owed),
                "available": _money(available),
            }, available

        week_capacity, _ = horizon(week_end)
        month_capacity, available = horizon(month_end)
        # Alias anterior conservador: nunca vuelve a mostrar saldo obsoleto o
        # dinero reservado para un vencimiento del mes.
        pending = self.plan.current_period_pending(db, target_currency=currency, today=today)
        if pending is not None and pending == 0:
            shortfall: Decimal | None = _ZERO
        elif pending is not None and available is not None:
            shortfall = max(_ZERO, pending - available)
        else:
            shortfall = None

        monthly = []
        for month in _months_between(date_from, date_to):
            row = bucket(month)
            m_income, m_essential, m_nonessential = (
                row["income"],
                row["essential"],
                row["nonessential"],
            )
            m_expenses = (
                m_essential + m_nonessential
                if m_essential is not None and m_nonessential is not None
                else None
            )
            m_savings = m_income - m_expenses if m_income is not None and m_expenses is not None else None
            m_contributions, m_withdrawals = row["contributions"], row["withdrawals"]
            m_net = (
                m_savings - (m_contributions - m_withdrawals)
                if m_savings is not None and m_contributions is not None and m_withdrawals is not None
                else None
            )
            monthly.append(
                {
                    "month": month,
                    "income": _money(m_income),
                    "expenses": _money(m_expenses),
                    "essential_expenses": _money(m_essential),
                    "nonessential_expenses": _money(m_nonessential),
                    "savings": _money(m_savings),
                    "contributions": _money(m_contributions),
                    "withdrawals": _money(m_withdrawals),
                    "net": _money(m_net),
                }
            )

        return {
            "settings": _settings_payload(settings) if settings else None,
            "summary": {
                "income": _money(income),
                "expenses": _money(expenses),
                "essential_expenses": _money(essential),
                "nonessential_expenses": _money(nonessential),
                "savings": _money(savings),
                "cushion_target": _money(cushion_target),
                "available_to_invest": month_capacity["available"],
                "capacity": {
                    "today": today.isoformat(),
                    "reviewed": ready,
                    "week": week_capacity,
                    "month": month_capacity,
                },
                "plan_pending_current_period": _money(pending),
                "shortfall": _money(shortfall),
                "contributions": _money(contributions),
                "withdrawals": _money(withdrawals),
                "net_contributions": _money(net_contributions),
                "remainder": _money(remainder),
                "currency": currency,
            },
            "monthly": monthly,
            "sankey": _sankey(
                income=income,
                essential=essential,
                nonessential=nonessential,
                net_contributions=net_contributions,
                remainder=remainder,
                cushion_gap=(
                    max(_ZERO, cushion_target - settings.outside_broker_balance)
                    if settings is not None and cushion_target is not None
                    else None
                ),
            ),
            "entries": [_entry_payload(entry) for entry in entries],
        }

    def _convert(
        self,
        db: Session,
        *,
        amount: Decimal,
        from_currency: str,
        to_currency: str,
        as_of: date,
    ) -> Decimal | None:
        if from_currency == to_currency:
            return amount
        rate = self.fx.rate(
            db,
            quote_currency=from_currency,
            base_currency=to_currency,
            as_of=as_of,
            max_age_days=MAX_FX_AGE_DAYS,
        )
        return amount * rate if rate is not None else None


def _settings_payload(settings: PersonalFinanceSettings) -> dict:
    return {
        "outside_broker_balance": _money(settings.outside_broker_balance),
        "currency": settings.currency.upper(),
        "balance_date": settings.balance_date.isoformat(),
        "essential_monthly": _money(settings.essential_monthly),
        "cushion_months": settings.cushion_months,
        "pending_reviewed": settings.pending_reviewed,
    }


def settings_payload(settings: PersonalFinanceSettings) -> dict:
    return _settings_payload(settings)


def _entry_payload(entry: PersonalFinanceEntry) -> dict:
    return {
        "id": entry.id,
        "kind": entry.kind,
        "category": entry.category,
        "essential": bool(entry.essential),
        "pending": bool(entry.pending),
        "amount": _money(entry.amount),
        "currency": entry.currency.upper(),
        "date": entry.date.isoformat(),
        "note": entry.note or "",
    }


def entry_payload(entry: PersonalFinanceEntry) -> dict:
    return _entry_payload(entry)


def _months_between(date_from: date, date_to: date) -> list[str]:
    months = []
    year, month = date_from.year, date_from.month
    while (year, month) <= (date_to.year, date_to.month):
        months.append(f"{year:04d}-{month:02d}")
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return months


def _sankey(
    *,
    income: Decimal | None,
    essential: Decimal | None,
    nonessential: Decimal | None,
    net_contributions: Decimal | None,
    remainder: Decimal | None,
    cushion_gap: Decimal | None,
) -> dict:
    """Flujo del periodo sin doble conteo.

    Los ingresos se reparten entre gastos esenciales, no esenciales,
    aportaciones netas al bróker y el ahorro retenido fuera. El retenido
    se parte en colchón (hasta cubrir el hueco de colchón que queda según
    el saldo declarado) y resto; sin settings no hay hueco conocido y todo
    el retenido es resto. Si las retiradas superan a las aportaciones, el
    neto entra como fuente «Retiradas del bróker». Si gastos y aportaciones
    superan a los ingresos (resto negativo), el exceso salió del saldo
    previo y entra como fuente «Del saldo previo»: sin ella los destinos
    sumaban más que las fuentes y los % del Sankey pasaban del 100 %.
    Con algún total sin FX
    no hay diagrama: un Sankey parcial parecería completo.
    """
    income_node = {"id": "income", "label": "Ingresos", "kind": "income"}
    if (
        income is None
        or essential is None
        or nonessential is None
        or net_contributions is None
        or remainder is None
    ):
        return {"nodes": [income_node], "links": []}
    retained = max(_ZERO, remainder)
    cushion_slice = min(retained, cushion_gap) if cushion_gap is not None else _ZERO
    destinations = [
        ("essential", "Gastos esenciales", "essential_expense", essential),
        ("nonessential", "Gastos no esenciales", "nonessential_expense", nonessential),
        ("cushion", "Colchón / ahorro", "cushion", cushion_slice),
        (
            "contributions",
            "Aportaciones netas",
            "contribution",
            max(_ZERO, net_contributions),
        ),
        ("remainder", "Resto", "remainder", retained - cushion_slice),
    ]
    nodes = [income_node]
    links = []
    if net_contributions < 0:
        nodes.append({"id": "withdrawals", "label": "Retiradas del bróker", "kind": "withdrawal"})
        links.append(
            {
                "source": "withdrawals",
                "target": "income",
                "value": _money(-net_contributions),
            }
        )
    if remainder < 0:
        nodes.append({"id": "deficit", "label": "Del saldo previo", "kind": "deficit"})
        links.append(
            {
                "source": "deficit",
                "target": "income",
                "value": _money(-remainder),
            }
        )
    for node_id, label, kind, value in destinations:
        if value <= 0:
            continue
        nodes.append({"id": node_id, "label": label, "kind": kind})
        links.append({"source": "income", "target": node_id, "value": _money(value)})
    return {"nodes": nodes, "links": links}
