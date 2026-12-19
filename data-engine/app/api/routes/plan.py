"""Investment plan, contributions and rebalancing drift."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.local_date import local_today
from app.schemas.api import (
    PersonalFinanceEntryOut,
    PersonalFinanceOut,
    PersonalFinanceSettingsOut,
    SavingsProjectionOut,
)
from app.services.investment_plan_service import (
    PLAN_CURRENCY_UNSET,
    ContributionConflict,
    InvestmentPlanService,
    plan_currency_enforced,
)
from app.services.personal_finance_service import (
    PersonalFinanceService,
    entry_payload,
    settings_payload,
)
from app.valuation.currency import is_currency_code

router = APIRouter()

# Alias para el campo `date` opcional: dentro del cuerpo de la clase,
# `date: date | None` se refiere a la propia anotación al evaluarse.
_DateT = date


class PlanTarget(BaseModel):
    kind: str = Field(pattern="^(sector|asset_class|ticker)$")
    label: str = Field(min_length=1, max_length=120)
    target_pct: float = Field(ge=0, le=100)
    band_pct: float = Field(default=5, ge=0, le=50)

    @model_validator(mode="after")
    def _normalize_label(self) -> PlanTarget:
        # «nvda» y «NVDA» son el mismo ticker: se guarda en mayusculas para que
        # objetivos, desviacion, reparto y enlaces lo muestren igual.
        label = self.label.strip()
        if not label:
            raise ValueError("La etiqueta del objetivo no puede estar vacía.")
        self.label = label.upper() if self.kind == "ticker" else label
        return self


def _iso_currency(value: str | None) -> str | None:
    # «QQQ» o «NaN» pasaban el patron de tres letras y el plan quedaba
    # «incompleto» para siempre: ningun tipo de cambio los convierte.
    if value is not None and not is_currency_code(value, allow_subunits=False):
        raise ValueError("currency must be an ISO 4217 code such as EUR or USD")
    return value


class PlanUpsertInput(BaseModel):
    monthly_contribution: float = Field(gt=0, le=1_000_000)
    # Divisa de la cuota. OMISO (cliente viejo): se preserva la registrada;
    # null EXPLICITO: queda «divisa no registrada»; valor ISO: se fija.
    monthly_contribution_currency: str | None = Field(
        default=None, min_length=3, max_length=10, pattern=r"^[A-Za-z]{3}$"
    )
    start_date: date
    horizon_years: int = Field(default=30, ge=1, le=80)
    target_allocations: list[PlanTarget] = Field(default_factory=list)

    _currency_is_iso = field_validator("monthly_contribution_currency")(_iso_currency)

    @field_validator("monthly_contribution")
    @classmethod
    def _at_least_one_cent(cls, value: float) -> float:
        # La columna guarda céntimos (Numeric(14, 2)): 0,001 pasaba el «> 0» y el
        # plan quedaba con una cuota de 0,00. Mismo criterio que las aportaciones.
        if Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) <= 0:
            raise ValueError("La aportación mensual debe ser positiva con precisión de céntimos.")
        return value

    @model_validator(mode="after")
    def _targets_fit_in_each_dimension(self) -> PlanUpsertInput:
        # Cada dimension (ticker, sector, clase de activo) describe la MISMA
        # cartera: 60 % MSFT + 60 % NVDA no cabe. El formulario ya lo impide;
        # la API no debe guardar un plan que el reparto y la desviacion leerian
        # como pesos imposibles (espejo de lib/plan/target-totals.ts).
        totals: dict[str, float] = {}
        seen: set[tuple[str, str]] = set()
        for target in self.target_allocations:
            # Mismo objetivo dos veces («NVDA»/«nvda», «Tecnología»/«tecnología»):
            # la desviacion saldria duplicada y con sugerencias contradictorias.
            # El formulario ya lo impide (plan.setup.errorDuplicate).
            key = (target.kind, target.label.casefold())
            if key in seen:
                raise ValueError(
                    f"El objetivo «{target.label}» está repetido en {target.kind}: no repitas el mismo objetivo dentro de una categoría."
                )
            seen.add(key)
            totals[target.kind] = totals.get(target.kind, 0.0) + target.target_pct
        for kind, total in totals.items():
            if total > 100 + 1e-9:
                raise ValueError(
                    f"Los objetivos de tipo {kind} suman {total:g} %: no pueden superar el 100 %."
                )
        return self


class ContributionInput(BaseModel):
    date: date
    amount: float = Field(gt=0, le=10_000_000)
    # ISO 4217: «EURO» o «€» nunca tendrian tipo de cambio y dejarian el plan
    # «incompleto» para siempre; «eur» se guarda como «EUR».
    currency: str = Field(default="EUR", pattern=r"^[A-Za-z]{3}$")
    external_id: str | None = Field(default=None, max_length=120)
    note: str = Field(default="", max_length=500)
    # Aportación o retirada del bróker; importe siempre positivo. Cliente
    # viejo sin kind: aportación, como las filas anteriores a 0196.
    kind: Literal["contribution", "withdrawal"] = "contribution"

    _currency_is_iso = field_validator("currency")(_iso_currency)


def _positive_cents(value: float) -> float:
    if Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) <= 0:
        raise ValueError("El importe debe ser positivo con precisión de céntimos.")
    return value


class PersonalFinanceSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Saldo fuera del bróker: separado de la caja del bróker y del
    # patrimonio manual, nunca sumado a ninguno de los dos.
    outside_broker_balance: float = Field(ge=0, le=1_000_000_000_000)
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    balance_date: date
    essential_monthly: float = Field(ge=0, le=1_000_000_000)
    cushion_months: int = Field(ge=0, le=24)
    pending_reviewed: bool = Field(default=False, strict=True)

    _currency_is_iso = field_validator("currency")(_iso_currency)


class PersonalFinanceEntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["income", "expense"]
    category: str = Field(min_length=1, max_length=80)
    essential: bool = False
    pending: bool = Field(default=False, strict=True)
    amount: float = Field(gt=0, le=10_000_000)
    # Sin divisa: la de settings si existe, EUR si no.
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    date: date
    note: str = Field(default="", max_length=500)

    _currency_is_iso = field_validator("currency")(_iso_currency)
    _amount_cents = field_validator("amount")(_positive_cents)

    @model_validator(mode="after")
    def _check_entry(self) -> PersonalFinanceEntryInput:
        if not self.category.strip():
            raise ValueError("La categoría no puede estar vacía.")
        if self.kind == "income" and self.essential:
            raise ValueError("Un ingreso no puede marcarse como gasto esencial.")
        return self


class PersonalFinanceEntryPatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["income", "expense"] | None = None
    category: str | None = Field(default=None, min_length=1, max_length=80)
    essential: bool | None = None
    pending: bool | None = Field(default=None, strict=True)
    amount: float | None = Field(default=None, gt=0, le=10_000_000)
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    date: _DateT | None = None
    note: str | None = Field(default=None, max_length=500)

    _currency_is_iso = field_validator("currency")(_iso_currency)

    @field_validator("amount")
    @classmethod
    def _amount_cents(cls, value: float | None) -> float | None:
        return _positive_cents(value) if value is not None else None

    @field_validator("category")
    @classmethod
    def _category_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("La categoría no puede estar vacía.")
        return value


@router.get("")
def get_plan(db: Session = Depends(get_db)) -> dict:
    service = InvestmentPlanService()
    plan = service.get_plan(db)
    if plan is None:
        return {
            "plan_exists": False,
            "currency_contract_enabled": plan_currency_enforced(),
        }
    metrics = service.plan_metrics(db)
    metrics["id"] = plan.id
    return metrics


@router.put("")
def upsert_plan(payload: PlanUpsertInput, db: Session = Depends(get_db)) -> dict:
    service = InvestmentPlanService()
    if (
        "monthly_contribution_currency" in payload.model_fields_set
        and not plan_currency_enforced()
    ):
        # Capability apagada: ignorar la divisa en silencio guardaria un
        # plan que el cliente cree en esa divisa y se calcularia como base.
        raise HTTPException(
            status_code=409,
            detail="plan_currency_contract_disabled",
        )
    if "monthly_contribution_currency" not in payload.model_fields_set:
        # Cliente viejo: su formulario entiende el importe como EUR. Si el plan
        # tiene registrada otra divisa, cambiar el importe sin divisa
        # guardaria «300» creyendo euros bajo la etiqueta USD: se rechaza.
        existing = service.get_plan(db)
        registered = (
            (existing.monthly_contribution_currency or "").upper() if existing else ""
        )
        if (
            registered
            and registered != "EUR"
            and Decimal(str(payload.monthly_contribution)) != existing.monthly_contribution
        ):
            raise HTTPException(
                status_code=409,
                detail="plan_currency_required_for_amount_change",
            )
    if "monthly_contribution_currency" in payload.model_fields_set:
        currency = (
            payload.monthly_contribution_currency.upper()
            if payload.monthly_contribution_currency is not None
            else None
        )
    else:
        currency = PLAN_CURRENCY_UNSET
    plan = service.upsert_plan(
        db,
        monthly_contribution=Decimal(str(payload.monthly_contribution)),
        start_date=payload.start_date,
        horizon_years=payload.horizon_years,
        target_allocations=[t.model_dump() for t in payload.target_allocations],
        monthly_contribution_currency=currency,
    )
    return {
        "id": plan.id,
        "monthly_contribution": float(plan.monthly_contribution),
        "monthly_contribution_currency": (
            (plan.monthly_contribution_currency or "").upper() or None
        ),
        "start_date": plan.start_date.isoformat(),
        "horizon_years": plan.horizon_years,
        "status": plan.status,
    }


@router.get("/contributions")
def list_contributions(
    limit: Annotated[int, Query(ge=1, le=1000)] = 1000,
    db: Session = Depends(get_db),
) -> list[dict]:
    service = InvestmentPlanService()
    return [
        {
            "id": c.id,
            "source": getattr(c, "source", "plan"),
            "kind": getattr(c, "kind", None) or "contribution",
            "date": c.date.isoformat(),
            "amount": float(c.amount),
            "currency": c.currency,
            "note": c.note or "",
        }
        for c in service.list_contributions(db, limit=limit)
    ]


@router.post("/contributions", status_code=201)
def add_contribution(payload: ContributionInput, db: Session = Depends(get_db)) -> dict:
    service = InvestmentPlanService()
    try:
        contribution = service.add_contribution(
            db,
            date_=payload.date,
            amount=Decimal(str(payload.amount)),
            currency=payload.currency,
            external_id=payload.external_id,
            note=payload.note,
            kind=payload.kind,
        )
    except ContributionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "id": contribution.id,
        "kind": contribution.kind or "contribution",
        "date": contribution.date.isoformat(),
        "amount": float(contribution.amount),
        "currency": contribution.currency,
        "note": contribution.note,
    }


@router.delete("/contributions/{contribution_id}", status_code=204)
def delete_contribution(contribution_id: int, db: Session = Depends(get_db)) -> None:
    if not InvestmentPlanService().delete_contribution(db, contribution_id):
        raise HTTPException(status_code=404, detail="Contribution not found")


@router.get("/contribution-split")
def contribution_split(db: Session = Depends(get_db)) -> dict:
    """Reparto de la aportacion de este mes ponderado por nivel DCA."""
    from app.services.plan_contribution_split import build_contribution_split

    return build_contribution_split(db)


@router.get("/drift")
def drift_analysis(
    db: Session = Depends(get_db),
    min_trade_base: Annotated[float, Query(ge=0, le=100_000)] = 0.0,
) -> dict:
    """Deriva frente a objetivos; ``min_trade_base`` es el minimo del broker
    para el asignador de la cuota hacia objetivos infraponderados."""
    return InvestmentPlanService().drift_analysis(
        db, min_trade_base=Decimal(str(min_trade_base))
    )

@router.get("/savings-projection", response_model=SavingsProjectionOut)
def savings_projection(
    db: Session = Depends(get_db),
    monthly: Annotated[float | None, Query(ge=0, le=1_000_000)] = None,
    years: Annotated[int | None, Query(ge=1, le=80)] = None,
    # Misma regla que la divisa del plan: «QQQ», «NaN» o «GBp» (peniques, que
    # se subian a «GBP») no rotulan una vista previa como si fueran divisas.
    currency: Annotated[
        str | None, Query(pattern=r"^[A-Za-z]{3}$"), AfterValidator(_iso_currency)
    ] = None,
    annual_return: Annotated[float | None, Query(ge=-0.99, le=1)] = None,
    dividend_yield: Annotated[float, Query(ge=0, le=0.5)] = 0.03,
    inflation: Annotated[float, Query(ge=-0.99, le=1)] = 0.02,
    volatility: Annotated[float, Query(ge=0, le=2)] = 0.15,
    goal: Annotated[float | None, Query(gt=0, le=1e12)] = None,
) -> dict:
    """Read-only preview or canonical illustration of the existing savings plan."""
    from app.services.savings_projection import savings_contract
    return savings_contract(db, monthly=monthly, years=years, currency=currency,
        annual_return=annual_return, dividend_yield=dividend_yield, inflation=inflation,
        volatility=volatility, goal=goal)



@router.get("/personal-finance", response_model=PersonalFinanceOut)
def personal_finance(
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    db: Session = Depends(get_db),
) -> dict:
    """Resumen, serie mensual, Sankey y movimientos del periodo.

    Sin rango: últimos 12 meses hasta hoy. El pendiente del plan es solo
    el del periodo en curso, no el atraso acumulado.
    """
    today = local_today()
    date_to = date_to or today
    if date_from is None:
        month_index = date_to.year * 12 + (date_to.month - 1) - 11
        date_from = date(month_index // 12, month_index % 12 + 1, 1)
    if date_from > date_to:
        raise HTTPException(
            status_code=422, detail="La fecha inicial no puede ser posterior a la final."
        )
    if date_to - date_from > timedelta(days=3662):
        raise HTTPException(
            status_code=422, detail="El periodo no puede superar diez años."
        )
    return PersonalFinanceService().overview(
        db, date_from=date_from, date_to=date_to, today=today
    )


@router.put("/personal-finance/settings", response_model=PersonalFinanceSettingsOut)
def upsert_personal_finance_settings(
    payload: PersonalFinanceSettingsInput, db: Session = Depends(get_db)
) -> dict:
    try:
        settings = PersonalFinanceService().upsert_settings(
            db,
            outside_broker_balance=Decimal(str(payload.outside_broker_balance)),
            currency=payload.currency,
            balance_date=payload.balance_date,
            essential_monthly=Decimal(str(payload.essential_monthly)),
            cushion_months=payload.cushion_months,
            pending_reviewed=payload.pending_reviewed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return settings_payload(settings)


@router.post(
    "/personal-finance/entries", status_code=201, response_model=PersonalFinanceEntryOut
)
def create_personal_finance_entry(
    payload: PersonalFinanceEntryInput, db: Session = Depends(get_db)
) -> dict:
    try:
        entry = PersonalFinanceService().create_entry(
            db,
            kind=payload.kind,
            category=payload.category,
            essential=payload.essential,
            amount=Decimal(str(payload.amount)),
            currency=payload.currency,
            date_=payload.date,
            note=payload.note,
            pending=payload.pending,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return entry_payload(entry)


@router.patch(
    "/personal-finance/entries/{entry_id}", response_model=PersonalFinanceEntryOut
)
def update_personal_finance_entry(
    entry_id: int,
    payload: PersonalFinanceEntryPatchInput,
    db: Session = Depends(get_db),
) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    # null explícito no borra campos: todos son obligatorios en la fila.
    fields = {key: value for key, value in fields.items() if value is not None}
    if "amount" in fields:
        fields["amount"] = Decimal(str(fields["amount"]))
    try:
        entry = PersonalFinanceService().update_entry(db, entry_id, fields)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(status_code=404, detail="Movimiento no encontrado")
    return entry_payload(entry)


@router.delete("/personal-finance/entries/{entry_id}", status_code=204)
def delete_personal_finance_entry(
    entry_id: int, db: Session = Depends(get_db)
) -> None:
    if not PersonalFinanceService().delete_entry(db, entry_id):
        raise HTTPException(status_code=404, detail="Movimiento no encontrado")
