"""Motor de red flags contables (checklist Nico, 7-dic-2026): cada flag con
formula, fuente y huecos declarados; nunca un 0 inventado."""

from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import companies as companies_module
from app.core.database import _scope_tenant_queries, get_db
from app.models.entities import Base, Company, FinancialFact, Tenant
from app.services.red_flags_service import compute_red_flags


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


def _fact(db, company, metric, year, value, filed=None):
    fact = FinancialFact(
        tenant_id=1,
        company_id=company.id,
        metric=metric,
        value=Decimal(str(value)),
        unit="USD",
        period=f"FY{year}",
        fiscal_year=year,
        source_type="SEC",
        filed=filed,
    )
    db.add(fact)
    return fact


def _full_two_years(db, company, *, ni_t, ocf_t, ta_t, ni_prev, ocf_prev, ta_prev):
    """Juego completo de dos ejercicios para todos los flags computables."""
    data = {
        "net_income": (ni_t, ni_prev),
        "operating_cash_flow": (ocf_t, ocf_prev),
        "total_assets": (ta_t, ta_prev),
        "revenue": (1000, 900),
        "gross_profit": (300, 315),  # margen 30% vs 35% -> GMI ~1.167 alerta
        "shares_diluted": (103, 100),  # +3% exacto -> NO alerta (>3%)
        "current_liabilities": (200, 150),
        "long_term_debt": (400, 250),
        "operating_income": (150, 120),
        "income_before_tax": (130, 100),
        "income_tax_expense": (26, 20),  # tipo 20%
        "total_equity": (600, 550),
        "total_debt": (500, 350),
        "cash_and_equivalents": (100, 100),
        "stock_based_compensation": (30, 25),
    }
    for metric, (value_t, value_prev) in data.items():
        _fact(db, company, metric, 2024, value_t, filed=date(2025, 3, 1) if metric == "net_income" else None)
        _fact(db, company, metric, 2023, value_prev)
    db.commit()


def _flags_by_key(result):
    return {flag["key"]: flag for flag in result["flags"]}


def test_all_flags_computed_with_formula_and_sources():
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    result = compute_red_flags(db, company)
    flags = _flags_by_key(result)

    # TATA = (80-100)/1200 = -0.0167 -> ok
    assert flags["tata_accruals"]["status"] == "ok"
    assert abs(flags["tata_accruals"]["value"] - (-20 / 1200)) < 1e-9
    assert flags["tata_accruals"]["label"] == "Devengos totales sobre activos (TATA)"
    assert flags["tata_accruals"]["threshold"] == 0.10
    assert flags["tata_accruals"]["inputs"]["net_income"] == {
        "fiscal_year": 2024,
        "value": 80.0,
        "source": "SEC",
        "filed": "2025-03-01",
    }
    assert flags["tata_accruals"]["formula"]

    # Respaldo caja: 100/80 = 1.25 -> ok
    assert flags["cash_backing"]["status"] == "ok"
    assert abs(flags["cash_backing"]["value"] - 1.25) < 1e-9

    # Dilucion: +3.0% exacto, umbral >3% -> ok
    assert flags["share_dilution"]["status"] == "ok"
    assert abs(flags["share_dilution"]["value"] - 0.03) < 1e-9
    assert "SBC = 3.0%" in flags["share_dilution"]["detail"]

    # LVGI: ((200+400)/1200) / ((150+250)/1100) = 0.5 / 0.3636 = 1.375 -> alerta
    assert flags["leverage_drift"]["status"] == "alerta"
    assert abs(flags["leverage_drift"]["value"] - 1.375) < 1e-9

    # GMI: (315/900)/(300/1000) = 0.35/0.30 = 1.1667 -> alerta
    assert flags["gross_margin_index"]["status"] == "alerta"

    # iROIC: NOPAT 150*0.8=120 vs 120*0.8=96; IC 1000 vs 800; (24)/(200)=0.12 -> ok
    assert flags["incremental_roic"]["status"] == "ok"
    assert abs(flags["incremental_roic"]["value"] - 0.12) < 1e-9

    # Beneish y AR/inventario: huecos declarados, no ceros
    assert flags["beneish_m_score"]["status"] == "sin_datos"
    assert flags["beneish_m_score"]["value"] is None
    assert any("accounts_receivable" in m for m in flags["beneish_m_score"]["missing_inputs"])
    assert flags["receivables_inventory_vs_revenue"]["status"] == "sin_datos"
    assert result["summary"]["alertas"] == 2
    engine.dispose()


def test_missing_inputs_declared_never_zero():
    engine, db = _make_db()
    company = _company(db)
    # Solo ingresos: todo lo demas sin_datos, y ningun flag inventa valor 0.
    _fact(db, company, "revenue", 2024, 1000)
    _fact(db, company, "revenue", 2023, 900)
    db.commit()
    result = compute_red_flags(db, company)
    for flag in result["flags"]:
        if flag["status"] == "sin_datos":
            assert flag["value"] is None
            assert flag["missing_inputs"], flag["key"]
    flags = _flags_by_key(result)
    assert flags["tata_accruals"]["status"] == "sin_datos"
    assert set(flags["tata_accruals"]["missing_inputs"]) == {
        "net_income",
        "operating_cash_flow",
        "total_assets",
    }
    engine.dispose()


def test_negative_income_cash_backing_not_applicable():
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=-50, ocf_t=10, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["cash_backing"]["status"] == "no_aplica"
    assert flags["cash_backing"]["value"] is None
    assert "no positivo" in flags["cash_backing"]["detail"]
    engine.dispose()


def test_incremental_roic_alert_when_growth_destroys_value():
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    # NOPAT cae: oi_t 100 (nopat 80) vs oi_prev 120 (nopat 96); IC crece -> iROIC < 0.
    db.query(FinancialFact).filter_by(metric="operating_income", fiscal_year=2024).update(
        {"value": Decimal("100")}
    )
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["incremental_roic"]["status"] == "alerta"
    assert flags["incremental_roic"]["value"] < 0
    engine.dispose()


def test_red_flags_route():
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    app = FastAPI()
    app.include_router(companies_module.router, prefix="/api/companies")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    payload = client.get("/api/companies/AAA/red-flags").json()
    assert payload["ticker"] == "AAA"
    assert payload["summary"]["total"] == len(payload["flags"])
    assert client.get("/api/companies/NOPE/red-flags").status_code == 404
    engine.dispose()


def test_red_flags_route_no_filtra_facts_de_otro_tenant():
    """Aislamiento de tenant en la ruta: la empresa es compartida (dato de
    mercado), pero los FinancialFact son del tenant. Los hechos del tenant 2
    (que dispararian alertas) no pueden aparecer en una respuesta del tenant 1,
    ni al reves."""
    engine, db = _make_db()
    db.add(Tenant(id=2, external_id="t2"))
    company = _company(db)
    db.commit()
    # Los hechos del tenant 2 se siembran con una sesion DEL tenant 2: el
    # guard de escritura impide cross-tenant writes (database.py before_flush).
    db2 = sessionmaker(engine)()
    db2.info["tenant_id"] = 2
    for metric, (value_t, value_prev) in {
        "net_income": (80, 70),
        "operating_cash_flow": (100, 90),
        "total_assets": (1200, 1100),
        "revenue": (1000, 900),
        "gross_profit": (300, 315),
    }.items():
        for year, value in ((2025, value_t), (2024, value_prev)):
            fact = FinancialFact(
                tenant_id=2,
                company_id=company.id,
                metric=metric,
                value=Decimal(str(value)),
                unit="USD",
                period=f"FY{year}",
                fiscal_year=year,
                source_type="SEC",
            )
            db2.add(fact)
    db2.commit()
    db2.close()
    app = FastAPI()
    app.include_router(companies_module.router, prefix="/api/companies")
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    payload = client.get("/api/companies/AAA/red-flags").json()
    assert payload["ticker"] == "AAA"
    # Con la sesion en tenant 1 (sin hechos), nada de lo del tenant 2 se asoma:
    # ni un valor, ni una alerta; todo sin_datos declarado.
    assert payload["summary"]["alertas"] == 0
    assert payload["summary"]["sin_datos"] == payload["summary"]["total"]
    # Control positivo: con sesion del tenant 2 los hechos si aparecen (la
    # siembra es real; lo que los oculta arriba es el scope, no un fallo de seed).
    db2 = sessionmaker(engine)()
    db2.info["tenant_id"] = 2
    own = compute_red_flags(db2, company)
    assert own["summary"]["alertas"] >= 1
    db2.close()
    engine.dispose()


def test_red_flags_aislamiento_sin_listener_capa_explicita_sola():
    """Nota A2 (#7096): el test de ruta fija listener + filtro explicito
    combinados. Este desactiva el listener do_orm_execute y verifica que la
    capa explicita (tenant_filters en la query del servicio) basta sola."""
    engine, db = _make_db()
    db.add(Tenant(id=2, external_id="t2"))
    company = _company(db)
    db.commit()
    db2 = sessionmaker(engine)()
    db2.info["tenant_id"] = 2
    for metric, (value_t, value_prev) in {
        "net_income": (80, 70),
        "operating_cash_flow": (100, 90),
        "total_assets": (1200, 1100),
        "revenue": (1000, 900),
        "gross_profit": (300, 315),
    }.items():
        for year, value in ((2025, value_t), (2024, value_prev)):
            db2.add(
                FinancialFact(
                    tenant_id=2,
                    company_id=company.id,
                    metric=metric,
                    value=Decimal(str(value)),
                    unit="USD",
                    period=f"FY{year}",
                    fiscal_year=year,
                    source_type="SEC",
                )
            )
    db2.commit()
    db2.close()
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        payload = compute_red_flags(db, company)
        assert payload["summary"]["alertas"] == 0
        assert payload["summary"]["sin_datos"] == payload["summary"]["total"]
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)
    engine.dispose()


def test_quarterly_facts_are_excluded_from_annual_pairs():
    """Un FY suelto trimestral NO cuenta como ejercicio anual: con solo un FY
    anual + un Q4, la dilucion queda sin_datos (falta el segundo anual)."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "shares_diluted", 2024, 110)
    q4 = _fact(db, company, "shares_diluted", 2023, 100)
    q4.fiscal_quarter = "Q4"
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["share_dilution"]["status"] == "sin_datos"
    engine.dispose()


def test_ratio_with_zero_denominator_is_none_not_crash():
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    db.query(FinancialFact).filter_by(metric="total_assets", fiscal_year=2024).update({"value": Decimal("0")})
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["tata_accruals"]["value"] is None
    assert flags["tata_accruals"]["status"] == "ok"
    engine.dispose()


def test_ratio_with_denominator_one_is_exact():
    """OCF/NI con NI=1: el valor es el propio OCF, ni None ni redondeo."""
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=1, ocf_t=80, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["cash_backing"]["value"] == 80.0
    assert flags["cash_backing"]["status"] == "ok"
    engine.dispose()


def test_single_annual_year_degrades_to_sin_datos():
    """Una metrica con UN solo ejercicio anual: par (t, None), sin excepcion."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "shares_diluted", 2024, 110)
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["share_dilution"]["status"] == "sin_datos"
    assert flags["share_dilution"]["value"] is None
    engine.dispose()


def test_fy_marker_counts_as_annual():
    """fiscal_quarter="FY" (y variantes de caja) es ejercicio anual: la
    dilucion se calcula con el y vale 110/100-1 = 10% -> alerta."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "shares_diluted", 2024, 110)
    fy = _fact(db, company, "shares_diluted", 2023, 100)
    fy.fiscal_quarter = "FY"
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["share_dilution"]["status"] == "alerta"
    assert abs(flags["share_dilution"]["value"] - 0.10) < 1e-9
    engine.dispose()


def test_lowercase_annual_marker_counts_as_annual():
    """fiscal_quarter="annual" en minusculas tambien es ejercicio anual:
    _is_annual hace .upper() antes de comparar."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "shares_diluted", 2024, 110)
    fy = _fact(db, company, "shares_diluted", 2023, 100)
    fy.fiscal_quarter = "annual"
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["share_dilution"]["status"] == "alerta"
    assert abs(flags["share_dilution"]["value"] - 0.10) < 1e-9
    engine.dispose()


def test_partial_missing_input_still_sin_datos():
    """Con UN solo input ausente (aqui operating_cash_flow), TATA debe salir
    sin_datos igualmente: el guarda es OR, no AND."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "net_income", 2024, 100)
    _fact(db, company, "net_income", 2023, 90)
    _fact(db, company, "total_assets", 2024, 1000)
    _fact(db, company, "total_assets", 2023, 950)
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["tata_accruals"]["status"] == "sin_datos"
    assert flags["tata_accruals"]["missing_inputs"] == ["operating_cash_flow"]
    engine.dispose()


def test_sin_datos_flag_keeps_label_formula_and_threshold():
    """El flag sin_datos conserva etiqueta, formula y umbral: el aviso debe
    ser completo aunque falten datos."""
    engine, db = _make_db()
    company = _company(db)
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    flag = flags["tata_accruals"]
    assert flag["status"] == "sin_datos"
    assert flag["label"] == "Devengos totales sobre activos (TATA)"
    assert flag["formula"] == "(beneficio neto - flujo de caja operativo) / activos totales"
    assert flag["threshold"] == 0.10
    engine.dispose()


def test_other_company_facts_do_not_leak():
    """Los facts de OTRA empresa no entran en el calculo (filtro company_id):
    BBB tiene net_income y AAA no; si el filtro company_id desapareciera,
    TATA de AAA se computaria con el dato de BBB en vez de salir sin_datos."""
    engine, db = _make_db()
    company = _company(db, "AAA")
    other = _company(db, "BBB")
    _full_two_years(db, other, ni_t=900, ocf_t=100, ta_t=1000, ni_prev=800, ocf_prev=100, ta_prev=950)
    # AAA tiene todo MENOS net_income.
    for metric, cur, prev in (
        ("operating_cash_flow", 95, 80),
        ("total_assets", 1000, 950),
        ("revenue", 1000, 900),
        ("gross_profit", 300, 315),
        ("shares_diluted", 103, 100),
        ("current_liabilities", 200, 150),
        ("current_assets", 400, 380),
        ("total_equity", 600, 590),
        ("long_term_debt", 100, 110),
        ("operating_income", 150, 140),
        ("income_before_tax", 120, 110),
        ("income_tax_expense", 30, 28),
        ("stock_based_compensation", 5, 5),
        ("depreciation_amortization", 10, 10),
        ("cash_and_equivalents", 50, 45),
        ("total_debt", 300, 310),
    ):
        _fact(db, company, metric, 2024, cur)
        _fact(db, company, metric, 2023, prev)
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["tata_accruals"]["status"] == "sin_datos"
    assert flags["tata_accruals"]["missing_inputs"] == ["net_income"]
    engine.dispose()


def test_unreported_facts_are_excluded():
    """is_reported=False no cuenta: solo entran facts reportados."""
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=100, ocf_t=95, ta_t=1000, ni_prev=90, ocf_prev=80, ta_prev=950)
    # Un FY mas reciente NO reportado: si el filtro is_reported cae, el par
    # anual pasaria a ser 2025/2024 y el valor cambiaria.
    fake = _fact(db, company, "net_income", 2025, 9999)
    fake.is_reported = False
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert abs(flags["tata_accruals"]["value"] - (100 - 95) / 1000) < 1e-9
    inputs = flags["tata_accruals"]["inputs"]
    assert inputs["net_income"]["fiscal_year"] == 2024
    engine.dispose()


def test_incremental_roic_sin_datos_tax_declares_exact_label_formula_and_threshold():
    """Pin del flag incremental_roic sin_datos (tipo impositivo no positivo):
    el texto que ve el usuario (etiqueta, formula, missing) y el umbral son
    contrato del API; una capitalizacion o texto distinto es un cambio real."""
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    # Resultado antes de impuestos negativo en 2024 -> NOPAT no computable.
    db.query(FinancialFact).filter_by(metric="income_before_tax", fiscal_year=2024).update(
        {"value": Decimal("-5")}
    )
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    flag = flags["incremental_roic"]
    assert flag["status"] == "sin_datos"
    assert flag["value"] is None
    assert flag["label"] == "ROIC incremental"
    assert flag["formula"] == "(NOPATt - NOPATt-1) / (capital invertido t - t-1)"
    assert flag["missing_inputs"] == ["tipo impositivo efectivo positivo en ambos ejercicios"]
    assert flag["threshold"] == 0.0
    engine.dispose()


def test_incremental_roic_no_aplica_when_invested_capital_does_not_grow():
    """Pin de la rama no_aplica: capital invertido sin crecer -> el incremental
    no aplica, con detail y umbral declarados y valor None (nunca un 0 falso)."""
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    # IC 2024 = 100+500-100 = 500 <= IC 2023 = 550+350-100 = 800.
    db.query(FinancialFact).filter_by(metric="total_equity", fiscal_year=2024).update(
        {"value": Decimal("100")}
    )
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    flag = flags["incremental_roic"]
    assert flag["status"] == "no_aplica"
    assert flag["value"] is None
    assert flag["label"] == "ROIC incremental"
    assert flag["formula"] == "(NOPATt - NOPATt-1) / (capital invertido t - t-1)"
    assert flag["threshold"] == 0.0
    assert flag["detail"] == "El capital invertido no crecio: el incremental no aplica."
    engine.dispose()


def test_incremental_roic_no_aplica_boundary_equal_invested_capital():
    """Borde ic_t - ic_prev == 0: el incremental no aplica (<= 0), y un
    operador < en su lugar dividiria por cero en la rama de calculo."""
    engine, db = _make_db()
    company = _company(db)
    _full_two_years(db, company, ni_t=80, ocf_t=100, ta_t=1200, ni_prev=70, ocf_prev=90, ta_prev=1100)
    # IC 2024 = 400+500-100 = 800 == IC 2023 = 550+350-100 = 800.
    db.query(FinancialFact).filter_by(metric="total_equity", fiscal_year=2024).update(
        {"value": Decimal("400")}
    )
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    flag = flags["incremental_roic"]
    assert flag["status"] == "no_aplica"
    assert flag["value"] is None
    assert flag["detail"] == "El capital invertido no crecio: el incremental no aplica."
    engine.dispose()


def test_non_finite_fact_value_is_sin_datos_not_inf():
    """Un valor no finito persistido (fuente corrupta) no es dato: el flag sale
    sin_datos, nunca con value inf/NaN."""
    engine, db = _make_db()
    company = _company(db)
    _fact(db, company, "shares_diluted", 2024, float("inf"))
    _fact(db, company, "shares_diluted", 2023, 100)
    db.commit()
    flags = _flags_by_key(compute_red_flags(db, company))
    assert flags["share_dilution"]["status"] == "sin_datos"
    assert flags["share_dilution"]["value"] is None
    engine.dispose()
