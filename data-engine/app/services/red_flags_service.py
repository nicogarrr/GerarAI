"""Motor de red flags contables determinista (checklist Nico, 7-dic-2026).

Cada flag declara su formula, los inputs usados (metrica, ejercicio, valor,
fuente) y los que FALTAN: un input ausente da status "sin_datos" con la
lista de huecos, nunca un 0 inventado (regla del owner: avisar en vez de
ocultar). Sin LLM: solo aritmetica sobre FinancialFact reportados.

Todos los inputs de un flag son del MISMO ejercicio fiscal (t, y t-1 para
los flags de variacion, ejercicios CONSECUTIVOS): si las metricas no
comparten ejercicio o el previo no es t-1, el flag sale "sin_datos"
declarandolo, nunca mezcla un FY2025 con un FY2019. Los
ratios que no aplican (beneficio no positivo, capital invertido sin
crecer) salen "no_aplica", no "ok". Solo entran facts reportados del
tenant activo y de fuentes reales (nada de seed/manual/test): en
(metrica, ejercicio) duplicados gana el mas reciente por (filed, id),
de forma determinista.

Flags: TATA (devengos agresivos), respaldo en caja del beneficio, dilucion
por acciones/SBC, deriva de apalancamiento (LVGI), deterioro de margen
bruto (GMI), ROIC incremental, Beneish M-Score y receivables/inventario vs
ingresos. Beneish y AR/inventario aun no se computan: se declaran
"sin_datos" (con las metricas que faltan, si faltan) hasta que el calculo
este implementado.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, FinancialFact
from app.services.bank_sector import (
    BANK_CORE_METRICS,
    BANK_INAPPLICABLE_DETAIL,
    BANK_INAPPLICABLE_FLAGS,
    is_bank_company,
)

# Umbrales (documentados en cada flag):
TATA_ALERT = 0.10  # Beneish TATA tipico de manipuladores > ~0.10
CASH_BACKING_MIN = 0.5  # OCF < 50% del beneficio neto = beneficio sin caja
SHARES_YOY_ALERT = 0.03  # dilucion > 3% anual
LEVERAGE_INDEX_ALERT = 1.10  # LVGI > 1.10: el apalancamiento crece
GROSS_MARGIN_INDEX_ALERT = 1.05  # GMI > 1.05: deterioro del margen bruto
TAX_RATE_CAP = 0.35  # tipo efectivo razonable maximo para NOPAT
BENEISH_ALERT = -1.78  # M-Score > -1.78: posible manipulacion (Beneish)

# Fuentes que no son dato real (mismo criterio que claim_drift).
NOT_SOURCE_TYPES = ("seed", "manual", "test", "dummy", "placeholder")

# Metricas duration (flujo anual) e instante (balance) usadas por los flags.
_DURATION_METRICS = (
    "revenue",
    "gross_profit",
    "operating_income",
    "income_before_tax",
    "income_tax_expense",
    "net_income",
    "operating_cash_flow",
    "stock_based_compensation",
    "depreciation_amortization",
    "accounts_receivable",
    "inventory",
    "sga_expense",
)
_INSTANT_METRICS = (
    "total_assets",
    "current_assets",
    "current_liabilities",
    "long_term_debt",
    "total_debt",
    "total_equity",
    "cash_and_equivalents",
    "ppe",
)
# shares_diluted es un promedio ponderado (duration) pero se guarda por FY.
_EXTRA_METRICS = ("shares_diluted",)
# Métricas del modelo sectorial bancario (bank_sector.py): ratios que la
# ingesta/KPI puede guardar como fact; si no están, el flag sale
# sin_datos con el hueco declarado, nunca completo por omisión.
_BANK_METRICS = tuple(metric for metric, _ in BANK_CORE_METRICS)


def _is_annual(fact: FinancialFact) -> bool:
    quarter = (fact.fiscal_quarter or "").upper()
    return quarter in {"", "FY", "ANNUAL"}


def _annual_by_year(facts_by_metric: dict[str, list[FinancialFact]], metric: str) -> dict[int, FinancialFact]:
    """{ejercicio: fact} anual de una metrica; en duplicados gana el primero
    (la consulta ya viene ordenada: el ganador es determinista)."""
    by_year: dict[int, FinancialFact] = {}
    for fact in facts_by_metric.get(metric, []):
        if fact.fiscal_year is None or not _is_annual(fact):
            continue
        by_year.setdefault(fact.fiscal_year, fact)
    return by_year


def _aligned(
    per_metric: dict[str, dict[int, FinancialFact]], metrics: tuple[str, ...], years_needed: int
) -> tuple[int, ...] | None:
    """Los `years_needed` ejercicios mas recientes CONSECUTIVOS presentes en
    TODAS las metricas, o None. Sin consecutividad no hay tasa anual: un
    FY2025 contra un FY2019 no es una variacion anual (es 6 anos)."""
    common = sorted(set.intersection(*(set(per_metric[m]) for m in metrics)), reverse=True)
    if len(common) < years_needed:
        return None
    for year in common:
        candidate = tuple(year - offset for offset in range(years_needed))
        if all(y in common for y in candidate):
            return candidate
    return None


def _alignment_missing(
    per_metric: dict[str, dict[int, FinancialFact]], metrics: tuple[str, ...], years_needed: int
) -> list[str]:
    """Huecos declarados cuando no hay alineacion: las metricas con menos
    ejercicios anuales de los necesarios; si todas los tienen, el motivo
    exacto (no coinciden o no son consecutivos)."""
    missing = [m for m in metrics if len(per_metric[m]) < years_needed]
    if missing:
        return missing
    common = set.intersection(*(set(per_metric[m]) for m in metrics))
    if len(common) >= years_needed:
        return ["ejercicio previo no consecutivo"]
    return ["ejercicios fiscales no coincidentes entre metricas"]


def _stale_pair_note(
    per_metric: dict[str, dict[int, FinancialFact]], metrics: tuple[str, ...], year_t: int
) -> str:
    """Aviso cuando el par consecutivo usado NO es el mas reciente: el FY
    comun mas reciente quedo sin pareja consecutiva y el calculo se hizo con
    un par mas antiguo. Se declara en detail, nunca se oculta."""
    latest = max(set.intersection(*(set(per_metric[m]) for m in metrics)))
    if latest <= year_t:
        return ""
    return (
        f"Aviso: FY {latest} sin ejercicio previo consecutivo; calculado con FY {year_t} y FY {year_t - 1}."
    )


def _input(fact: FinancialFact) -> dict[str, Any]:
    return {
        "fiscal_year": fact.fiscal_year,
        "value": float(fact.value),
        "source": fact.source_type,
        "filed": fact.filed.isoformat() if fact.filed else None,
    }


def _flag(
    key: str,
    label: str,
    formula: str,
    *,
    status: str,
    value: float | None = None,
    threshold: float | None = None,
    inputs: dict[str, Any] | None = None,
    missing: list[str] | None = None,
    detail: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "status": status,
        "value": value,
        "threshold": threshold,
        "formula": formula,
        "inputs": inputs or {},
        "missing_inputs": missing or [],
        "detail": detail,
    }


def _ratio(num: Decimal, den: Decimal) -> float | None:
    if den == 0:
        return None
    return float(num / den)


def _bank_ratio_fact(per, metric: str):
    """(fact anual más reciente, valor en decimal) de un ratio bancario.

    Los ratios se guardan en decimal (0,13) o en porcentaje (13) según la
    fuente: >1,5 solo puede ser porcentaje y se pasa a decimal. Sin fact
    anual, (None, None): N/D declarado por el llamador.
    """
    years = per(metric)
    if not years:
        return None, None
    fact = years[max(years)]
    value = float(fact.value)
    if abs(value) > 1.5:
        value = value / 100.0
    return fact, value


def _bank_flags(per, by_metric) -> list[dict[str, Any]]:
    """Flags bancarios: CET1, morosidad, ROTE/ROE, eficiencia y NIM."""
    out: list[dict[str, Any]] = []

    cet1_fact, cet1 = _bank_ratio_fact(per, "cet1_ratio")
    out.append(
        _flag(
            "cet1_ratio",
            "Solvencia (ratio CET1)",
            "capital CET1 / activos ponderados por riesgo",
            status="sin_datos" if cet1 is None else ("alerta" if cet1 < 0.105 else "ok"),
            value=cet1,
            threshold=0.105,
            inputs={"cet1_ratio": _input(cet1_fact)} if cet1_fact else {},
            missing=[] if cet1 is not None else ["cet1_ratio"],
            detail=None if cet1 is not None else "Sin CET1 ingerido: la solvencia del banco queda N/D, no completa.",
        )
    )

    npl_fact, npl = _bank_ratio_fact(per, "nonperforming_loan_ratio")
    out.append(
        _flag(
            "nonperforming_loan_ratio",
            "Morosidad (NPL)",
            "préstamos dudosos / cartera de crédito",
            status="sin_datos" if npl is None else ("alerta" if npl > 0.05 else "ok"),
            value=npl,
            threshold=0.05,
            inputs={"nonperforming_loan_ratio": _input(npl_fact)} if npl_fact else {},
            missing=[] if npl is not None else ["nonperforming_loan_ratio"],
            detail=None if npl is not None else "Sin ratio de morosidad ingerido: la calidad del crédito queda N/D.",
        )
    )

    # ROTE si está; si no, ROE calculado de facts del mismo ejercicio y
    # etiquetado como tal (nunca ROTE disfrazado).
    rote_fact, rote = _bank_ratio_fact(per, "return_on_tangible_equity")
    if rote is not None:
        out.append(
            _flag(
                "return_on_tangible_equity",
                "Rentabilidad sobre capital tangible (ROTE)",
                "beneficio neto / capital tangible medio",
                status="alerta" if rote < 0 else "ok",
                value=rote,
                threshold=0.0,
                inputs={"return_on_tangible_equity": _input(rote_fact)},
            )
        )
    else:
        roe_years = _aligned(
            {"net_income": per("net_income"), "total_equity": per("total_equity")},
            ("net_income", "total_equity"),
            1,
        )
        if roe_years is None:
            out.append(
                _flag(
                    "return_on_tangible_equity",
                    "Rentabilidad sobre capital tangible (ROTE)",
                    "beneficio neto / capital tangible medio",
                    status="sin_datos",
                    missing=["return_on_tangible_equity", "net_income+total_equity (ROE)"],
                    threshold=0.0,
                    detail="Sin ROTE ni beneficio/capital para el ROE: rentabilidad N/D.",
                )
            )
        else:
            ni = per("net_income")[roe_years[0]]
            equity = per("total_equity")[roe_years[0]]
            roe = _ratio(ni.value, equity.value)
            out.append(
                _flag(
                    "return_on_tangible_equity",
                    "Rentabilidad sobre capital (ROE; ROTE N/D)",
                    "beneficio neto / capital total (mismo ejercicio)",
                    status="sin_datos" if roe is None else ("alerta" if roe < 0 else "ok"),
                    value=roe,
                    threshold=0.0,
                    inputs={"net_income": _input(ni), "total_equity": _input(equity)},
                    missing=["return_on_tangible_equity"],
                    detail="ROTE no ingerido: se muestra el ROE calculado, etiquetado como ROE.",
                )
            )

    eff_fact, efficiency = _bank_ratio_fact(per, "efficiency_ratio")
    if efficiency is None:
        eff_years = _aligned(
            {"sga_expense": per("sga_expense"), "revenue": per("revenue")},
            ("sga_expense", "revenue"),
            1,
        )
        if eff_years is not None:
            sga = per("sga_expense")[eff_years[0]]
            revenue = per("revenue")[eff_years[0]]
            efficiency = _ratio(sga.value, revenue.value)
            out.append(
                _flag(
                    "efficiency_ratio",
                    "Ratio de eficiencia (calculado)",
                    "gastos de explotación / ingresos (mismo ejercicio)",
                    status="sin_datos" if efficiency is None else ("alerta" if efficiency > 0.65 else "ok"),
                    value=efficiency,
                    threshold=0.65,
                    inputs={"sga_expense": _input(sga), "revenue": _input(revenue)},
                    missing=["efficiency_ratio"],
                    detail="Ratio reportado no ingerido: calculado de gastos/ingresos reportados.",
                )
            )
    if efficiency is not None and eff_fact is not None:
        out.append(
            _flag(
                "efficiency_ratio",
                "Ratio de eficiencia",
                "gastos de explotación / ingresos",
                status="alerta" if efficiency > 0.65 else "ok",
                value=efficiency,
                threshold=0.65,
                inputs={"efficiency_ratio": _input(eff_fact)},
            )
        )
    elif efficiency is None:
        out.append(
            _flag(
                "efficiency_ratio",
                "Ratio de eficiencia",
                "gastos de explotación / ingresos",
                status="sin_datos",
                missing=["efficiency_ratio", "sga_expense+revenue"],
                threshold=0.65,
                detail="Sin ratio de eficiencia ni gastos/ingresos alineados: N/D.",
            )
        )

    nim_fact, nim = _bank_ratio_fact(per, "net_interest_margin")
    out.append(
        _flag(
            "net_interest_margin",
            "Margen de intereses (NIM)",
            "margen de intereses / activos rentables medios",
            status="sin_datos" if nim is None else ("alerta" if nim <= 0 else "ok"),
            value=nim,
            threshold=0.0,
            inputs={"net_interest_margin": _input(nim_fact)} if nim_fact else {},
            missing=[] if nim is not None else ["net_interest_margin"],
            detail=None if nim is not None else "Sin margen de intereses ingerido: N/D.",
        )
    )
    return out


def compute_red_flags(db: Session, company: Company) -> dict[str, Any]:
    """Red flags contables de la empresa con los dos ultimos FY comunes.

    Solo facts anuales reportados del tenant activo y de fuentes reales.
    Cada flag computa con inputs del mismo ejercicio o declara sin_datos
    con los huecos.
    """
    metrics = _DURATION_METRICS + _INSTANT_METRICS + _EXTRA_METRICS + _BANK_METRICS
    stmt = select(FinancialFact).where(
        *tenant_filters(db, FinancialFact),
        FinancialFact.company_id == company.id,
        FinancialFact.metric.in_(metrics),
        FinancialFact.is_reported.is_(True),
        FinancialFact.source_type.not_in(NOT_SOURCE_TYPES),
    )
    # En (metrica, ejercicio) duplicados gana el mas reciente: primero con
    # filed, luego por fecha de presentacion y por id (determinista).
    stmt = stmt.order_by(
        FinancialFact.fiscal_year.desc(),
        FinancialFact.filed.is_(None),
        FinancialFact.filed.desc(),
        FinancialFact.id.desc(),
    )
    facts = db.scalars(stmt).all()
    by_metric: dict[str, list[FinancialFact]] = {}
    for fact in facts:
        # Un valor no finito persistido (Infinity/NaN de una fuente corrupta)
        # no es dato: cualquier ratio con el daria inf/NaN. Se trata como
        # ausente (sin_datos), nunca como valor computable.
        if not fact.value.is_finite():
            continue
        by_metric.setdefault(fact.metric, []).append(fact)

    def per(metric: str) -> dict[int, FinancialFact]:
        return _annual_by_year(by_metric, metric)

    flags: list[dict[str, Any]] = []

    # --- 1. TATA: devengos totales sobre activos (componente Beneish) ---
    tata_metrics = ("net_income", "operating_cash_flow", "total_assets")
    tata_per = {m: per(m) for m in tata_metrics}
    tata_years = _aligned(tata_per, tata_metrics, 1)
    if tata_years is None:
        flags.append(
            _flag(
                "tata_accruals",
                "Devengos totales sobre activos (TATA)",
                "(beneficio neto - flujo de caja operativo) / activos totales",
                status="sin_datos",
                missing=_alignment_missing(tata_per, tata_metrics, 1),
                threshold=TATA_ALERT,
            )
        )
    else:
        ni = tata_per["net_income"][tata_years[0]]
        ocf = tata_per["operating_cash_flow"][tata_years[0]]
        ta = tata_per["total_assets"][tata_years[0]]
        value = _ratio(ni.value - ocf.value, ta.value)
        flags.append(
            _flag(
                "tata_accruals",
                "Devengos totales sobre activos (TATA)",
                "(beneficio neto - flujo de caja operativo) / activos totales",
                status="alerta" if value is not None and value > TATA_ALERT else "ok",
                value=value,
                threshold=TATA_ALERT,
                inputs={
                    "net_income": _input(ni),
                    "operating_cash_flow": _input(ocf),
                    "total_assets": _input(ta),
                },
            )
        )

    # --- 2. Respaldo en caja del beneficio ---
    cash_metrics = ("net_income", "operating_cash_flow")
    cash_per = {m: per(m) for m in cash_metrics}
    cash_years = _aligned(cash_per, cash_metrics, 1)
    if cash_years is None:
        flags.append(
            _flag(
                "cash_backing",
                "Respaldo en caja del beneficio",
                "flujo de caja operativo / beneficio neto",
                status="sin_datos",
                missing=_alignment_missing(cash_per, cash_metrics, 1),
                threshold=CASH_BACKING_MIN,
            )
        )
    else:
        ni = cash_per["net_income"][cash_years[0]]
        ocf = cash_per["operating_cash_flow"][cash_years[0]]
        if ni.value <= 0:
            flags.append(
                _flag(
                    "cash_backing",
                    "Respaldo en caja del beneficio",
                    "flujo de caja operativo / beneficio neto",
                    status="no_aplica",
                    value=None,
                    threshold=CASH_BACKING_MIN,
                    inputs={"net_income": _input(ni), "operating_cash_flow": _input(ocf)},
                    detail="Beneficio neto no positivo: el ratio no aplica.",
                )
            )
        else:
            value = _ratio(ocf.value, ni.value)
            flags.append(
                _flag(
                    "cash_backing",
                    "Respaldo en caja del beneficio",
                    "flujo de caja operativo / beneficio neto",
                    status="alerta" if value is not None and value < CASH_BACKING_MIN else "ok",
                    value=value,
                    threshold=CASH_BACKING_MIN,
                    inputs={"net_income": _input(ni), "operating_cash_flow": _input(ocf)},
                )
            )

    # --- 3. Dilucion por acciones y SBC ---
    sh_per = per("shares_diluted")
    sbc_per = per("stock_based_compensation")
    rev_per = per("revenue")
    sh_years = sorted(sh_per, reverse=True)
    sh_pair = None
    for year in sh_years:
        if year - 1 in sh_per:
            sh_pair = (year, year - 1)
            break
    if len(sh_years) < 2:
        flags.append(
            _flag(
                "share_dilution",
                "Dilucion por acciones (SBC)",
                "acciones diluidas FYt / FYt-1 - 1",
                status="sin_datos",
                missing=["shares_diluted (dos ejercicios)"],
                threshold=SHARES_YOY_ALERT,
            )
        )
    elif sh_pair is None:
        flags.append(
            _flag(
                "share_dilution",
                "Dilucion por acciones (SBC)",
                "acciones diluidas FYt / FYt-1 - 1",
                status="sin_datos",
                missing=["ejercicio previo no consecutivo"],
                threshold=SHARES_YOY_ALERT,
            )
        )
    elif sh_per[sh_pair[1]].value == 0:
        # Cero acciones diluidas en FYt-1 es un hueco de ingesta, no una base
        # real de calculo: sin_datos declarado, nunca "ok" con valor None.
        flags.append(
            _flag(
                "share_dilution",
                "Dilucion por acciones (SBC)",
                "acciones diluidas FYt / FYt-1 - 1",
                status="sin_datos",
                missing=["shares_diluted FYt-1 = 0"],
                threshold=SHARES_YOY_ALERT,
            )
        )
    else:
        year_t, year_prev = sh_pair
        sh, sh_prev = sh_per[year_t], sh_per[year_prev]
        # Crecimiento en Decimal: 103/100 - 1 en binario flotante supera el
        # umbral 0.03 por error de redondeo y marcaria una falsa alerta.
        growth = float((sh.value - sh_prev.value) / sh_prev.value)
        inputs = {"shares_diluted": _input(sh), "shares_diluted_prev": _input(sh_prev)}
        stale = _stale_pair_note({"shares_diluted": sh_per}, ("shares_diluted",), year_t)
        detail = stale or None
        sbc = sbc_per.get(year_t)
        rev = rev_per.get(year_t)
        if sbc is not None and rev is not None and rev.value != 0:
            inputs["stock_based_compensation"] = _input(sbc)
            inputs["revenue"] = _input(rev)
            sbc_detail = f"SBC = {float(sbc.value / rev.value) * 100:.1f}% de los ingresos."
            detail = f"{stale} {sbc_detail}" if stale else sbc_detail
        flags.append(
            _flag(
                "share_dilution",
                "Dilucion por acciones (SBC)",
                "acciones diluidas FYt / FYt-1 - 1",
                status="alerta" if growth is not None and growth > SHARES_YOY_ALERT else "ok",
                value=growth,
                threshold=SHARES_YOY_ALERT,
                inputs=inputs,
                detail=detail,
            )
        )

    # --- 4. Deriva de apalancamiento (LVGI) ---
    lev_metrics = ("current_liabilities", "long_term_debt", "total_assets")
    lev_per = {m: per(m) for m in lev_metrics}
    lev_years = _aligned(lev_per, lev_metrics, 2)
    lev_t = lev_prev = None
    lev_inputs: dict[str, Any] = {}
    if lev_years is not None:
        year_t, year_prev = lev_years
        cl = lev_per["current_liabilities"][year_t]
        cl_prev = lev_per["current_liabilities"][year_prev]
        ltd = lev_per["long_term_debt"][year_t]
        ltd_prev = lev_per["long_term_debt"][year_prev]
        ta = lev_per["total_assets"][year_t]
        ta_prev = lev_per["total_assets"][year_prev]
        lev_t = _ratio(cl.value + ltd.value, ta.value)
        lev_prev = _ratio(cl_prev.value + ltd_prev.value, ta_prev.value)
        lev_inputs = {
            "current_liabilities": _input(cl),
            "current_liabilities_prev": _input(cl_prev),
            "long_term_debt": _input(ltd),
            "long_term_debt_prev": _input(ltd_prev),
            "total_assets": _input(ta),
            "total_assets_prev": _input(ta_prev),
        }
    if lev_years is None:
        lev_missing = _alignment_missing(lev_per, lev_metrics, 2)
    elif lev_prev == 0:
        lev_missing = ["apalancamiento FYt-1 = 0"]
    else:
        # _ratio devolvio None: activos totales = 0 en algun ejercicio.
        lev_missing = ["activos totales distintos de cero"]
    if lev_t is None or lev_prev is None or lev_prev == 0:
        flags.append(
            _flag(
                "leverage_drift",
                "Deriva de apalancamiento (LVGI)",
                "((pasivo corriente + deuda largo plazo) / activos) FYt / FYt-1",
                status="sin_datos",
                missing=lev_missing,
                threshold=LEVERAGE_INDEX_ALERT,
            )
        )
    else:
        value = lev_t / lev_prev
        flags.append(
            _flag(
                "leverage_drift",
                "Deriva de apalancamiento (LVGI)",
                "((pasivo corriente + deuda largo plazo) / activos) FYt / FYt-1",
                status="alerta" if value > LEVERAGE_INDEX_ALERT else "ok",
                value=value,
                threshold=LEVERAGE_INDEX_ALERT,
                inputs=lev_inputs,
                detail=_stale_pair_note(lev_per, lev_metrics, year_t) or None,
            )
        )

    # --- 5. Deterioro del margen bruto (GMI) ---
    gmi_metrics = ("gross_profit", "revenue")
    gmi_per = {m: per(m) for m in gmi_metrics}
    gmi_years = _aligned(gmi_per, gmi_metrics, 2)
    if gmi_years is None:
        flags.append(
            _flag(
                "gross_margin_index",
                "Deterioro del margen bruto (GMI)",
                "(margen bruto FYt-1) / (margen bruto FYt)",
                status="sin_datos",
                missing=_alignment_missing(gmi_per, gmi_metrics, 2),
                threshold=GROSS_MARGIN_INDEX_ALERT,
            )
        )
    else:
        year_t, year_prev = gmi_years
        gm_t = _ratio(gmi_per["gross_profit"][year_t].value, gmi_per["revenue"][year_t].value)
        gm_prev = _ratio(gmi_per["gross_profit"][year_prev].value, gmi_per["revenue"][year_prev].value)
        if not gm_t or not gm_prev or gm_t <= 0:
            flags.append(
                _flag(
                    "gross_margin_index",
                    "Deterioro del margen bruto (GMI)",
                    "(margen bruto FYt-1) / (margen bruto FYt)",
                    status="sin_datos",
                    missing=["margen bruto positivo en ambos ejercicios"],
                    threshold=GROSS_MARGIN_INDEX_ALERT,
                )
            )
        else:
            value = gm_prev / gm_t
            flags.append(
                _flag(
                    "gross_margin_index",
                    "Deterioro del margen bruto (GMI)",
                    "(margen bruto FYt-1) / (margen bruto FYt)",
                    status="alerta" if value > GROSS_MARGIN_INDEX_ALERT else "ok",
                    value=value,
                    threshold=GROSS_MARGIN_INDEX_ALERT,
                    inputs={
                        "gross_profit": _input(gmi_per["gross_profit"][year_t]),
                        "gross_profit_prev": _input(gmi_per["gross_profit"][year_prev]),
                        "revenue": _input(gmi_per["revenue"][year_t]),
                        "revenue_prev": _input(gmi_per["revenue"][year_prev]),
                    },
                    detail=_stale_pair_note(gmi_per, gmi_metrics, year_t) or None,
                )
            )

    # --- 6. ROIC incremental ---
    roic_metrics = (
        "operating_income",
        "income_tax_expense",
        "income_before_tax",
        "total_equity",
        "total_debt",
        "cash_and_equivalents",
    )
    roic_per = {m: per(m) for m in roic_metrics}
    roic_years = _aligned(roic_per, roic_metrics, 2)

    def _nopat(operating: FinancialFact, tax_f: FinancialFact, pbt_f: FinancialFact) -> float | None:
        if pbt_f is None or tax_f is None or pbt_f.value <= 0:
            return None
        rate = min(max(float(tax_f.value / pbt_f.value), 0.0), TAX_RATE_CAP)
        return float(operating.value) * (1.0 - rate)

    def _invested(equity: FinancialFact, debt: FinancialFact, cash_f: FinancialFact) -> float | None:
        if equity is None or debt is None or cash_f is None:
            return None
        return float(equity.value + debt.value - cash_f.value)

    if roic_years is None:
        flags.append(
            _flag(
                "incremental_roic",
                "ROIC incremental",
                "(NOPATt - NOPATt-1) / (capital invertido t - t-1)",
                status="sin_datos",
                missing=_alignment_missing(roic_per, roic_metrics, 2),
                threshold=0.0,
            )
        )
    else:
        year_t, year_prev = roic_years
        oi = roic_per["operating_income"][year_t]
        oi_prev = roic_per["operating_income"][year_prev]
        nopat_t = _nopat(oi, roic_per["income_tax_expense"][year_t], roic_per["income_before_tax"][year_t])
        nopat_prev = _nopat(
            oi_prev, roic_per["income_tax_expense"][year_prev], roic_per["income_before_tax"][year_prev]
        )
        ic_t = _invested(
            roic_per["total_equity"][year_t],
            roic_per["total_debt"][year_t],
            roic_per["cash_and_equivalents"][year_t],
        )
        ic_prev = _invested(
            roic_per["total_equity"][year_prev],
            roic_per["total_debt"][year_prev],
            roic_per["cash_and_equivalents"][year_prev],
        )
        if nopat_t is None or nopat_prev is None:
            flags.append(
                _flag(
                    "incremental_roic",
                    "ROIC incremental",
                    "(NOPATt - NOPATt-1) / (capital invertido t - t-1)",
                    status="sin_datos",
                    missing=["tipo impositivo efectivo positivo en ambos ejercicios"],
                    threshold=0.0,
                )
            )
        elif ic_t - ic_prev <= 0:
            flags.append(
                _flag(
                    "incremental_roic",
                    "ROIC incremental",
                    "(NOPATt - NOPATt-1) / (capital invertido t - t-1)",
                    status="no_aplica",
                    value=None,
                    threshold=0.0,
                    detail="El capital invertido no crecio: el incremental no aplica.",
                )
            )
        else:
            value = (nopat_t - nopat_prev) / (ic_t - ic_prev)
            flags.append(
                _flag(
                    "incremental_roic",
                    "ROIC incremental",
                    "(NOPATt - NOPATt-1) / (capital invertido t - t-1)",
                    status="alerta" if value < 0 else "ok",
                    value=value,
                    threshold=0.0,
                    inputs={
                        "nopat": {"fiscal_year": oi.fiscal_year, "value": nopat_t},
                        "nopat_prev": {"fiscal_year": oi_prev.fiscal_year, "value": nopat_prev},
                        "invested_capital": {
                            "fiscal_year": roic_per["total_equity"][year_t].fiscal_year,
                            "value": ic_t,
                        },
                        "invested_capital_prev": {
                            "fiscal_year": roic_per["total_equity"][year_prev].fiscal_year,
                            "value": ic_prev,
                        },
                    },
                    detail=_stale_pair_note(roic_per, roic_metrics, year_t) or None,
                )
            )

    # --- 7. Beneish M-Score (declarado; calculo aun no implementado) ---
    beneish_missing = []
    for metric, why in (
        ("accounts_receivable", "DSRI"),
        ("sga_expense", "SGAI"),
        ("ppe", "AQI/DEPI"),
    ):
        if not by_metric.get(metric):
            beneish_missing.append(f"{metric} ({why})")
    flags.append(
        _flag(
            "beneish_m_score",
            "Beneish M-Score",
            "-4.84 + 0.92*DSRI + 0.528*GMI + 0.404*AQI + 0.892*SGI + 0.115*DEPI"
            " - 0.172*SGAI + 4.679*TATA - 0.327*LVGI",
            status="sin_datos",
            missing=beneish_missing,
            threshold=BENEISH_ALERT,
            detail="La ingesta SEC aun no guarda estas metricas; el score completo "
            "se activa cuando esten. Los componentes disponibles ya son flags "
            "independientes (TATA, LVGI, GMI)."
            if beneish_missing
            else "Las metricas ya estan ingeridas; el calculo del M-Score aun no esta implementado.",
        )
    )

    # --- 8. Receivables / inventario vs ingresos (declarado; calculo aun no implementado) ---
    ar_missing = [m for m in ("accounts_receivable", "inventory") if not by_metric.get(m)]
    flags.append(
        _flag(
            "receivables_inventory_vs_revenue",
            "Receivables e inventario vs ingresos",
            "crecimiento receivables (o inventario) - crecimiento ingresos, en pp",
            status="sin_datos",
            missing=ar_missing,
            detail="Sin receivables/inventario ingeridos no se puede medir el desacople frente a ingresos."
            if ar_missing
            else "Receivables e inventario ya ingeridos; el calculo del desacople aun no esta implementado.",
        )
    )

    # --- Modelo sectorial bancario (auditoría 2026-12-14, SAN) ---
    # En un banco los flags industriales no miden lo que dicen (OCF/FCF
    # se mueven con depósitos y crédito; no hay margen bruto): salen
    # no_aplica con el motivo y entran los bancarios. Sin CET1/NPL/etc.
    # el bloque declara sin_datos y el resumen NO dice completo.
    bank = is_bank_company(company)
    bank_missing: list[str] = []
    if bank:
        for flag in flags:
            if flag["key"] in BANK_INAPPLICABLE_FLAGS:
                flag["status"] = "no_aplica"
                flag["value"] = None
                flag["missing_inputs"] = []
                flag["detail"] = BANK_INAPPLICABLE_DETAIL
        flags.extend(_bank_flags(per, by_metric))
        bank_missing = [
            label
            for metric, label in BANK_CORE_METRICS
            if not by_metric.get(metric)
            and not (metric == "return_on_tangible_equity" and by_metric.get("net_income") and by_metric.get("total_equity"))
            and not (metric == "efficiency_ratio" and by_metric.get("sga_expense") and by_metric.get("revenue"))
        ]

    alerts = sum(1 for flag in flags if flag["status"] == "alerta")
    return {
        "ticker": company.ticker,
        "sector_model": {
            "key": "bank" if bank else "generic",
            # Completo solo si están todas las métricas núcleo del
            # sector; en genérico no se afirma completitud sectorial.
            "complete": (not bank_missing) if bank else None,
            "missing_core_metrics": bank_missing,
            "note": (
                "Faltan métricas núcleo bancarias: "
                + ", ".join(bank_missing)
                + ". Sin ellas el análisis del banco no está completo."
                if bank and bank_missing
                else None
            ),
        },
        "flags": flags,
        "summary": {
            "total": len(flags),
            "alertas": alerts,
            "sin_datos": sum(1 for flag in flags if flag["status"] == "sin_datos"),
            "no_aplica": sum(1 for flag in flags if flag["status"] == "no_aplica"),
        },
    }
