"""Investment plan tracking and rebalancing drift analysis.

The plan records a monthly contribution target and target allocations by
sector / asset class / ticker with tolerance bands. Drift analysis compares
current market values against targets and returns concrete buy/sell
suggestions to stay inside the bands.
"""

from __future__ import annotations

import os
import unicodedata
from calendar import monthrange
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.core.tenancy import tenant_filters
from app.models import (
    CashBalance,
    Company,
    InvestmentPlan,
    PlanContribution,
    Position,
)
from app.services.external_contributions import ExternalMovement, external_movements
from app.services.finance_snapshot import invalidate_finance_snapshot
from app.services.portfolio_fx_service import (
    MAX_FX_AGE_DAYS,
    PortfolioFXService,
    checked_stored_position_fx,
    is_rate_fresh,
    needs_stored_position_fx_check,
)
from app.services.position_value import position_base_value


class ContributionConflict(ValueError):
    """An import key already identifies a different recorded contribution."""


DEFAULT_BAND = Decimal("5")  # ±5 puntos porcentuales, como el default de la API (plan.py)

# Omiso != None: un cliente viejo que OMITE la divisa no debe borrar la ya
# registrada al actualizar; un None EXPLICITO si la desregistra (queda como
# legacy «divisa no registrada»).
PLAN_CURRENCY_UNSET: Any = object()


def plan_currency_enforced() -> bool:
    """Capability «contrato de divisa del plan» (default OFF, solo dev).

    ON: la divisa de la cuota se registra y los totales previstos se
    convierten por cuota. OFF: contrato anterior (cuota == divisa base) SOLO
    donde es seguro: plan sin divisa registrada o con divisa == base. Un plan
    con divisa registrada distinta de la base NUNCA se reinterpreta como base:
    sus totales quedan null con expected_basis=blocked_contract_disabled. Las
    escrituras con divisa explicita se rechazan (409) en vez de ignorarse.
    """
    return os.getenv("PLAN_CURRENCY_ENFORCED") == "1"


#: Nombres que ve el usuario en la web (lib/labels.ts SECTORES y
#: plan.kind.cash) para los sectores y la caja, que aqui van en ingles. La
#: etiqueta de un objetivo es texto libre: «Tecnología» o «Caja» deben leer el
#: peso de «Technology» o «Cash», no un 0 % que sugiere comprar lo que ya hay.
_SECTOR_DISPLAY_ES = {
    "Technology": "Tecnología",
    "Information Technology": "Tecnología",
    "Healthcare": "Salud",
    "Health Care": "Salud",
    "Financial Services": "Servicios financieros",
    "Financials": "Servicios financieros",
    "Consumer Discretionary": "Consumo cíclico",
    "Consumer Cyclical": "Consumo cíclico",
    "Industrials": "Industriales",
    "Consumer Staples": "Consumo básico",
    "Energy": "Energía",
    "Utilities": "Servicios públicos",
    "Real Estate": "Inmobiliario",
    "Materials": "Materiales",
    "Communication Services": "Servicios de comunicación",
    "Media": "Medios",
    "Unknown": "Sin clasificar",
}
_ASSET_CLASS_ALIASES = {"Cash": ("Caja", "Efectivo", "Liquidez")}


def sector_label_es(label: str) -> str:
    """Sector como lo muestra la web (misma correspondencia que lib/labels.ts)."""
    return _SECTOR_DISPLAY_ES.get(label, label)


def _plain_label(value: str) -> str:
    """Etiqueta comparable: sin tildes, sin mayusculas ni espacios extra."""
    decomposed = unicodedata.normalize("NFKD", value)
    return " ".join(
        "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold().split()
    )


def _weight_for_display_label(
    current_weights: dict[str, float], kind: str, label: str
) -> float | None:
    """Peso de un objetivo de sector o clase de activo escrito como lo ve el usuario.

    Suma los sectores que casan (Technology e Information Technology son los
    dos «Tecnología»). None si ninguna etiqueta de la cartera casa.
    """
    wanted = _plain_label(label)
    total: float | None = None
    for key, weight in current_weights.items():
        if kind == "asset_class":
            if not key.startswith("asset_class:"):
                continue
            name = key.removeprefix("asset_class:")
            names = (name, *_ASSET_CLASS_ALIASES.get(name, ()))
        else:
            if ":" in key:
                continue
            name = key
            names = (name, _SECTOR_DISPLAY_ES.get(name, name))
        if any(_plain_label(candidate) == wanted for candidate in names):
            total = (total or 0.0) + weight
    return round(total, 2) if total is not None else None


class InvestmentPlanService:
    def __init__(self) -> None:
        self.fx = PortfolioFXService()

    def get_plan(self, db: Session) -> InvestmentPlan | None:
        return db.scalar(
            select(InvestmentPlan)
            .where(*tenant_filters(db, InvestmentPlan))
            .order_by(InvestmentPlan.created_at.asc())
            .limit(1)
        )

    def upsert_plan(
        self,
        db: Session,
        *,
        monthly_contribution: Decimal,
        start_date: date,
        horizon_years: int,
        target_allocations: list[dict],
        monthly_contribution_currency: Any = PLAN_CURRENCY_UNSET,
    ) -> InvestmentPlan:
        portfolio = self.fx.ensure_portfolio(db)
        plan = self.get_plan(db)
        from app.services.plan_proactivity import emit_plan_notice, plan_state
        previous_state = plan_state(plan)
        if plan is None:
            plan = InvestmentPlan(
                portfolio_id=portfolio.id,
                monthly_contribution=monthly_contribution,
                # Plan nuevo via cliente viejo (omiso) o null explicito:
                # NULL = «divisa no registrada», nunca se inventa una.
                monthly_contribution_currency=(
                    None
                    if monthly_contribution_currency is PLAN_CURRENCY_UNSET
                    else monthly_contribution_currency
                ),
                start_date=start_date,
                horizon_years=horizon_years,
                target_allocations=target_allocations,
                status="active",
            )
            db.add(plan)
        else:
            plan.monthly_contribution = monthly_contribution
            plan.start_date = start_date
            plan.horizon_years = horizon_years
            plan.target_allocations = target_allocations
            if monthly_contribution_currency is not PLAN_CURRENCY_UNSET:
                plan.monthly_contribution_currency = monthly_contribution_currency
            plan.status = "active"
        db.flush()
        emit_plan_notice(db, plan, changed=previous_state != plan_state(plan))
        db.commit()
        db.refresh(plan)
        return plan

    def add_contribution(
        self,
        db: Session,
        *,
        date_: date,
        amount: Decimal,
        currency: str = "EUR",
        external_id: str | None = None,
        note: str = "",
        kind: str = "contribution",
    ) -> PlanContribution:
        # Aportación o retirada: el importe es siempre positivo y el signo
        # lo pone kind (las filas anteriores a 0196 son aportaciones).
        if kind not in ("contribution", "withdrawal"):
            raise ValueError("El tipo de movimiento del plan debe ser aportación o retirada.")
        # Normalize before BOTH persistence and retry comparison. Letting the
        # DB/driver round a float first differs at half cents across backends.
        amount = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        # Una divisa en minusculas es la misma divisa: se guarda normalizada
        # para que el reintento con la misma referencia no sea un «conflicto».
        currency = (currency or "").strip().upper()
        if amount <= 0:
            raise ValueError("El importe del movimiento debe ser positivo con precisión de céntimos.")
        # Un movimiento futuro contaría hoy como dinero ya movido («En camino»
        # adelantado) y leería una tasa de cambio que aún no existe. Un día de
        # margen: el usuario en Madrid puede ir por delante del reloj del servidor.
        if date_ > date.today() + timedelta(days=1):
            raise ValueError("La fecha del movimiento no puede ser futura.")
        plan = self.get_plan(db)
        if plan is None:
            raise ValueError("Investment plan does not exist yet; create it first")
        # Una referencia vacía o en blanco no identifica nada: se guarda NULL
        # (el UNIQUE tenant/plan/external_id no choca con NULL). Antes se
        # guardaba "" y la segunda aportación manual sin referencia daba 500.
        external_id = (external_id or "").strip() or None
        if external_id:
            existing = db.scalar(
                select(PlanContribution).where(
                    PlanContribution.external_id == external_id,
                    PlanContribution.plan_id == plan.id,
                    *tenant_filters(db, PlanContribution),
                )
            )
            if existing is not None:
                # Compare at the stored monetary precision, but do not rewrite
                # historical rows or reinterpret currency units/case. Una
                # retirada con la misma referencia que una aportación es otro
                # movimiento, no un reintento.
                if (
                    existing.date != date_
                    or existing.amount != amount
                    or existing.currency != currency
                    or (existing.kind or "contribution") != kind
                ):
                    raise ContributionConflict(
                        "La referencia ya identifica otro movimiento con tipo, fecha, importe o divisa distintos."
                    )
                return existing
        contribution = PlanContribution(
            plan_id=plan.id,
            kind=kind,
            date=date_,
            amount=amount,
            currency=currency,
            external_id=external_id,
            note=note,
        )
        db.add(contribution)
        invalidate_finance_snapshot(db)
        db.commit()
        db.refresh(contribution)
        return contribution

    def list_contributions(
        self, db: Session, *, limit: int = 500
    ) -> list[ExternalMovement]:
        # Libro único (manual + extracto deduplicado): la lista que ve
        # el usuario es la misma que suman las métricas y el flujo.
        # Con tope se enseñan los más recientes, no los más antiguos:
        # antes, pasado el límite, el alta de hoy no aparecía en Plan
        # aunque sí contaba en los totales y en Cartera.
        movements = external_movements(db)
        return movements[-limit:] if limit > 0 else []

    def delete_contribution(self, db: Session, contribution_id: int) -> bool:
        # Select con filtro de tenant, no db.get: el criteria de tenant no
        # acota una carga por clave primaria y borrar por id ajeno sería
        # cruzar de tenant conociendo el id.
        contribution = db.scalar(
            select(PlanContribution).where(
                PlanContribution.id == contribution_id,
                *tenant_filters(db, PlanContribution),
            )
        )
        if contribution is None:
            return False
        db.delete(contribution)
        invalidate_finance_snapshot(db)
        db.commit()
        return True

    def plan_metrics(self, db: Session, *, today: date | None = None) -> dict:
        """Expected contributions vs actual, from plan start to today."""
        plan = self.get_plan(db)
        if plan is None:
            return {"plan_exists": False}
        # «Este mes» es el del usuario (Europe/Madrid), no el día UTC del servidor:
        # entre las 00:00 y las 02:00 del día 1 en Madrid la cuota nueva ya cuenta.
        today = today or local_today()
        # F369: sin tope silencioso de filas y con cada movimiento convertido a la
        # divisa base con el FX de su fecha; sin FX no se suma a la par. El
        # total real es NETO: las retiradas restan (0196), así que gap y
        # on_track miden lo que queda dentro del bróker frente a lo previsto.
        # Solo cuentan los movimientos de la ventana del plan [start_date, hoy]:
        # uno anterior al inicio (p. ej. tras mover start_date al editar el
        # plan) o fechado en el futuro no tapa cuotas previstas desde el
        # inicio ni anula el total por falta de FX.
        contributions = external_movements(
            db, date_from=plan.start_date, date_to=today
        )
        portfolio = self.fx.portfolio(db)
        base_currency = portfolio.base_currency.upper() if portfolio else None
        total_actual = Decimal("0")
        missing_fx: list[dict] = []
        for contribution in contributions:
            sign = Decimal("-1") if contribution.kind == "withdrawal" else Decimal("1")
            currency = contribution.currency
            if base_currency is not None and currency == base_currency:
                total_actual += sign * contribution.amount
                continue
            rate = (
                self.fx.rate(
                    db,
                    quote_currency=currency,
                    base_currency=base_currency,
                    as_of=contribution.date,
                    max_age_days=MAX_FX_AGE_DAYS,
                )
                if base_currency is not None
                else None
            )
            if rate is None:
                missing_fx.append(
                    {
                        "contribution_id": contribution.id,
                        "quote_currency": currency,
                        "base_currency": base_currency,
                        "as_of": contribution.date.isoformat(),
                    }
                )
                continue
            total_actual += sign * contribution.amount * rate
        complete = not missing_fx
        months_elapsed = self._months_between(plan.start_date, today)
        plan_currency = (plan.monthly_contribution_currency or "").upper() or None
        enforced = plan_currency_enforced()
        if enforced:
            expected, expected_partial, expected_missing_fx, expected_periods = (
                self._expected_base(
                    db,
                    plan=plan,
                    plan_currency=plan_currency,
                    base_currency=base_currency,
                    months_elapsed=months_elapsed,
                    today=today,
                )
            )
            expected_basis = "plan_currency" if plan_currency else "unknown_currency"
        elif plan_currency is not None and plan_currency != base_currency:
            # Capability OFF con divisa registrada distinta de la base: el
            # contrato anterior no puede representarla. Bloqueo honesto.
            expected, expected_partial, expected_missing_fx, expected_periods = (
                None, None, [], [],
            )
            expected_basis = "blocked_contract_disabled"
        else:
            # Contrato anterior, seguro aqui: sin divisa registrada o == base.
            legacy_total = plan.monthly_contribution * Decimal(
                self._due_periods(plan.start_date, today, months_elapsed)
            )
            expected, expected_partial = legacy_total, legacy_total
            expected_missing_fx, expected_periods = [], []
            expected_basis = "legacy_monthly_as_base"
        totals_known = expected is not None
        return {
            "plan_exists": True,
            "base_currency": base_currency,
            "monthly_contribution": float(plan.monthly_contribution),
            "monthly_contribution_currency": plan_currency,
            # False = plan legacy o dado de alta por API vieja: la divisa es
            # DESCONOCIDA y los totales quedan sin inventar hasta que el
            # usuario la fije conscientemente.
            "monthly_currency_recorded": plan_currency is not None,
            "currency_contract_enabled": enforced,
            "expected_basis": expected_basis,
            "start_date": plan.start_date.isoformat(),
            "horizon_years": plan.horizon_years,
            "months_elapsed": months_elapsed,
            "expected_contributions_base": float(expected) if totals_known else None,
            "expected_contributions_converted_base": (
                float(expected_partial) if expected_partial is not None else None
            ),
            "expected_missing_fx": expected_missing_fx,
            "expected_periods": expected_periods,
            "expected_conversion_complete": expected is not None,
            "actual_contributions_base": float(total_actual) if complete else None,
            "actual_contributions_converted_base": float(total_actual),
            "contributions_complete": complete,
            "contributions_missing_fx": missing_fx,
            "gap_base": (
                float(expected - total_actual) if totals_known and complete else None
            ),
            "on_track": (
                (total_actual >= expected) if totals_known and complete else None
            ),
            "target_allocations": plan.target_allocations,
        }

    def current_period_pending(
        self,
        db: Session,
        *,
        target_currency: str,
        today: date | None = None,
    ) -> Decimal | None:
        """Cuota del periodo en curso aún sin cubrir, en ``target_currency``.

        Periodo explícito, no el gap acumulado: el periodo es
        [aniversario mensual de start_date, siguiente aniversario) que
        contiene hoy, y solo cuentan los movimientos netos (aportaciones
        menos retiradas) fechados dentro de él y no futuros. Lo aportado
        de más en periodos anteriores no tapa la cuota de este, y un
        atraso acumulado tampoco se arrastra aquí (eso es gap_base).
        Sin plan o con el plan aún sin empezar: 0. Sin tipo de cambio para
        la cuota o para algún movimiento del periodo: None, nunca paridad
        inventada.
        """
        plan = self.get_plan(db)
        if plan is None:
            return Decimal("0")
        today = today or local_today()
        if today < plan.start_date:
            return Decimal("0")
        months = self._months_between(plan.start_date, today)
        if self._add_months_clamped(plan.start_date, months) > today:
            months -= 1
        period_start = self._add_months_clamped(plan.start_date, months)
        period_end = self._add_months_clamped(plan.start_date, months + 1)
        # Cuota legacy sin divisa registrada: el contrato anterior la lee
        # como divisa base (mismo criterio que plan_metrics).
        quota_currency = (
            (plan.monthly_contribution_currency or "").upper()
            or self.fx.base_currency(db)
        )
        quota = self._convert(
            db,
            amount=plan.monthly_contribution,
            from_currency=quota_currency,
            to_currency=target_currency,
            as_of=today,
        )
        if quota is None:
            return None
        net = Decimal("0")
        rows = external_movements(
            db,
            date_from=period_start,
            date_to=min(period_end - timedelta(days=1), today),
        )
        for row in rows:
            converted = self._convert(
                db,
                amount=row.amount,
                from_currency=row.currency,
                to_currency=target_currency,
                as_of=row.date,
            )
            if converted is None:
                return None
            net += -converted if row.kind == "withdrawal" else converted
        return max(Decimal("0"), quota - net)

    def _convert(
        self,
        db: Session,
        *,
        amount: Decimal,
        from_currency: str,
        to_currency: str,
        as_of: date,
    ) -> Decimal | None:
        """Importe en otra divisa con FX fechado y fresco; None sin tipo."""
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

    def _expected_base(
        self,
        db: Session,
        *,
        plan: InvestmentPlan,
        plan_currency: str | None,
        base_currency: str | None,
        months_elapsed: int,
        today: date,
    ) -> tuple[Decimal | None, Decimal | None, list[dict], list[dict]]:
        """Cuotas previstas en divisa base, con tri-estado honesto.

        - Sin divisa registrada (legacy): (None, None, []). El total no se
          inventa.
        - Divisa del plan == base: la multiplicacion de siempre, sin FX.
        - Divisa distinta: conversion POR PERIODO en el aniversario mensual
          de start_date (clamp a fin de mes; la fecha se acota a hoy para no
          leer tasas con lookahead). Un periodo sin tasa no suma y se
          declara en expected_missing_fx; el total queda None (nunca un
          parcial disfrazado de completo, espejo de las aportaciones).
        """
        periods: list[dict] = []
        if plan_currency is None or base_currency is None:
            return None, None, [], periods
        if plan_currency == base_currency:
            # Compat: monthly x meses de CALENDARIO (months_elapsed), igual
            # que siempre; no depende del dia de vencimiento.
            total = plan.monthly_contribution * Decimal(
                self._due_periods(plan.start_date, today, months_elapsed)
            )
            return total, total, [], periods
        total = Decimal("0")
        missing: list[dict] = []
        for period in range(1, months_elapsed + 1):
            due_date = self._add_months_clamped(plan.start_date, period)
            if due_date > today:
                # Cuota contada por el calendario pero aun no vencida: no se
                # convierte (ni FX futura ni la tasa de hoy atribuida a una
                # fecha futura). Estado propio, distinto de «falta tasa».
                periods.append(
                    {
                        "period": period,
                        "due_date": due_date.isoformat(),
                        "status": "pending_due_date",
                        "rate_date": None,
                        "rate": None,
                        "source": None,
                    }
                )
                continue
            # Consultar solo una vez la mejor tasa anterior o del mismo día.
            # La más reciente manda en ambos sentidos; si caducó ninguna
            # anterior puede ser más fresca. Se conserva su procedencia,
            # pero nunca el tipo como si hubiera sido aplicado a la cuota.
            found = self.fx.rate_with_provenance(
                db,
                quote_currency=plan_currency,
                base_currency=base_currency,
                as_of=due_date,
            )
            old_candidate = found is not None and found["direction"] != "same" and not is_rate_fresh(
                found["rate_date"], as_of=due_date, max_age_days=MAX_FX_AGE_DAYS,
            )
            if found is None or old_candidate:
                reason = "rate_too_old" if old_candidate else "no_rate_on_or_before_due_date"
                unavailable: dict = {"period": period, "due_date": due_date.isoformat(), "reason": reason}
                provenance: dict = {"rate_date": None, "source": None}
                if found is not None and (rate_date := found["rate_date"]) is not None:
                    provenance = {
                        "rate_date": rate_date.isoformat(),
                        "source": found["source"],
                        "direction": found["direction"],
                        "age_days": (due_date - rate_date).days,
                        "max_age_days": MAX_FX_AGE_DAYS,
                    }
                    unavailable.update(provenance)
                missing.append({**unavailable, "quote_currency": plan_currency, "base_currency": base_currency})
                periods.append({**unavailable, **provenance, "status": "missing_rate", "rate": None})
                continue
            rate = found["rate"]
            total += plan.monthly_contribution * rate
            periods.append(
                {
                    "period": period,
                    "due_date": due_date.isoformat(),
                    "status": "converted",
                    "rate_date": (
                        found["rate_date"].isoformat() if found["rate_date"] else None
                    ),
                    "rate": float(rate),
                    "source": found["source"],
                    "direction": found["direction"],
                }
            )
        if missing:
            return None, total, missing, periods
        # Una cuota con aniversario futuro aun no es exigible (igual que la via
        # sin FX, `_due_periods`): queda listada como pending_due_date pero no
        # bloquea el total. Antes dejaba «En camino» en N/D casi todo el mes.
        return total, total, [], periods

    @staticmethod
    def _add_months_clamped(anchor: date, months: int) -> date:
        """Aniversario mensual de ``anchor``: mismo dia, clamp a fin de mes
        (31 de enero a 28/29 de febrero)."""
        month_index = anchor.month - 1 + months
        year = anchor.year + month_index // 12
        month = month_index % 12 + 1
        last_day = monthrange(year, month)[1]
        return date(year, month, min(anchor.day, last_day))

    def drift_analysis(self, db: Session, *, min_trade_base: Decimal = Decimal("0")) -> dict:
        """Current weights vs targets with rebalancing suggestions."""
        plan = self.get_plan(db)
        portfolio = self.fx.portfolio(db)
        if portfolio is None:
            return {"plan_exists": False}
        # Sin plan también se calculan valor y pesos reales de la cartera:
        # la página de Plan los enseña como vista previa etiquetada («así
        # está tu cartera hoy, sin objetivo guardado») en vez de un vacío
        # sin cifras. Sin plan no hay objetivos: desviaciones, sugerencias
        # y cuota quedan vacías/null, nunca inventadas.

        positions = db.execute(
            select(Position, Company).join(Company, Position.company_id == Company.id)
        ).all()
        cash_rows = db.scalars(select(CashBalance)).all()

        cash_total = Decimal("0")
        missing_fx: list[dict] = []
        for row in cash_rows:
            rate = self.fx.rate(
                db,
                quote_currency=row.currency,
                base_currency=portfolio.base_currency,
                as_of=row.as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if rate is None:
                # Never count unpriced FX at par: exclude and report, same
                # honesty contract as RiskService.dashboard.
                missing_fx.append(
                    {
                        "kind": "cash",
                        "quote_currency": row.currency,
                        "base_currency": portfolio.base_currency,
                        "as_of": row.as_of.isoformat(),
                    }
                )
                continue
            cash_total += row.balance * rate

        stored_fx_positions = [position for position, _ in positions
                               if position.quantity and needs_stored_position_fx_check(position, portfolio.base_currency)]
        position_fx_table = self.fx.fx_table(
            db,
            currencies={position.currency for position in stored_fx_positions},
            base_currency=portfolio.base_currency,
            as_of_max=max(position.as_of for position in stored_fx_positions),
        ) if stored_fx_positions else {}

        by_label: dict[str, Decimal] = {}
        sector_order: list[str] = []
        tickers_by_sector: dict[str, list[str]] = {}
        # Agregado por ticker para el coste fiscal FIFO de las ventas de
        # rebalanceo: cantidad, valor en base (la misma cifra unica de los
        # pesos), tenant y divisa. Sin esto la sugerencia de venta era un
        # importe sin ganancia, sin impuesto estimado y sin regla de los
        # dos meses: rebalancear a ciegas fiscalmente.
        fiscal_positions: dict[str, dict] = {}
        positions_total = Decimal("0")
        gross_exposure = Decimal("0")
        for position, company in positions:
            # Cifra unica (r19/r20): el mismo helper que Inicio/Cartera.
            # Antes solo valia ``market_value_base`` tal cual: una posicion
            # GBp con base GBP (conversion exacta /100, sin FX que falte) o
            # en la propia base sin valor del ledger quedaba «sin FX» y
            # bloqueaba las sugerencias, un ``market_value_base`` en otra
            # divisa se sumaba rotulado en la base, y un corto (valor
            # negativo) se saltaba en silencio inflando el total y todos
            # los pesos frente a Inicio.
            # Fila cerrada (cantidad 0) con valor rancio: no es una posicion
            # (misma regla canonica que Cartera/Inicio); incluirla inflaba el
            # denominador neto y el bruto frente a esas pantallas.
            quantity = Decimal(str(position.quantity or 0))
            if quantity == 0:
                continue
            _, stale_fx = checked_stored_position_fx(position, portfolio.base_currency, position_fx_table)
            if stale_fx:
                # Keep the stored valuation as a partial subtotal, as does Cartera.
                # Do not treat it as a complete basis for rebalancing.
                missing_fx.append({
                    "kind": "position_fx_stale",
                    "ticker": company.ticker,
                    "quote_currency": position.currency,
                    "base_currency": portfolio.base_currency,
                    "as_of": position.as_of.isoformat(),
                })
            value = position_base_value(position, portfolio.base_currency)
            if value is not None and (value == 0 or (value < 0) != (quantity < 0)):
                # Largo con valor <= 0 o corto con valor > 0: dato imposible,
                # no un corto real. Fuera de pesos y total, sin fingir FX.
                continue
            if value is None:
                # F368: una posicion sin valor en divisa base no se descarta en
                # silencio: se registra y la cobertura pasa a parcial.
                missing_fx.append(
                    {
                        "kind": "position",
                        "ticker": company.ticker,
                        "quote_currency": position.currency,
                        "base_currency": portfolio.base_currency,
                        "as_of": position.as_of.isoformat() if position.as_of else None,
                    }
                )
                continue
            positions_total += value
            gross_exposure += abs(value)
            sector = company.sector or "Unknown"
            if sector not in by_label:
                sector_order.append(sector)
            tickers_by_sector.setdefault(sector, [])
            if company.ticker not in tickers_by_sector[sector]:
                tickers_by_sector[sector].append(company.ticker)
            by_label[sector] = by_label.get(sector, Decimal("0")) + value
            by_label[f"ticker:{company.ticker}"] = (
                by_label.get(f"ticker:{company.ticker}", Decimal("0")) + value
            )
            entry = fiscal_positions.setdefault(
                company.ticker.upper(),
                {
                    "ticker": company.ticker,
                    "company_id": company.id,
                    "sector": sector,
                    "quantity": Decimal("0"),
                    "value_base": Decimal("0"),
                    "tenant_ids": set(),
                    "currencies": set(),
                },
            )
            entry["quantity"] += Decimal(str(position.quantity or 0))
            entry["value_base"] += value
            entry["tenant_ids"].add(position.tenant_id)
            entry["currencies"].add(position.currency or company.currency or "EUR")
        by_label["asset_class:Cash"] = cash_total

        # The portfolio total counts each euro once: sector and ticker are two
        # views of the same positions, so summing every label would double the
        # invested value and distort every weight, deviation and suggestion.
        total = positions_total + cash_total
        # Orden de lectura: cada sector seguido de SUS tickers. Con el orden de
        # insercion un ticker de un sector ya visto (MSFT de Tecnologia tras
        # Servicios financieros) quedaba visualmente dentro del grupo equivocado.
        ordered_labels: list[str] = []
        for sector in sector_order:
            # Sin guardia "sector in by_label": era rama muerta. sector_order
            # solo crece en la misma iteracion del bucle anterior que escribe
            # by_label[sector] (linea del += por sector), y nada borra claves;
            # medido inalcanzable con cobertura de rama sobre las 19 suites
            # del carril + los bordes nuevos.
            ordered_labels.append(sector)
            ordered_labels.extend(
                f"ticker:{ticker}" for ticker in tickers_by_sector[sector] if f"ticker:{ticker}" in by_label
            )
        ordered_labels.extend(label for label in by_label if label.startswith("asset_class:"))
        # Dos denominadores, rotulados, nunca mezclados: el neto
        # (posiciones firmadas + caja/deuda) es la base de los objetivos del
        # plan --incluida la clase Caja-- y de desviaciones/sugerencias; el
        # bruto (suma de |posicion|, sin caja) es la base del reparto de
        # Cartera/Inicio/Riesgo. Sin declarar la base, el mismo ticker
        # pesaba distinto en Plan y en Cartera sin explicacion. Con
        # cobertura parcial el bruto seria una suma incompleta: no se
        # publica (misma regla que gross_weight_pct).
        current_weights = {
            label: float((by_label[label] / total * 100).quantize(Decimal("0.01")))
            for label in ordered_labels
            if total > 0
        }
        gross_complete = gross_exposure > 0 and not any(m.get("kind") in {"position", "position_fx_stale"} for m in missing_fx)
        current_weights_gross = {
            label: float((by_label[label] / gross_exposure * 100).quantize(Decimal("0.01")))
            for label in ordered_labels
            if gross_complete and not label.startswith("asset_class:")
        }

        targets = (plan.target_allocations or []) if plan is not None else []
        suggestions = []
        deviations = []
        spendable_cash = cash_total
        # Hueco BRUTO de cada objetivo infraponderado, sin tope de caja: lo
        # consume el chat de la aportacion mensual (que la cuota no sale de la
        # caja actual). `suggestions` lleva el importe ACOTADO por caja.
        underweight_gaps: list[dict] = []
        # Un objetivo por ticker guardado en minusculas («nvda») tambien es NVDA:
        # sin esto leia 0 % y sugeria comprar una posicion que ya existe.
        ticker_weights_ci = {
            "ticker:" + label.removeprefix("ticker:").upper(): weight
            for label, weight in current_weights.items()
            if label.startswith("ticker:")
        }
        for target in targets:
            kind = target.get("kind", "sector")
            label = target.get("label", "")
            # Weights are keyed sector name / ticker:X / asset_class:Y; the
            # lookup must use the same namespacing or every non-sector target
            # silently reads 0 and suggests buying from nothing.
            key = label if kind == "sector" else f"{kind}:{label}"
            target_pct = Decimal(str(target.get("target_pct", 0)))
            band_pct = Decimal(str(target.get("band_pct", DEFAULT_BAND)))
            weight = current_weights.get(key)
            if weight is None and kind == "ticker":
                weight = ticker_weights_ci.get(f"ticker:{str(label).strip().upper()}")
            if weight is None and kind in ("sector", "asset_class"):
                weight = _weight_for_display_label(current_weights, kind, str(label))
            current = Decimal(str(weight if weight is not None else 0))
            deviation = current - target_pct
            lower = target_pct - band_pct
            upper = target_pct + band_pct
            deviations.append(
                {
                    "kind": kind,
                    "label": label,
                    "target_pct": float(target_pct),
                    "band_pct": float(band_pct),
                    "current_pct": float(current),
                    "deviation_pct": float(deviation),
                    "within_band": lower <= current <= upper,
                }
            )
            if current < lower:
                amount = (target_pct - current) / Decimal(100) * total
                underweight_gaps.append(
                    {"kind": kind, "label": label, "gap_base": float(amount.quantize(Decimal("0.01")))}
                )
                # Una compra se paga con la caja: sin tope, AAPL a 0 % con objetivo
                # 100 % sugeria comprar por el valor TOTAL de la cartera (24.695 EUR)
                # con 10.306 EUR de caja. El tope es la caja que queda tras las
                # compras anteriores; la clase «Caja» no se paga con caja.
                is_cash_class = kind == "asset_class" and str(label).strip().lower() in {"cash", "caja"}
                if not is_cash_class:
                    amount = min(amount, max(spendable_cash, Decimal("0")))
                    spendable_cash -= amount
                    if amount <= 0:
                        # Sin caja no hay compra que sugerir (la desviacion sigue en `deviations`).
                        continue
                suggestions.append(
                    {
                        "kind": kind,
                        "label": label,
                        "direction": "buy",
                        "amount_base": float(amount.quantize(Decimal("0.01"))),
                        "detail": f"{label} está {float(target_pct - current):.1f} puntos por debajo del objetivo",
                    }
                )
            elif current > upper:
                amount = (current - target_pct) / Decimal(100) * total
                suggestion = {
                    "kind": kind,
                    "label": label,
                    "direction": "sell",
                    "amount_base": float(amount.quantize(Decimal("0.01"))),
                    "detail": f"{label} está {float(current - target_pct):.1f} puntos por encima del objetivo",
                }
                if not missing_fx:
                    # Con cobertura parcial las sugerencias se retiran abajo:
                    # no se calcula fiscalidad sobre pesos que no se publican.
                    suggestion["fiscal_fifo"] = self._fiscal_fifo_sell(
                        db,
                        kind=kind,
                        label=str(label),
                        amount=amount.quantize(Decimal("0.01")),
                        base_currency=portfolio.base_currency,
                        fiscal_positions=fiscal_positions,
                    )
                suggestions.append(suggestion)

        net_weights_unavailable = total <= 0
        has_balance = any(row.balance != 0 for row in cash_rows)
        has_positions = any(position.quantity for position, _company in positions)
        empty_portfolio = not (has_balance or has_positions)
        nonpositive_equity = net_weights_unavailable and not empty_portfolio
        if nonpositive_equity:
            deviations = []
        if net_weights_unavailable:
            # Cartera vacia: no hay nada que reequilibrar y cada sugerencia
            # saldria con importe 0. El reparto de la cuota del mes lo da
            # /api/plan/contribution-split. El hueco bruto tambien se vacia:
            # con todo a 0 el chat pintaria «hueco de $0.00».
            suggestions = []
            underweight_gaps = []
        if missing_fx:
            # Con cobertura parcial los pesos y el total no son los de la cartera
            # real: no se publican importes de compra/venta calculados sobre ellos.
            suggestions = []
            underweight_gaps = []
        registered_currency = ((plan.monthly_contribution_currency or "").upper() or None) if plan is not None else None
        # Capability OFF con divisa registrada distinta de la base: el valor
        # crudo no se presenta como importe en divisa base.
        next_blocked = (
            not plan_currency_enforced()
            and registered_currency is not None
            and registered_currency != portfolio.base_currency.upper()
        )
        # Asignador DCA hacia objetivos (hueco comparable 7): la cuota del
        # mes, solo compras, primero al deficit de cada objetivo por ticker.
        # No sustituye el reparto por nivel DCA ni las sugerencias con caja:
        # responde a otra pregunta y se rotula con su metodo. Sin divisa del
        # plan en la base (o con cobertura parcial) no se reparte nada.
        contribution_rebalance = None
        ticker_items = [
            {
                "label": str(target.get("label", "")).strip().upper(),
                "current_value": by_label.get(
                    f"ticker:{str(target.get('label', '')).strip().upper()}",
                    by_label.get(f"ticker:{target.get('label', '')}", Decimal("0")),
                ),
                "target_pct": target.get("target_pct", 0),
            }
            for target in targets
            if target.get("kind") == "ticker" and str(target.get("label") or "").strip()
        ]
        if (
            plan is not None
            and ticker_items
            and not missing_fx
            and not net_weights_unavailable
            and not next_blocked
            and registered_currency in (None, portfolio.base_currency.upper())
        ):
            from app.services.rebalance_allocator import allocate_contribution_to_targets

            contribution_rebalance = allocate_contribution_to_targets(
                ticker_items,
                current_total=total,
                contribution=Decimal(str(plan.monthly_contribution)),
                min_trade=max(min_trade_base, Decimal("0")),
            )
        return {
            "plan_exists": plan is not None,
            "status": "incomplete_fx" if missing_fx else "empty_portfolio" if empty_portfolio else "nonpositive_equity" if nonpositive_equity else "ok" if plan is not None else "sin_plan",
            "suggestions_blocked": bool(missing_fx) or nonpositive_equity,
            "base_currency": portfolio.base_currency,
            "portfolio_value_base": float(total.quantize(Decimal("0.01"))),
            "cash_base": float(cash_total.quantize(Decimal("0.01"))),
            "missing_fx": missing_fx,
            "current_weights": current_weights,
            "weights_basis": "net_portfolio_value",
            "current_weights_gross": current_weights_gross,
            "gross_weights_basis": "gross_positions_excluding_cash",
            "gross_exposure_base": (
                float(gross_exposure.quantize(Decimal("0.01"))) if gross_complete else None
            ),
            "deviations": deviations,
            "suggestions": suggestions,
            "underweight_gaps": underweight_gaps,
            "contribution_rebalance": contribution_rebalance,
            "next_contribution": (
                None if next_blocked or plan is None else float(plan.monthly_contribution)
            ),
            "next_contribution_basis": (
                "blocked_contract_disabled" if next_blocked else "plan_value" if plan is not None else "sin_plan"
            ),
            # La cuota es en la divisa DEL PLAN (o desconocida si legacy):
            # nunca se presenta como divisa base.
            "next_contribution_currency": (
                ((plan.monthly_contribution_currency or "").upper() or None)
                if plan is not None else None
            ),
        }

    def _fiscal_fifo_sell(
        self,
        db: Session,
        *,
        kind: str,
        label: str,
        amount: Decimal,
        base_currency: str,
        fiscal_positions: dict[str, dict],
    ) -> dict:
        """Coste fiscal FIFO estimado de vender ``amount`` para rebalancear.

        Reutiliza el simulador fiscal existente (``sale_simulation``: lotes
        FIFO art. 37.2 LIRPF, coste DGT V0152-26 y pérdida bloqueada por la
        regla de recompra aplicable art. 33.5.f/g) y la escala del ahorro vigente
        como BANDA (nunca una cifra exacta: el tipo marginal depende del
        resto de la base del ahorro). Un objetivo de sector reparte la venta
        entre sus tickers en proporción a su valor. Si algún ticker no tiene
        lotes que concilien, tenant o tipo de cambio reciente, el total va
        ``sin_datos`` con coste/ganancia a None: nunca un parcial disfrazado
        de completo. Solo lectura; no ejecuta ni ordena vender.
        """
        from app.services.sale_simulation import repurchase_deadline, simulate_fifo_sale
        from app.services.tax_irpf_filing import savings_bands
        from app.services.tax_report_service import MAX_FX_AGE_DAYS

        today = local_today()
        cent = Decimal("0.01")

        def money(value: Decimal | None) -> float | None:
            return None if value is None else float(value.quantize(cent))

        result: dict = {
            "status": "sin_datos",
            "reason": None,
            "currency": "EUR",
            "as_of": today.isoformat(),
            "proceeds_eur": money(amount) if base_currency.upper() == "EUR" else None,
            "cost_eur": None,
            "gain_eur": None,
            "computable_gain_eur": None,
            "blocked_loss_eur": None,
            "tax_band_eur": None,
            "repurchase_deadline": None,
            "tickers": [],
            "note": None,
            "disclaimer": (
                "Estimación FIFO de borrador, no asesoramiento fiscal ni "
                "orden de venta: revisa las cifras antes de operar."
            ),
            "method": (
                "Venta hipotética hoy por el importe de rebalanceo (sector: "
                "reparto proporcional al valor de cada ticker); coste FIFO "
                "art. 37.2 LIRPF con criterio DGT V0152-26; pérdida bloqueada "
                "art. 33.5.f/g LIRPF; impuesto como banda de la escala del "
                "ahorro del ejercicio, sin conocer el resto de la base."
            ),
        }
        if kind == "asset_class":
            result["status"] = "no_aplica"
            result["reason"] = "Reducir la caja no es una venta de valores: sin coste fiscal FIFO."
            result["proceeds_eur"] = None
            return result
        if base_currency.upper() != "EUR":
            result["reason"] = (
                "Escenario fiscal no disponible: la divisa base no es EUR y "
                "el IRPF se calcula en euros."
            )
            return result
        if kind == "ticker":
            entry = fiscal_positions.get(label.strip().upper())
            entries = [entry] if entry is not None else []
        elif kind == "sector":
            wanted = _plain_label(label)
            entries = [
                entry
                for entry in fiscal_positions.values()
                if wanted
                in {_plain_label(entry["sector"]), _plain_label(sector_label_es(entry["sector"]))}
            ]
        else:
            entries = []
        if not entries:
            result["reason"] = "Sin posiciones valoradas de este objetivo: no hay venta que costear."
            return result

        total_value = sum((entry["value_base"] for entry in entries), Decimal("0"))
        allocated = Decimal("0")
        failures: list[str] = []
        total_cost = Decimal("0")
        total_blocked = Decimal("0")
        loss_deadlines: set[date] = set()
        for index, entry in enumerate(entries):
            if index == len(entries) - 1:
                alloc = amount - allocated
            elif total_value > 0:
                alloc = (amount * entry["value_base"] / total_value).quantize(cent)
                allocated += alloc
            else:
                alloc = Decimal("0")
            ticker_row: dict = {
                "ticker": entry["ticker"],
                "status": "sin_datos",
                "reason": None,
                "quantity": None,
                "proceeds_eur": money(alloc),
                "cost_eur": None,
                "gain_eur": None,
                "blocked_loss_eur": None,
                "blocked_quantity": None,
                "lots": [],
            }
            result["tickers"].append(ticker_row)
            held = entry["quantity"]
            if held <= 0 or entry["value_base"] <= 0 or alloc <= 0:
                ticker_row["reason"] = "Posición sin cantidad o valor positivo que vender."
                failures.append(ticker_row["reason"])
                continue
            if len(entry["tenant_ids"]) != 1 or None in entry["tenant_ids"]:
                ticker_row["reason"] = "La posición no tiene un tenant único: no se reconstruye su libro."
                failures.append(ticker_row["reason"])
                continue
            if len(entry["currencies"]) != 1:
                ticker_row["reason"] = "Posiciones del ticker en varias divisas: venta sin divisa única."
                failures.append(ticker_row["reason"])
                continue
            sale_currency = next(iter(entry["currencies"]))
            sale_rate = self.fx.rate(
                db,
                quote_currency=sale_currency,
                base_currency="EUR",
                as_of=today,
                max_age_days=MAX_FX_AGE_DAYS,
            )
            if sale_rate is None:
                ticker_row["reason"] = "Sin tipo de cambio reciente para convertir la venta a euros."
                failures.append(ticker_row["reason"])
                continue
            quantity = min(held, alloc * held / entry["value_base"])
            fifo = simulate_fifo_sale(
                db,
                tenant_id=next(iter(entry["tenant_ids"])),
                company_id=entry["company_id"],
                quantity=quantity,
                held_quantity=held,
                sale_date=today,
            )
            if fifo is None:
                ticker_row["reason"] = (
                    "Las compras y ventas guardadas no explican la posición "
                    "actual: sin lotes FIFO fiables."
                )
                failures.append(ticker_row["reason"])
                continue
            cost = fifo.cost_eur_dgt(sale_currency, sale_rate)
            if cost is None:
                ticker_row["reason"] = "Sin tipo de cambio reciente para algún lote: coste en euros desconocido."
                failures.append(ticker_row["reason"])
                continue
            gain = alloc - cost
            if gain < 0:
                if fifo.wash_sale_rule is None:
                    ticker_row["reason"] = "Mercado de cotización sin clasificar: no se puede determinar si la pérdida es compensable."
                    failures.append(ticker_row["reason"])
                    continue
                deadline = repurchase_deadline(today, fifo.wash_sale_rule)
                loss_deadlines.add(deadline)
                ticker_row.update(wash_sale_rule=fifo.wash_sale_rule, repurchase_deadline=deadline.isoformat())
            blocked = (
                max(-gain, Decimal("0")) * fifo.blocking_qty / quantity
                if quantity > 0
                else Decimal("0")
            )
            ticker_row.update(
                status="ok",
                quantity=float(quantity.quantize(Decimal("0.000001"))),
                cost_eur=money(cost),
                gain_eur=money(gain),
                blocked_loss_eur=money(blocked),
                blocked_quantity=float(fifo.blocking_qty),
                lots=[
                    {
                        "date": lot.trade_date.isoformat() if lot.trade_date else None,
                        "quantity": float(lot.quantity),
                        "cost_eur": money(lot.cost_eur_dgt(sale_currency, sale_rate)),
                        "currency": lot.currency,
                    }
                    for lot in fifo.lots
                ],
            )
            total_cost += cost
            total_blocked += blocked

        if failures:
            result["reason"] = failures[0]
            return result

        if len(loss_deadlines) == 1:
            result["repurchase_deadline"] = next(iter(loss_deadlines)).isoformat()
        gain = amount - total_cost
        computable = gain + total_blocked
        if computable > 0:
            rates = [rate for _low, _high, rate in savings_bands(today.year)]
            tax_band = {
                "min_eur": money(computable * min(rates)),
                "max_eur": money(computable * max(rates)),
            }
            note = (
                "Ganancia computable estimada; el impuesto es una banda según "
                "el tipo marginal del resto de tu base del ahorro."
            )
        else:
            tax_band = {"min_eur": 0.0, "max_eur": 0.0}
            note = "Sin ganancia computable en esta venta."
            if computable < 0:
                note += (" La pérdida computable podría compensar ganancias del ejercicio y, "
                         "si no, arrastrarse 4 ejercicios (art. 49.1 LIRPF).")
        if result["repurchase_deadline"]:
            note += f" Comprueba recompras hasta el {result['repurchase_deadline']}, inclusive (art. 33.5.f/g LIRPF)."
        elif loss_deadlines:
            note += " Las ventanas son distintas; consulta la fecha de recompra de cada valor."
        if total_blocked > 0:
            note += (
                " Hay pérdida bloqueada por compras previas dentro de la ventana aplicable "
                "que seguirían en cartera tras la venta."
            )
        result.update(
            status="ok",
            cost_eur=money(total_cost),
            gain_eur=money(gain),
            computable_gain_eur=money(computable),
            blocked_loss_eur=money(total_blocked),
            tax_band_eur=tax_band,
            note=note,
        )
        return result

    def _due_periods(self, start: date, today: date, months_elapsed: int) -> int:
        """Cuotas ya VENCIDAS: la del mes en curso cuenta solo desde su aniversario.

        months_elapsed son meses de calendario; si el aniversario mensual de
        start_date (con clamp a fin de mes) aun no ha llegado, esa cuota esta
        pendiente y no se exige. Misma regla que la via con conversion FX.
        """
        if months_elapsed > 0 and self._add_months_clamped(start, months_elapsed) > today:
            return months_elapsed - 1
        return months_elapsed

    @staticmethod
    def _months_between(start: date, end: date) -> int:
        months = (end.year - start.year) * 12 + (end.month - start.month)
        return max(months, 0)