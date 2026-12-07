"""Contrato completo de compute_red_flags: dicts de flags EXACTOS (clave,
etiqueta, formula, status, valor, umbral, inputs, missing, detail) en los
escenarios con datos, sin datos y frontera. Nace del barrido de mutacion de
#6989 (362 supervivientes en 175-378): texto con cifra o condicion pinado,
guardas and/or, divisiones por cero y conteos del resumen."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, FinancialFact, Tenant
from app.services.red_flags_service import compute_red_flags

TWO_PLACES = 1e-9


def _make_db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.commit()
    db.info["tenant_id"] = 1
    return engine, db


def _company(db, ticker="AAA"):
    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NASDAQ",
        currency="USD",
        company_type="holding",
        valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    return company


def _fact(db, company, metric, year, value, *, filed=None, source_type="SEC", tenant_id=1, reported=True):
    fact = FinancialFact(
        tenant_id=tenant_id,
        company_id=company.id,
        metric=metric,
        value=Decimal(str(value)),
        unit="USD",
        period=f"FY{year}",
        fiscal_year=year,
        source_type=source_type,
        filed=filed,
        is_reported=reported,
    )
    db.add(fact)
    return fact


# Juego base de dos ejercicios (2024/2023); cada escenario lo ajusta.
BASE = {
    "net_income": (80, 70),
    "operating_cash_flow": (100, 90),
    "total_assets": (1200, 1100),
    "revenue": (1000, 900),
    "gross_profit": (300, 315),
    "shares_diluted": (103, 100),
    "current_liabilities": (200, 150),
    "long_term_debt": (400, 250),
    "operating_income": (150, 120),
    "income_before_tax": (130, 100),
    "income_tax_expense": (26, 20),
    "total_equity": (600, 550),
    "total_debt": (500, 350),
    "cash_and_equivalents": (100, 100),
    "stock_based_compensation": (30, 25),
}


def _seed(db, company, data, *, metrics_2024_only=(), extra=()):
    for metric, (value_t, value_prev) in data.items():
        if value_t is not None:
            _fact(db, company, metric, 2024, value_t)
        if value_prev is not None and metric not in metrics_2024_only:
            _fact(db, company, metric, 2023, value_prev)
    for metric, year, value in extra:
        _fact(db, company, metric, year, value)
    db.commit()


def _flags(db, company):
    return {f["key"]: f for f in compute_red_flags(db, company)["flags"]}


def _inp(year, value):
    return {"fiscal_year": year, "value": float(value), "source": "SEC", "filed": None}


def _assert_flag(flag, *, key, label, formula, status, value, threshold, inputs, missing, detail):
    assert flag["key"] == key
    assert flag["label"] == label
    assert flag["formula"] == formula
    assert flag["status"] == status
    if value is None:
        assert flag["value"] is None
    else:
        assert flag["value"] == pytest.approx(value, abs=TWO_PLACES)
    assert flag["threshold"] == threshold
    assert flag["inputs"] == inputs
    assert flag["missing_inputs"] == missing
    assert flag["detail"] == detail


LVGI_FORMULA = "((pasivo corriente + deuda largo plazo) / activos) FYt / FYt-1"
GMI_FORMULA = "(margen bruto FYt-1) / (margen bruto FYt)"
IROIC_FORMULA = "(NOPATt - NOPATt-1) / (capital invertido t - t-1)"
BENEISH_FORMULA = (
    "-4.84 + 0.92*DSRI + 0.528*GMI + 0.404*AQI + 0.892*SGI + 0.115*DEPI"
    " - 0.172*SGAI + 4.679*TATA - 0.327*LVGI"
)
BENEISH_DETAIL = (
    "La ingesta SEC aun no guarda estas metricas; el score completo "
    "se activa cuando esten. Los componentes disponibles ya son flags "
    "independientes (TATA, LVGI, GMI)."
)
AR_DETAIL = "Sin receivables/inventario ingeridos no se puede medir el desacople frente a ingresos."


def test_full_data_flags_are_exact_dicts():
    engine, db = _make_db()
    company = _company(db)
    _seed(db, company, BASE)
    result = compute_red_flags(db, company)
    flags = _flags(db, company)

    _assert_flag(
        flags["tata_accruals"],
        key="tata_accruals",
        label="Devengos totales sobre activos (TATA)",
        formula="(beneficio neto - flujo de caja operativo) / activos totales",
        status="ok",
        value=-20 / 1200,
        threshold=0.10,
        inputs={
            "net_income": _inp(2024, 80),
            "operating_cash_flow": _inp(2024, 100),
            "total_assets": _inp(2024, 1200),
        },
        missing=[],
        detail=None,
    )
    _assert_flag(
        flags["cash_backing"],
        key="cash_backing",
        label="Respaldo en caja del beneficio",
        formula="flujo de caja operativo / beneficio neto",
        status="ok",
        value=1.25,
        threshold=0.5,
        inputs={"net_income": _inp(2024, 80), "operating_cash_flow": _inp(2024, 100)},
        missing=[],
        detail=None,
    )
    _assert_flag(
        flags["share_dilution"],
        key="share_dilution",
        label="Dilucion por acciones (SBC)",
        formula="acciones diluidas FYt / FYt-1 - 1",
        status="ok",
        value=0.03,
        threshold=0.03,
        inputs={
            "shares_diluted": _inp(2024, 103),
            "shares_diluted_prev": _inp(2023, 100),
            "stock_based_compensation": _inp(2024, 30),
            "revenue": _inp(2024, 1000),
        },
        missing=[],
        detail="SBC = 3.0% de los ingresos.",
    )
    _assert_flag(
        flags["leverage_drift"],
        key="leverage_drift",
        label="Deriva de apalancamiento (LVGI)",
        formula=LVGI_FORMULA,
        status="alerta",
        value=1.375,
        threshold=1.10,
        inputs={
            "current_liabilities": _inp(2024, 200),
            "current_liabilities_prev": _inp(2023, 150),
            "long_term_debt": _inp(2024, 400),
            "long_term_debt_prev": _inp(2023, 250),
            "total_assets": _inp(2024, 1200),
            "total_assets_prev": _inp(2023, 1100),
        },
        missing=[],
        detail=None,
    )
    _assert_flag(
        flags["gross_margin_index"],
        key="gross_margin_index",
        label="Deterioro del margen bruto (GMI)",
        formula=GMI_FORMULA,
        status="alerta",
        value=(315 / 900) / (300 / 1000),
        threshold=1.05,
        inputs={
            "gross_profit": _inp(2024, 300),
            "gross_profit_prev": _inp(2023, 315),
            "revenue": _inp(2024, 1000),
            "revenue_prev": _inp(2023, 900),
        },
        missing=[],
        detail=None,
    )
    _assert_flag(
        flags["incremental_roic"],
        key="incremental_roic",
        label="ROIC incremental",
        formula=IROIC_FORMULA,
        status="ok",
        value=0.12,
        threshold=0.0,
        inputs={
            "nopat": {"fiscal_year": 2024, "value": 120.0},
            "nopat_prev": {"fiscal_year": 2023, "value": 96.0},
            "invested_capital": {"fiscal_year": 2024, "value": 1000.0},
            "invested_capital_prev": {"fiscal_year": 2023, "value": 800.0},
        },
        missing=[],
        detail=None,
    )
    _assert_flag(
        flags["beneish_m_score"],
        key="beneish_m_score",
        label="Beneish M-Score",
        formula=BENEISH_FORMULA,
        status="sin_datos",
        value=None,
        threshold=-1.78,
        inputs={},
        missing=["accounts_receivable (DSRI)", "sga_expense (SGAI)", "ppe (AQI/DEPI)"],
        detail=BENEISH_DETAIL,
    )
    _assert_flag(
        flags["receivables_inventory_vs_revenue"],
        key="receivables_inventory_vs_revenue",
        label="Receivables e inventario vs ingresos",
        formula="crecimiento receivables (o inventario) - crecimiento ingresos, en pp",
        status="sin_datos",
        value=None,
        threshold=None,
        inputs={},
        missing=["accounts_receivable", "inventory"],
        detail=AR_DETAIL,
    )
    assert result["summary"] == {"total": 8, "alertas": 2, "sin_datos": 2, "no_aplica": 0}
    engine.dispose()


def test_no_data_sin_datos_flags_are_exact_dicts():
    """Sin facts: los 8 flags salen sin_datos con sus listas de huecos
    exactas (orden incluido) y el resumen cuenta bien."""
    engine, db = _make_db()
    company = _company(db)
    db.commit()
    result = compute_red_flags(db, company)
    flags = _flags(db, company)

    _assert_flag(
        flags["tata_accruals"],
        key="tata_accruals",
        label="Devengos totales sobre activos (TATA)",
        formula="(beneficio neto - flujo de caja operativo) / activos totales",
        status="sin_datos",
        value=None,
        threshold=0.10,
        inputs={},
        missing=["net_income", "operating_cash_flow", "total_assets"],
        detail=None,
    )
    _assert_flag(
        flags["cash_backing"],
        key="cash_backing",
        label="Respaldo en caja del beneficio",
        formula="flujo de caja operativo / beneficio neto",
        status="sin_datos",
        value=None,
        threshold=0.5,
        inputs={},
        missing=["net_income", "operating_cash_flow"],
        detail=None,
    )
    _assert_flag(
        flags["share_dilution"],
        key="share_dilution",
        label="Dilucion por acciones (SBC)",
        formula="acciones diluidas FYt / FYt-1 - 1",
        status="sin_datos",
        value=None,
        threshold=0.03,
        inputs={},
        missing=["shares_diluted (dos ejercicios)"],
        detail=None,
    )
    _assert_flag(
        flags["leverage_drift"],
        key="leverage_drift",
        label="Deriva de apalancamiento (LVGI)",
        formula=LVGI_FORMULA,
        status="sin_datos",
        value=None,
        threshold=1.10,
        inputs={},
        missing=["current_liabilities", "long_term_debt", "total_assets"],
        detail=None,
    )
    _assert_flag(
        flags["gross_margin_index"],
        key="gross_margin_index",
        label="Deterioro del margen bruto (GMI)",
        formula=GMI_FORMULA,
        status="sin_datos",
        value=None,
        threshold=1.05,
        inputs={},
        missing=["gross_profit", "revenue"],
        detail=None,
    )
    _assert_flag(
        flags["incremental_roic"],
        key="incremental_roic",
        label="ROIC incremental",
        formula=IROIC_FORMULA,
        status="sin_datos",
        value=None,
        threshold=0.0,
        inputs={},
        missing=[
            "operating_income",
            "income_tax_expense",
            "income_before_tax",
            "total_equity",
            "total_debt",
            "cash_and_equivalents",
        ],
        detail=None,
    )
    _assert_flag(
        flags["beneish_m_score"],
        key="beneish_m_score",
        label="Beneish M-Score",
        formula=BENEISH_FORMULA,
        status="sin_datos",
        value=None,
        threshold=-1.78,
        inputs={},
        missing=["accounts_receivable (DSRI)", "sga_expense (SGAI)", "ppe (AQI/DEPI)"],
        detail=BENEISH_DETAIL,
    )
    _assert_flag(
        flags["receivables_inventory_vs_revenue"],
        key="receivables_inventory_vs_revenue",
        label="Receivables e inventario vs ingresos",
        formula="crecimiento receivables (o inventario) - crecimiento ingresos, en pp",
        status="sin_datos",
        value=None,
        threshold=None,
        inputs={},
        missing=["accounts_receivable", "inventory"],
        detail=AR_DETAIL,
    )
    assert result["summary"] == {"total": 8, "alertas": 0, "sin_datos": 8, "no_aplica": 0}
    engine.dispose()


def test_beneish_and_ar_stay_sin_datos_until_computed():
    """Con AR/inventario/SG&A/ppe ingeridos, beneish y AR/inventario NO salen
    "ok": el calculo no esta implementado, asi que se declaran sin_datos con
    missing vacio y detail honesto (regla: avisar en vez de ocultar)."""
    engine, db = _make_db()
    company = _company(db)
    calm = dict(BASE)
    calm.update(
        {
            "gross_profit": (320, 300),  # gm_t 0.32 vs gm_prev 0.3333: GMI 1.042 < 1.05
            "current_liabilities": (150, 200),
            "long_term_debt": (250, 400),  # LVGI < 1
            "shares_diluted": (100, 103),  # sin dilucion
        }
    )
    _seed(
        db,
        company,
        calm,
        extra=(
            ("accounts_receivable", 2024, 100),
            ("inventory", 2024, 50),
            ("sga_expense", 2024, 80),
            ("ppe", 2024, 400),
        ),
    )
    result = compute_red_flags(db, company)
    flags = _flags(db, company)
    for key in (
        "tata_accruals",
        "cash_backing",
        "share_dilution",
        "leverage_drift",
        "gross_margin_index",
        "incremental_roic",
    ):
        assert flags[key]["status"] == "ok", key
    assert flags["beneish_m_score"]["status"] == "sin_datos"
    assert flags["beneish_m_score"]["missing_inputs"] == []
    assert flags["beneish_m_score"]["detail"] == (
        "Las metricas ya estan ingeridas; el calculo del M-Score aun no esta implementado."
    )
    assert flags["receivables_inventory_vs_revenue"]["status"] == "sin_datos"
    assert flags["receivables_inventory_vs_revenue"]["missing_inputs"] == []
    assert flags["receivables_inventory_vs_revenue"]["detail"] == (
        "Receivables e inventario ya ingeridos; el calculo del desacople aun no esta implementado."
    )
    assert result["summary"] == {"total": 8, "alertas": 0, "sin_datos": 2, "no_aplica": 0}
    engine.dispose()


def test_lvgi_boundary_exactly_at_threshold_is_ok():
    """LVGI = 1.10 exacto: status 'ok' (el guarda es >, no >=)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    # lev_t = 550/1000 = 0.55; lev_prev = 500/1000 = 0.5 -> ratio 1.10 exacto.
    data.update(
        {
            "total_assets": (1000, 1000),
            "current_liabilities": (150, 150),
            "long_term_debt": (400, 350),
        }
    )
    _seed(db, company, data)
    flag = _flags(db, company)["leverage_drift"]
    assert flag["value"] == pytest.approx(1.10, abs=TWO_PLACES)
    assert flag["status"] == "ok"
    engine.dispose()


def test_gmi_boundary_exactly_at_threshold_is_ok():
    """GMI = 1.05 EXACTO en binario (0.525/0.5: dividir entre 0.5 es exacto):
    status 'ok' (el guarda es >, no >=). Ojo: 0.21/0.2 da 1.0499...8, no vale."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data.update({"gross_profit": (500, 525), "revenue": (1000, 1000)})
    _seed(db, company, data)
    flag = _flags(db, company)["gross_margin_index"]
    assert flag["value"] == 1.05  # igualdad exacta, no aproximada
    assert flag["status"] == "ok"
    engine.dispose()


def test_iroic_zero_is_ok_not_alert():
    """iROIC = 0.0 exacto (NOPAT plano, capital creciendo): 'ok' (guarda <0)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["total_equity"] = (700, 550)  # ic_t 1100, ic_prev 800; NOPAT plano
    data["operating_income"] = (120, 120)  # nopat 96 = 96 -> iROIC = 0
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    assert flag["value"] == pytest.approx(0.0, abs=TWO_PLACES)
    assert flag["status"] == "ok"
    assert flag["threshold"] == 0.0
    engine.dispose()


def test_cash_backing_no_aplica_is_exact_dict():
    """Beneficio neto <= 0: rama no_aplica con dict completo exacto (mata los
    None/XX de label, formula, threshold, inputs y detail de la rama)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["net_income"] = (-50, 70)
    _seed(db, company, data)
    flag = _flags(db, company)["cash_backing"]
    _assert_flag(
        flag,
        key="cash_backing",
        label="Respaldo en caja del beneficio",
        formula="flujo de caja operativo / beneficio neto",
        status="no_aplica",
        value=None,
        threshold=0.5,
        inputs={"net_income": _inp(2024, -50), "operating_cash_flow": _inp(2024, 100)},
        missing=[],
        detail="Beneficio neto no positivo: el ratio no aplica.",
    )
    engine.dispose()


def test_cash_backing_zero_income_is_no_aplica_not_ok():
    """net_income = 0 exactamente: el guarda es <= 0, no < 0: no_aplica
    (con < 0 saldria la rama normal con value None y status ok)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["net_income"] = (0, 70)
    _seed(db, company, data)
    result = compute_red_flags(db, company)
    flag = _flags(db, company)["cash_backing"]
    assert flag["status"] == "no_aplica"
    assert result["summary"]["no_aplica"] == 1
    engine.dispose()


def test_ic_not_grown_branch_is_exact_dict():
    """Capital invertido plano (ic_t == ic_prev): rama 'no_aplica' sin valor
    (no es "ok": el incremental no aplica), detail y threshold exactos."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["total_equity"] = (550, 550)  # ic_t = ic_prev = 800
    data["total_debt"] = (350, 350)
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    _assert_flag(
        flag,
        key="incremental_roic",
        label="ROIC incremental",
        formula=IROIC_FORMULA,
        status="no_aplica",
        value=None,
        threshold=0.0,
        inputs={},
        missing=[],
        detail="El capital invertido no crecio: el incremental no aplica.",
    )
    engine.dispose()


def test_ic_growth_of_exactly_one_computes_value():
    """ic_t - ic_prev = 1: el guarda es <= 0, no <= 1: hay valor computado."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["total_equity"] = (551, 550)  # ic_t 801, ic_prev 800
    data["total_debt"] = (350, 350)
    data["cash_and_equivalents"] = (100, 100)
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    # nopat 120 - 96 = 24; 24 / 1 = 24.0
    assert flag["value"] == pytest.approx(24.0, abs=TWO_PLACES)
    assert flag["status"] == "ok"
    engine.dispose()


def test_invested_capital_subtracts_cash():
    """IC = equity + deuda - caja (no + caja): cajas distintas separan."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["cash_and_equivalents"] = (50, 20)  # ic_t 1050, ic_prev 880
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    # (120 - 96) / (1050 - 880) = 24/170
    assert flag["inputs"]["invested_capital"]["value"] == pytest.approx(1050.0, abs=TWO_PLACES)
    assert flag["inputs"]["invested_capital_prev"]["value"] == pytest.approx(880.0, abs=TWO_PLACES)
    assert flag["value"] == pytest.approx(24 / 170, abs=TWO_PLACES)
    engine.dispose()


def test_pbt_zero_declares_tax_rate_gap():
    """pbt = 0 en ambos ejercicios: NOPAT no computa y el hueco declarado es
    el tipo impositivo, con la lista exacta (mata or/and y is-not-None)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["income_before_tax"] = (0, 0)
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["tipo impositivo efectivo positivo en ambos ejercicios"]
    engine.dispose()


def test_pbt_zero_only_current_year_declares_tax_gap():
    """pbt_t = 0 pero pbt_prev > 0: nopat_t None, nopat_prev computa; el
    hueco sigue siendo el tipo impositivo (mata and por or en el inner if)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["income_before_tax"] = (0, 100)
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["tipo impositivo efectivo positivo en ambos ejercicios"]
    engine.dispose()


def test_pbt_fractional_still_computes():
    """pbt = 0.5 (> 0): el guarda es <= 0, no <= 1: NOPAT computa."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["income_before_tax"] = (0.5, 100)
    data["income_tax_expense"] = (0.1, 20)  # tipo 20%
    data["operating_income"] = (1.25, 120)  # nopat_t = 1.0
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    # (1.0 - 96) / (1000 - 800) = -95/200 = -0.475 -> alerta
    assert flag["value"] == pytest.approx(-0.475, abs=TWO_PLACES)
    assert flag["status"] == "alerta"
    engine.dispose()


def test_missing_tax_only_keeps_metric_name_in_missing():
    """Falta income_tax_expense: missing nombra la metrica, NO se sobrescribe
    con el hueco del tipo impositivo (mata or/and del inner if)."""
    engine, db = _make_db()
    company = _company(db)
    data = {k: v for k, v in BASE.items() if k != "income_tax_expense"}
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["income_tax_expense"]
    engine.dispose()


def test_missing_operating_income_only():
    """Falta operating_income (con pbt/tax presentes): sin_datos con la
    metrica, sin excepcion (mata el `or True` de la guarda de nopat)."""
    engine, db = _make_db()
    company = _company(db)
    data = {k: v for k, v in BASE.items() if k != "operating_income"}
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["operating_income"]
    engine.dispose()


def test_missing_total_debt_only():
    """Falta total_debt (equity y cash presentes): sin_datos, sin TypeError
    (mata and/or de la guarda de _invested)."""
    engine, db = _make_db()
    company = _company(db)
    data = {k: v for k, v in BASE.items() if k != "total_debt"}
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["total_debt"]
    engine.dispose()


def test_shares_prev_one_computes_growth():
    """sh_prev = 1 (no 0): el guarda de division es == 0, no == 1."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["shares_diluted"] = (2, 1)  # +100 % -> alerta
    _seed(db, company, data)
    flag = _flags(db, company)["share_dilution"]
    assert flag["value"] == pytest.approx(1.0, abs=TWO_PLACES)
    assert flag["status"] == "alerta"
    engine.dispose()


def test_sbc_detail_with_revenue_one():
    """revenue = 1: el guarda es != 0, no != 1: el detalle SBC aparece."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["revenue"] = (1, 1)
    data["stock_based_compensation"] = (0.5, 0.4)
    data["gross_profit"] = (0.5, 0.4)
    _seed(db, company, data)
    flag = _flags(db, company)["share_dilution"]
    assert flag["detail"] == "SBC = 50.0% de los ingresos."
    assert flag["inputs"]["revenue"]["value"] == 1.0
    engine.dispose()


def test_sbc_without_revenue_leaves_detail_out():
    """SBC presente pero revenue ausente: la condicion es AND; sin detail y
    sin las claves extra en inputs (mata and->or, que petaria con rev None)."""
    engine, db = _make_db()
    company = _company(db)
    data = {k: v for k, v in BASE.items() if k not in ("revenue", "gross_profit")}
    _seed(db, company, data)
    flag = _flags(db, company)["share_dilution"]
    assert flag["status"] == "ok"
    assert flag["detail"] is None
    assert flag["inputs"] == {
        "shares_diluted": _inp(2024, 103),
        "shares_diluted_prev": _inp(2023, 100),
    }
    engine.dispose()


def test_leverage_partial_missing_names_only_the_gap():
    """long_term_debt con UN ejercicio: missing = ['long_term_debt'] solo
    (mata or->and, is->is not y facts[1] duplicado del comprehension)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data, metrics_2024_only=("long_term_debt",))
    flag = _flags(db, company)["leverage_drift"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["long_term_debt"]
    engine.dispose()


def test_leverage_prev_zero_declares_gap():
    """lev_prev == 0 (cl_prev + ltd_prev = 0): sin_datos con el hueco
    'apalancamiento FYt-1 = 0' (mata or->and y == 0 -> == 1)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["current_liabilities"] = (200, 0)
    data["long_term_debt"] = (400, 0)
    _seed(db, company, data)
    flag = _flags(db, company)["leverage_drift"]
    _assert_flag(
        flag,
        key="leverage_drift",
        label="Deriva de apalancamiento (LVGI)",
        formula=LVGI_FORMULA,
        status="sin_datos",
        value=None,
        threshold=1.10,
        inputs={},
        missing=["apalancamiento FYt-1 = 0"],
        detail=None,
    )
    engine.dispose()


def test_leverage_prev_one_computes():
    """lev_prev == 1 exactamente: el guarda es == 0, no == 1: hay valor."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["total_assets"] = (1200, 500)
    data["current_liabilities"] = (200, 150)
    data["long_term_debt"] = (400, 350)  # lev_prev = 500/500 = 1
    _seed(db, company, data)
    flag = _flags(db, company)["leverage_drift"]
    assert flag["status"] != "sin_datos"
    assert flag["value"] == pytest.approx(0.5, abs=TWO_PLACES)  # 0.5 / 1
    engine.dispose()


def test_gmi_zero_margin_current_year_is_sin_datos():
    """gm_t = 0 (gross_profit 2024 = 0): sin_datos 'margen bruto positivo...'
    (mata <=0 -> <0, que petaria dividiendo, y los and/or del guarda)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["gross_profit"] = (0, 315)
    _seed(db, company, data)
    flag = _flags(db, company)["gross_margin_index"]
    _assert_flag(
        flag,
        key="gross_margin_index",
        label="Deterioro del margen bruto (GMI)",
        formula=GMI_FORMULA,
        status="sin_datos",
        value=None,
        threshold=1.05,
        inputs={},
        missing=["margen bruto positivo en ambos ejercicios"],
        detail=None,
    )
    engine.dispose()


def test_gmi_zero_margin_previous_year_is_sin_datos():
    """gm_prev = 0: mismo hueco (mata or->and: gm_t>0 y gm_prev=0)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["gross_profit"] = (300, 0)
    _seed(db, company, data)
    flag = _flags(db, company)["gross_margin_index"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["margen bruto positivo en ambos ejercicios"]
    engine.dispose()


def test_gmi_revenue_single_year_declares_revenue_gap():
    """revenue con UN ejercicio y gross_profit con dos: sin_datos con
    missing == ['revenue'] (mata and/or de la guarda y del comprehension)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data, metrics_2024_only=("revenue",))
    flag = _flags(db, company)["gross_margin_index"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["revenue"]
    engine.dispose()


def test_gmi_gross_profit_single_year_declares_gap():
    """gross_profit con UN ejercicio y revenue con dos: missing ==
    ['gross_profit'], sin excepcion (mata and->or que petaria con None)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data, metrics_2024_only=("gross_profit",))
    flag = _flags(db, company)["gross_margin_index"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["gross_profit"]
    engine.dispose()


def test_tata_never_mixes_fiscal_years():
    """ni FY2025 + ocf FY2020 + ta FY2019: TATA no mezcla ejercicios; sale
    sin_datos declarando la no coincidencia (ejemplo del auditor)."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "net_income", 2025, 100)
    _fact(db, company, "operating_cash_flow", 2020, 10)
    _fact(db, company, "total_assets", 2019, 190)
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["status"] == "sin_datos"
    assert flag["value"] is None
    assert flag["missing_inputs"] == ["ejercicios fiscales no coincidentes entre metricas"]
    engine.dispose()


def test_tata_at_exact_threshold_is_ok():
    """TATA = 0.10 exacto: 'ok' (el guarda es >, no >=)."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "net_income", 2024, 110)
    _fact(db, company, "operating_cash_flow", 2024, 10)
    _fact(db, company, "total_assets", 2024, 1000)
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["value"] == pytest.approx(0.10, abs=TWO_PLACES)
    assert flag["status"] == "ok"
    engine.dispose()


def test_cash_backing_at_exact_minimum_is_ok():
    """OCF/NI = 0.5 exacto: 'ok' (el guarda es <, no <=)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["operating_cash_flow"] = (40, 90)  # 40/80 = 0.5
    _seed(db, company, data)
    flag = _flags(db, company)["cash_backing"]
    assert flag["value"] == pytest.approx(0.5, abs=TWO_PLACES)
    assert flag["status"] == "ok"
    engine.dispose()


def test_tax_rate_above_cap_uses_cap():
    """Tipo efectivo 0.40 > TAX_RATE_CAP 0.35: NOPAT usa 0.35, no 0.40."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["income_tax_expense"] = (52, 40)  # tipos 0.40 y 0.40
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    # nopat 150*0.65=97.5 vs 120*0.65=78.0; ic 1000/800 -> 19.5/200
    assert flag["inputs"]["nopat"]["value"] == pytest.approx(97.5, abs=TWO_PLACES)
    assert flag["inputs"]["nopat_prev"]["value"] == pytest.approx(78.0, abs=TWO_PLACES)
    assert flag["value"] == pytest.approx(19.5 / 200, abs=TWO_PLACES)
    engine.dispose()


def test_tax_rate_below_cap_uses_actual():
    """Tipo efectivo 0.30 < TAX_RATE_CAP: NOPAT usa el tipo real."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["income_tax_expense"] = (39, 30)  # tipos 0.30 y 0.30
    _seed(db, company, data)
    flag = _flags(db, company)["incremental_roic"]
    # nopat 150*0.70=105 vs 120*0.70=84 -> 21/200
    assert flag["inputs"]["nopat"]["value"] == pytest.approx(105.0, abs=TWO_PLACES)
    assert flag["value"] == pytest.approx(21 / 200, abs=TWO_PLACES)
    engine.dispose()


def test_duplicate_metric_year_winner_is_latest_filed():
    """Dos facts (metrica, ejercicio): gana el mas reciente por filed, de
    forma determinista; sin filed pierde contra con filed."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data)
    _fact(db, company, "net_income", 2024, 999, filed=date(2025, 4, 1))
    # Duplicado mas reciente que el 80 (sin filed): TATA pasa a (999-100)/1200.
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["inputs"]["net_income"]["value"] == 999.0
    assert flag["value"] == pytest.approx((999 - 100) / 1200, abs=TWO_PLACES)
    engine.dispose()


def test_seed_source_facts_are_ignored():
    """source_type 'seed' (y manual/test/dummy/placeholder) no es dato real:
    solo con facts seed, TATA sale sin_datos."""
    engine, db = _make_db()
    company = _company(db)
    for metric in ("net_income", "operating_cash_flow", "total_assets"):
        _fact(db, company, metric, 2024, 100, source_type="seed")
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["net_income", "operating_cash_flow", "total_assets"]
    engine.dispose()


def test_other_tenant_facts_are_ignored():
    """Facts de OTRO tenant no entran: el filtro tenant_id (db.info) los excluye."""
    engine, db = _make_db()
    # Sembrar como tenant 2 (el listener exige writes del tenant activo)...
    db.info["tenant_id"] = 2
    db.add(Tenant(id=2, external_id="t2"))
    company = _company(db)
    for metric in ("net_income", "operating_cash_flow", "total_assets"):
        _fact(db, company, metric, 2024, 100, tenant_id=2)
    db.commit()
    # ...y leer como tenant 1: los facts del tenant 2 no entran.
    db.info["tenant_id"] = 1
    flag = _flags(db, company)["tata_accruals"]
    assert flag["status"] == "sin_datos"
    engine.dispose()


def _seed_nonconsecutive(db, company, *, year_t=2025, year_prev=2019):
    """BASE entera en dos ejercicios NO consecutivos (ejemplo del auditor)."""
    for metric, (value_t, value_prev) in BASE.items():
        _fact(db, company, metric, year_t, value_t)
        _fact(db, company, metric, year_prev, value_prev)
    db.commit()


def test_nonconsecutive_years_declare_gap_in_annual_variation_flags():
    """Datos 2025 y 2019: LVGI, GMI, ROIC incremental y dilucion NO comparan
    como si fueran t y t-1 (seria una variacion de 6 anos con umbral anual):
    los cuatro salen sin_datos con 'ejercicio previo no consecutivo'. TATA y
    cash_backing (un solo ejercicio) computan con 2025."""
    engine, db = _make_db()
    company = _company(db)
    _seed_nonconsecutive(db, company)
    flags = _flags(db, company)
    for key in ("leverage_drift", "gross_margin_index", "incremental_roic", "share_dilution"):
        assert flags[key]["status"] == "sin_datos", key
        assert flags[key]["missing_inputs"] == ["ejercicio previo no consecutivo"], key
        assert flags[key]["value"] is None, key
    assert flags["tata_accruals"]["status"] == "ok"
    assert flags["tata_accruals"]["inputs"]["net_income"]["fiscal_year"] == 2025
    assert flags["cash_backing"]["status"] == "ok"
    engine.dispose()


def test_nonconsecutive_with_gap_in_middle_uses_latest_consecutive_pair():
    """2025, 2024 y 2020: el par alineado es (2025, 2024), no (2025, 2020)."""
    engine, db = _make_db()
    company = _company(db)
    _seed_nonconsecutive(db, company, year_t=2025, year_prev=2020)
    for metric, (value_t, value_prev) in BASE.items():
        _fact(db, company, metric, 2024, value_prev)
    db.commit()
    flags = _flags(db, company)
    assert flags["share_dilution"]["status"] == "ok"
    assert flags["share_dilution"]["inputs"]["shares_diluted"]["fiscal_year"] == 2025
    assert flags["share_dilution"]["inputs"]["shares_diluted_prev"]["fiscal_year"] == 2024
    engine.dispose()


def test_duplicate_same_filed_winner_is_highest_id():
    """Duplicados (metrica, ejercicio) con el MISMO filed: gana el id mayor
    (orden determinista), no el primero insertado."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data)
    _fact(db, company, "net_income", 2024, 111, filed=date(2025, 3, 1))
    _fact(db, company, "net_income", 2024, 222, filed=date(2025, 3, 1))
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["inputs"]["net_income"]["value"] == 222.0
    engine.dispose()


def test_unrelated_metric_is_ignored():
    """Una metrica que el servicio no usa no puede colarse en ningun flag
    (mata el mutante que quita el filtro metric.in_ del select)."""
    engine, db = _make_db()
    company = _company(db)
    _seed(db, company, BASE)
    baseline = _flags(db, company)
    _fact(db, company, "ebitda", 2024, 999999)
    _fact(db, company, "ebitda", 2023, 1)
    db.commit()
    assert _flags(db, company) == baseline
    engine.dispose()


def test_unreported_facts_are_ignored():
    """Un duplicado no reportado (is_reported=False), aunque sea mas reciente
    y con id mayor, nunca gana al reportado (mata el mutante que quita
    is_reported.is_(True) del select)."""
    engine, db = _make_db()
    company = _company(db)
    _seed(db, company, BASE)
    baseline = _flags(db, company)
    _fact(db, company, "net_income", 2024, 999999, filed=date(2026, 1, 1), reported=False)
    _fact(db, company, "net_income", 2023, 999999, filed=date(2026, 1, 1), reported=False)
    db.commit()
    assert _flags(db, company) == baseline
    engine.dispose()


def test_cross_tenant_duplicate_cannot_win():
    """Duplicado de OTRO tenant con filed posterior e id mayor: sin el filtro
    de tenant del select ganaria el (mata el mutante tenant_filters(db,)).
    """
    engine, db = _make_db()
    company = _company(db)
    _seed(db, company, BASE)
    db.info["tenant_id"] = 2
    db.add(Tenant(id=2, external_id="u"))
    _fact(db, company, "net_income", 2024, 999999, filed=date(2026, 1, 1), tenant_id=2)
    db.commit()  # el listener exige tenant 2 activo al persistir filas de tenant 2
    db.info["tenant_id"] = 1
    assert _flags(db, company)["tata_accruals"]["inputs"]["net_income"]["value"] == 80.0
    engine.dispose()


def test_filed_fact_wins_over_null_filed():
    """Entre duplicados, el que TIENE filed gana al que no (filed.is_(None)
    ordena los nulos al final), aunque el nulo tenga id mayor."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data)
    _fact(db, company, "net_income", 2024, 111, filed=date(2025, 3, 1))
    _fact(db, company, "net_income", 2024, 222)
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["inputs"]["net_income"]["value"] == 111.0
    engine.dispose()


def test_query_fails_closed_without_tenant_context(monkeypatch):
    """Sin tenant en la sesion y con auth obligatoria, el select levanta en
    vez de leer todos los tenants (fail-closed via tenant_filters)."""
    from types import SimpleNamespace

    monkeypatch.setattr(
        "app.core.tenancy.get_settings",
        lambda: SimpleNamespace(research_auth_required=True, is_production=False),
    )
    engine, db = _make_db()
    company = _company(db)
    _seed(db, company, BASE)
    del db.info["tenant_id"]
    with pytest.raises(RuntimeError, match="Tenant context is required"):
        compute_red_flags(db, company)
    engine.dispose()


def test_older_consecutive_pair_declares_notice_in_detail():
    """BASE en 2025, 2020 y 2019: el par consecutivo usable es (2020, 2019),
    no el mas reciente. Los flags de variacion computan con ese par y lo
    DECLARAN en detail (avisar en vez de ocultar)."""
    engine, db = _make_db()
    company = _company(db)
    for metric, (value_t, value_prev) in BASE.items():
        _fact(db, company, metric, 2025, value_t)
        _fact(db, company, metric, 2020, value_t)
        _fact(db, company, metric, 2019, value_prev)
    db.commit()
    flags = _flags(db, company)
    for key in ("leverage_drift", "gross_margin_index", "incremental_roic", "share_dilution"):
        assert flags[key]["status"] in ("ok", "alerta"), key
        assert "Aviso: FY 2025 sin ejercicio previo consecutivo" in (flags[key]["detail"] or ""), key
        assert "FY 2020" in flags[key]["detail"], key
    # Nota EXACTA en LVGI (sin anadido SBC): mata year_t - 1 -> + 1 / - 2.
    assert flags["leverage_drift"]["detail"] == (
        "Aviso: FY 2025 sin ejercicio previo consecutivo; calculado con FY 2020 y FY 2019."
    )
    assert flags["share_dilution"]["inputs"]["shares_diluted"]["fiscal_year"] == 2020
    assert flags["share_dilution"]["inputs"]["shares_diluted_prev"]["fiscal_year"] == 2019
    engine.dispose()


def test_latest_filed_wins_even_with_lower_id():
    """Orden cruzado: el duplicado con filed MAS RECIENTE gana aunque tenga
    id MENOR (se inserto antes). Mata filed.desc->asc/None: sin esa clave
    ganaria el id mayor, que es el filed antiguo."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    _seed(db, company, data)
    _fact(db, company, "net_income", 2024, 111, filed=date(2025, 6, 1))
    _fact(db, company, "net_income", 2024, 222, filed=date(2025, 3, 1))
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["inputs"]["net_income"]["value"] == 111.0
    engine.dispose()


def test_latest_fiscal_year_wins_even_when_inserted_first():
    """Orden cruzado temporal: el ejercicio mas reciente gana aunque sus
    facts se insertaran ANTES que los del previo. Mata
    fiscal_year.desc->None: sin esa clave el orden de insercion mandaria."""
    engine, db = _make_db()
    company = _company(db)
    for metric, (value_t, value_prev) in BASE.items():
        _fact(db, company, metric, 2023, value_prev)
    for metric, (value_t, value_prev) in BASE.items():
        _fact(db, company, metric, 2024, value_t)
    db.commit()
    flag = _flags(db, company)["tata_accruals"]
    assert flag["inputs"]["net_income"]["fiscal_year"] == 2024
    assert flag["inputs"]["net_income"]["value"] == 80.0
    engine.dispose()


def test_dilution_nonconsecutive_branch_is_exact_dict():
    """Dilucion sin par consecutivo: dict EXACTO de la rama (mata los XX/
    None/mayusculas de label y formula del flag sin_datos)."""
    engine, db = _make_db()
    company = _company(db)
    _seed_nonconsecutive(db, company)
    flag = _flags(db, company)["share_dilution"]
    _assert_flag(
        flag,
        key="share_dilution",
        label="Dilucion por acciones (SBC)",
        formula="acciones diluidas FYt / FYt-1 - 1",
        status="sin_datos",
        value=None,
        threshold=0.03,
        inputs={},
        missing=["ejercicio previo no consecutivo"],
        detail=None,
    )
    engine.dispose()


def test_dilution_zero_prev_shares_is_sin_datos_not_ok():
    """shares_diluted FYt-1 = 0: hueco de ingesta declarado como sin_datos
    (un "ok" con value None diria que se calculo y no es verdad)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["shares_diluted"] = (100, 0)
    _seed(db, company, data)
    flag = _flags(db, company)["share_dilution"]
    _assert_flag(
        flag,
        key="share_dilution",
        label="Dilucion por acciones (SBC)",
        formula="acciones diluidas FYt / FYt-1 - 1",
        status="sin_datos",
        value=None,
        threshold=0.03,
        inputs={},
        missing=["shares_diluted FYt-1 = 0"],
        detail=None,
    )
    engine.dispose()


def test_cash_backing_below_threshold_is_alerta():
    """OCF/beneficio por debajo de 0.5: status EXACTAMENTE "alerta" (mata
    XXalertaXX/ALERTA y las degradaciones del guarda and a and False o a
    value is None, que dejan el flag siempre en ok)."""
    engine, db = _make_db()
    company = _company(db)
    data = dict(BASE)
    data["operating_cash_flow"] = (30, 100)
    _seed(db, company, data)
    flag = _flags(db, company)["cash_backing"]
    assert flag["status"] == "alerta"
    assert flag["value"] == pytest.approx(30 / 80, abs=TWO_PLACES)
    engine.dispose()


def test_dilution_uses_most_recent_consecutive_pair_not_oldest():
    """Con DOS pares consecutivos (2025-2024 y 2020-2019) gana el mas
    reciente. Mata sorted(reverse=True)->False/None: en orden ascendente el
    bucle encontraria primero el par antiguo."""
    engine, db = _make_db()
    company = _company(db)
    _seed(
        db,
        company,
        BASE,
        extra=[("shares_diluted", 2020, 999), ("shares_diluted", 2019, 998)],
    )
    flag = _flags(db, company)["share_dilution"]
    assert flag["inputs"]["shares_diluted"]["fiscal_year"] == 2024
    assert flag["inputs"]["shares_diluted_prev"]["fiscal_year"] == 2023
    engine.dispose()


def test_cash_backing_declares_only_the_truly_missing_metric():
    """Mutante years_needed 1->2 en cash_backing: con beneficio presente un
    ejercicio y caja ausente, el hueco declarado es SOLO operating_cash_flow;
    con 2 declararia net_income ausente teniendolo (mentira en la declaracion)."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "net_income", 2024, 100)
    db.commit()
    flag = _flags(db, company)["cash_backing"]
    assert flag["status"] == "sin_datos"
    assert flag["missing_inputs"] == ["operating_cash_flow"]
    engine.dispose()
