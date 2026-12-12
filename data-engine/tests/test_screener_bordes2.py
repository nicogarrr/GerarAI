"""Segunda tanda de bordes de screener_service: guardas puras de SafeFormula,
guardas de CustomMetricService.create, create_screen/claim_screen_name, poda
del cache de cobertura, re-run que desactiva matches (con alertas DESACTIVADAS:
el camino ReviewAlertService.emit_alert queda fuera de alcance a proposito),
run() con definicion rota, y helpers estaticos.
"""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    CalculatedMetric,
    Company,
    CustomMetricDefinition,
    FinancialFact,
    SavedScreenMatch,
    Tenant,
)
from app.services import screener_service as screener_module
from app.services.screener_service import (
    CustomMetricService,
    Observation,
    SafeFormula,
    ScreenerService,
)


def _company(ticker: str) -> Company:
    return Company(
        ticker=ticker,
        name=f"{ticker} Co",
        exchange="TEST",
        currency="USD",
        sector="Test",
        industry="Test",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )


def _db_with_tenant(external_id: str = "bordes2"):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    tenant = Tenant(external_id=external_id, name=external_id)
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    return engine, db, tenant


def test_formula_demasiado_larga_rechazada():
    with pytest.raises(ValueError, match="supera los 1000 caracteres"):
        SafeFormula("1+" * 500 + "1")


def test_constante_no_numerica_rechazada():
    with pytest.raises(ValueError, match="Solo se admiten constantes numéricas"):
        SafeFormula("'abc'")


def test_nombre_de_metrica_invalido_rechazado():
    with pytest.raises(ValueError, match="Nombre de métrica no válido: Foo"):
        SafeFormula("Foo")


def test_operador_binario_no_permitido_rechazado():
    with pytest.raises(ValueError, match="Operador de fórmula no permitido"):
        SafeFormula("pe_ratio << 1")


def test_operador_unario_no_permitido_rechazado():
    with pytest.raises(ValueError, match="Operador unario de fórmula no permitido"):
        SafeFormula("~pe_ratio")


def test_kwargs_no_admitidos():
    with pytest.raises(ValueError, match="no admite argumentos con nombre"):
        SafeFormula("min(pe_ratio, otro=1)")


def test_elemento_compare_no_permitido():
    with pytest.raises(ValueError, match="Elemento de fórmula Compare no permitido"):
        SafeFormula("pe_ratio < 5")


def test_literal_infinito_marca_fuera_de_rango_y_evaluacion_no_finita():
    formula = SafeFormula("1e999")
    assert formula.out_of_range is True
    with pytest.raises(ValueError, match="fuera de rango"):
        SafeFormula.reject_out_of_range("1e999")
    with pytest.raises(ValueError, match="resultado de la fórmula no es finito"):
        formula.evaluate({})


def test_literal_cero_por_notacion_cientifica_marca_fuera_de_rango():
    assert SafeFormula("1e-400").out_of_range is True


def test_exponente_sobre_el_limite_rechazado():
    with pytest.raises(ValueError, match="exponente de la fórmula supera el límite seguro"):
        SafeFormula("pe_ratio ** 11").evaluate({"pe_ratio": Decimal("2")})


def test_metric_key_no_snake_case_rechazada():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        with pytest.raises(ValueError, match="lower-case snake_case"):
            CustomMetricService().create(
                db,
                metric_key="ROIC Spread",
                name="x",
                formula="roic - wacc",
                unit="decimal",
                description="",
            )


def test_metrica_autorreferente_rechazada():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        with pytest.raises(ValueError, match="no puede referirse a sí misma"):
            CustomMetricService().create(
                db,
                metric_key="roic_spread",
                name="x",
                formula="roic_spread + 1",
                unit="decimal",
                description="",
            )


def test_nueva_version_desactiva_la_definicion_anterior():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        service = CustomMetricService()
        first = service.create(
            db,
            metric_key="roic_spread",
            name="v1",
            formula="roic - wacc",
            unit="decimal",
            description="",
        )
        second = service.create(
            db,
            metric_key="ROIC_SPREAD",
            name="v2",
            formula="roic + wacc",
            unit="decimal",
            description="",
        )
        assert second.version == 2
        assert first.active is False
        assert second.active is True


def test_filtro_sin_criterios_rechazado():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        with pytest.raises(ValueError, match="al menos un criterio"):
            ScreenerService().create_screen(
                db,
                name="Value",
                description="",
                criteria=[],
                ranking_formula=None,
                ranking_direction="desc",
                alerts_enabled=False,
            )


def test_ranking_direction_invalida_rechazada():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        with pytest.raises(ValueError, match="must be asc or desc"):
            ScreenerService().create_screen(
                db,
                name="Value",
                description="",
                criteria=[{"left": "1", "operator": ">", "right": "0"}],
                ranking_formula=None,
                ranking_direction="sideways",
                alerts_enabled=False,
            )


def test_nombre_vacio_rechazado():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        with pytest.raises(ValueError, match="El nombre no puede estar vacío"):
            ScreenerService().claim_screen_name(db, "   ")


def test_nombre_activo_duplicado_choca():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        service = ScreenerService()
        service.create_screen(
            db,
            name="Value",
            description="",
            criteria=[{"left": "1", "operator": ">", "right": "0"}],
            ranking_formula=None,
            ranking_direction="desc",
            alerts_enabled=False,
        )
        with pytest.raises(ValueError, match="Ya existe un filtro con ese nombre"):
            service.claim_screen_name(db, "Value")


def test_nombre_archivado_se_renombra_y_se_reusa():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        service = ScreenerService()
        screen = service.create_screen(
            db,
            name="Value",
            description="",
            criteria=[{"left": "1", "operator": ">", "right": "0"}],
            ranking_formula=None,
            ranking_direction="desc",
            alerts_enabled=False,
        )
        screen.active = False
        db.commit()
        screen_id = screen.id
        claimed = service.claim_screen_name(db, "Value")
        assert claimed == "Value"
        db.refresh(screen)
        assert screen.name == f"Value [archivado #{screen_id}]"


def test_nombre_propio_excluido_no_choca():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        service = ScreenerService()
        screen = service.create_screen(
            db,
            name="Value",
            description="",
            criteria=[{"left": "1", "operator": ">", "right": "0"}],
            ranking_formula=None,
            ranking_direction="desc",
            alerts_enabled=False,
        )
        claimed = service.claim_screen_name(db, "Value", exclude_id=screen.id)
        assert claimed == "Value"


def test_carrera_de_nombre_duplicado_se_traduce_a_value_error(monkeypatch):
    _engine, db, _tenant = _db_with_tenant()

    def commit_roto(self):
        raise IntegrityError("INSERT INTO saved_screens", {}, Exception("uq_saved_screen_tenant_name"))

    with db:
        monkeypatch.setattr(Session, "commit", commit_roto)
        with pytest.raises(ValueError, match="Ya existe un filtro con ese nombre"):
            ScreenerService().create_screen(
                db,
                name="Value",
                description="",
                criteria=[{"left": "1", "operator": ">", "right": "0"}],
                ranking_formula=None,
                ranking_direction="desc",
                alerts_enabled=False,
            )
        monkeypatch.undo()
        db.rollback()


def test_cache_de_cobertura_se_poda_con_mas_de_128_tenants():
    _engine, db, tenant = _db_with_tenant("tenant-podado")
    snapshot = dict(screener_module._METRIC_COVERAGE_CACHE)
    try:
        screener_module._METRIC_COVERAGE_CACHE.clear()
        for i in range(129):
            screener_module._METRIC_COVERAGE_CACHE[f"tenant-{i}"] = (0.0, [])
        with db:
            ScreenerService().metric_coverage(db)
        assert len(screener_module._METRIC_COVERAGE_CACHE) == 1
        assert tenant.id in screener_module._METRIC_COVERAGE_CACHE
    finally:
        screener_module._METRIC_COVERAGE_CACHE.clear()
        screener_module._METRIC_COVERAGE_CACHE.update(snapshot)


def test_match_obsoleto_se_desactiva_en_el_siguiente_run():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        service = ScreenerService()
        company = _company("CMPD")
        db.add(company)
        db.flush()
        metric = CalculatedMetric(
            company_id=company.id,
            metric="roic",
            value=Decimal("0.18"),
            unit="decimal",
            period="FY2025",
            fiscal_year=2025,
            status="ok",
            definition_version="test-v1",
            formula="roic",
            source_fact_ids=[],
            calculation_trace={},
            confidence=Decimal("0.9"),
        )
        db.add(metric)
        screen = service.create_screen(
            db,
            name="Calidad",
            description="",
            criteria=[{"left": "roic", "operator": ">", "right": "0.05"}],
            ranking_formula=None,
            ranking_direction="desc",
            alerts_enabled=False,
        )
        first = service.run_saved(db, screen)
        assert first["new_match_company_ids"] == [company.id]
        match = db.scalar(select(SavedScreenMatch).where(SavedScreenMatch.saved_screen_id == screen.id))
        assert match.active is True

        metric.value = Decimal("0.01")
        db.commit()
        second = service.run_saved(db, screen)
        assert second["new_match_company_ids"] == []
        db.refresh(match)
        assert match.active is False


def test_run_ignora_definicion_de_metrica_con_formula_rota():
    _engine, db, tenant = _db_with_tenant()
    with db:
        db.add(
            CustomMetricDefinition(
                tenant_id=tenant.id,
                metric_key="rota",
                name="Rota",
                formula="a << b",
                unit="decimal",
                description="",
                version=1,
                active=True,
                metadata_={},
            )
        )
        db.commit()
        response = ScreenerService().run(
            db,
            criteria=[{"left": "1", "operator": ">", "right": "0"}],
        )
        assert response["results"] == []


def test_observations_combina_metricas_calculadas_y_facts():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        company = _company("OBS")
        db.add(company)
        db.flush()
        db.add(
            CalculatedMetric(
                company_id=company.id,
                metric="roic",
                value=Decimal("0.18"),
                unit="decimal",
                period="FY2025",
                fiscal_year=2025,
                status="ok",
                definition_version="test-v1",
                formula="roic",
                source_fact_ids=[],
                calculation_trace={},
                confidence=Decimal("0.9"),
            )
        )
        for year, value in ((2024, "10"), (2025, "20")):
            db.add(
                FinancialFact(
                    company_id=company.id,
                    metric="free_cash_flow",
                    value=Decimal(value),
                    unit="USD",
                    period=f"FY{year}",
                    fiscal_year=year,
                    fiscal_quarter="FY",
                    source_type="sec_filing",
                    confidence=Decimal("0.95"),
                )
            )
        db.commit()
        observations = ScreenerService()._observations(db, company)
        assert observations["roic"].value == Decimal("0.18")
        assert observations["free_cash_flow"].value == Decimal("20")


def test_newest_per_year_salta_filas_sin_fiscal_year():
    rows = [
        FinancialFact(metric="x", value=Decimal("1"), fiscal_year=None),
        FinancialFact(metric="x", value=Decimal("2"), fiscal_year=2020),
    ]
    by_year = ScreenerService._newest_per_year(rows)
    assert list(by_year) == [2020]
    assert by_year[2020].value == Decimal("2")


def test_ratio_cagr_devuelve_none_con_denominador_cero():
    numerators = [
        FinancialFact(
            metric="fcf",
            value=Decimal("10"),
            fiscal_year=2020,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
        FinancialFact(
            metric="fcf",
            value=Decimal("20"),
            fiscal_year=2025,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
    ]
    denominators = [
        FinancialFact(
            metric="shares",
            value=Decimal("0"),
            fiscal_year=2020,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
        FinancialFact(
            metric="shares",
            value=Decimal("10"),
            fiscal_year=2025,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
    ]
    assert ScreenerService()._ratio_cagr(numerators, denominators) is None


def test_custom_metrics_unevaluable_se_omite_con_warning(caplog):
    observations = {
        "roic": Observation(Decimal("0"), Decimal("0.9"), None, "FY2025", "test", []),
    }
    definition = CustomMetricDefinition(
        metric_key="inverse_roic",
        name="Inverse",
        formula="1 / roic",
        unit="decimal",
        description="",
        version=1,
        active=True,
        metadata_={},
    )
    ScreenerService._custom_metrics(observations, [definition])
    assert "inverse_roic" not in observations
    assert "inverse_roic" in caplog.text


def test_criterion_sin_valor_derecho_rechazado():
    with pytest.raises(ValueError, match="Cada criterio necesita valor izquierdo"):
        ScreenerService._criterion({"left": "pe_ratio", "operator": ">", "right": ""})


def test_observations_metrica_duplicada_gana_el_ano_reciente():
    _engine, db, _tenant = _db_with_tenant()
    with db:
        company = _company("DUP")
        db.add(company)
        db.flush()
        for year, value in ((2025, "0.18"), (2024, "0.10")):
            db.add(
                CalculatedMetric(
                    company_id=company.id,
                    metric="roic",
                    value=Decimal(value),
                    unit="decimal",
                    period=f"FY{year}",
                    fiscal_year=year,
                    status="ok",
                    definition_version="test-v1",
                    formula="roic",
                    source_fact_ids=[],
                    calculation_trace={},
                    confidence=Decimal("0.9"),
                )
            )
        db.commit()
        observations = ScreenerService()._observations(db, company)
        assert observations["roic"].value == Decimal("0.18")


def test_ratio_cagr_none_cuando_el_cagr_sintetico_no_es_valido():
    numerators = [
        FinancialFact(
            metric="fcf",
            value=Decimal("-10"),
            fiscal_year=2020,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
        FinancialFact(
            metric="fcf",
            value=Decimal("20"),
            fiscal_year=2025,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
    ]
    denominators = [
        FinancialFact(
            metric="shares",
            value=Decimal("10"),
            fiscal_year=2020,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
        FinancialFact(
            metric="shares",
            value=Decimal("10"),
            fiscal_year=2025,
            fiscal_quarter="FY",
            confidence=Decimal("0.9"),
        ),
    ]
    assert ScreenerService()._ratio_cagr(numerators, denominators) is None


def test_run_declara_divisa_del_hecho_y_dato_mas_viejo():
    # A19: revenue en EUR se evaluaba y rotulaba como USD («M $»), y la
    # fila solo enseñaba la fecha del dato más reciente. A20: con tipo FX
    # vigente se convierte y se rotula USD; sin tipo queda N/D (abajo).
    from datetime import UTC, date, datetime

    from app.models import FXRate

    engine, db, tenant = _db_with_tenant("divisa-a19")
    company = _company("EURX")
    company.currency = "EUR"
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="revenue",
        value=Decimal("5000000000"), unit="EUR", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="net_income",
        value=Decimal("500000000"), unit="EUR", period="2020-12-31:FY",
        fiscal_year=2020, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2021, 3, 1, tzinfo=UTC),
    ))
    db.add(FXRate(tenant_id=tenant.id, base_currency="EUR", quote_currency="USD",
                  rate=Decimal("0.8"), rate_date=date.today(), source="ecb"))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "revenue", "operator": ">", "right": "1000000000"},
        {"left": "net_income", "operator": ">", "right": "0"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "EURX")
    assert row["matched"] is True, row
    assert row["criteria"][0]["left_unit"] == "USD", row
    # A21: la frescura es el cierre del periodo, no la fecha de ingesta
    # (updated_at 2026/2021): un FY2020 reingerido no es un dato de 2026.
    assert row["latest_data_at"].startswith("2025-12-31"), row
    assert row["oldest_data_at"].startswith("2020-12-31"), row
    db.close()
    engine.dispose()


def test_run_convierte_importes_a_usd_con_fx_vigente():
    # A20: con tipo FX vigente, revenue EUR se compara en USD común (antes
    # el umbral era 1.000 M en la divisa de reporte de cada empresa).
    from datetime import UTC, date, datetime

    from app.models import FXRate

    engine, db, tenant = _db_with_tenant("fx-a20")
    company = _company("EURX")
    company.currency = "EUR"
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="revenue",
        value=Decimal("5000000000"), unit="EUR", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    # BCE: base EUR, quote USD, rate = EUR por 1 USD -> 5.000 M EUR = 6.250 M USD.
    db.add(FXRate(tenant_id=tenant.id, base_currency="EUR", quote_currency="USD",
                  rate=Decimal("0.8"), rate_date=date.today(), source="ecb"))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "revenue", "operator": ">", "right": "6000000000"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "EURX")
    assert row["matched"] is True, row
    assert row["criteria"][0]["left_unit"] == "USD", row
    assert Decimal(row["criteria"][0]["left_value"]) == Decimal("6250000000"), row
    db.close()
    engine.dispose()


def test_run_sin_fx_vigente_queda_nd_con_motivo():
    # A20 (arreglo ronda 11): sin tipo FX vigente el importe EUR no se
    # compara crudo contra el umbral en USD (con JPY sería x150): N/D
    # con motivo fx_unavailable, matched False y campo en missing_fields.
    from datetime import UTC, date, datetime, timedelta

    from app.models import FXRate

    engine, db, tenant = _db_with_tenant("fx-nd-a20")
    company = _company("JPYX")
    company.currency = "JPY"
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="revenue",
        value=Decimal("500000000000"), unit="JPY", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    # Tipo caducado (>7 días): tampoco vale como si fuera el de hoy.
    db.add(FXRate(tenant_id=tenant.id, base_currency="EUR", quote_currency="JPY",
                  rate=Decimal("160"), rate_date=date.today() - timedelta(days=30),
                  source="ecb"))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "revenue", "operator": ">", "right": "6000000000"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "JPYX")
    assert row["matched"] is False, row
    assert row["criteria"][0]["status"] == "fx_unavailable", row
    assert row["criteria"][0]["fx_missing_fields"] == ["revenue"], row
    assert "revenue" in row["missing_fields"], row
    assert "left_value" not in row["criteria"][0], row
    db.close()
    engine.dispose()


def test_run_convierte_peniques_gbp_con_divisor_100():
    # GBp son peniques, no libras: 500.000 M GBp = 5.000 M GBP; a
    # GBP->USD 1,25 son 6.250 M USD (sin el /100 saldría x100).
    from datetime import UTC, date, datetime

    from app.models import FXRate

    engine, db, tenant = _db_with_tenant("fx-gbp-a20")
    company = _company("GBPX")
    company.currency = "GBp"
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="revenue",
        value=Decimal("500000000000"), unit="GBp", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    db.add(FXRate(tenant_id=tenant.id, base_currency="GBP", quote_currency="USD",
                  rate=Decimal("0.8"), rate_date=date.today(), source="ecb"))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "revenue", "operator": ">", "right": "6000000000"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "GBPX")
    assert row["matched"] is True, row
    assert row["criteria"][0]["left_unit"] == "USD", row
    assert Decimal(row["criteria"][0]["left_value"]) == Decimal("6250000000"), row
    db.close()
    engine.dispose()


def test_run_convierte_por_accion_a_usd_share_con_fx_vigente():
    # A21: eps_diluted en JPY/share se comparaba crudo contra un umbral
    # pensado en USD (x150). Con FX vigente se convierte a USD/share.
    from datetime import UTC, date, datetime

    from app.models import FXRate

    engine, db, tenant = _db_with_tenant("fx-eps-a21")
    company = _company("JPYX")
    company.currency = "JPY"
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="eps_diluted",
        value=Decimal("750"), unit="JPY/share", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    # Convención fx_rates: rate = EUR por 1 unidad de quote. EUR/JPY
    # 0,005 y EUR/USD 0,8 -> JPY->USD = 0,005/0,8 = 0,00625 (160 JPY/USD).
    db.add(FXRate(tenant_id=tenant.id, base_currency="EUR", quote_currency="JPY",
                  rate=Decimal("0.005"), rate_date=date.today(), source="ecb"))
    db.add(FXRate(tenant_id=tenant.id, base_currency="EUR", quote_currency="USD",
                  rate=Decimal("0.8"), rate_date=date.today(), source="ecb"))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "eps_diluted", "operator": ">", "right": "5"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "JPYX")
    # 750 JPY/share = 4,6875 USD/share: no supera 5 (crudo sí lo superaba).
    assert row["matched"] is False, row
    assert row["criteria"][0]["left_unit"] == "USD/share", row
    assert Decimal(row["criteria"][0]["left_value"]) == Decimal("4.6875"), row
    db.close()
    engine.dispose()


def test_run_personalizada_sin_fx_no_se_compara_cruda():
    # A21: custom = revenue (EUR sin tipo FX) escapaba del N/D de A20 y se
    # comparaba en EUR contra el umbral en USD. La dependencia se propaga.
    from datetime import UTC, datetime

    engine, db, tenant = _db_with_tenant("fx-custom-a21")
    company = _company("EURX")
    company.currency = "EUR"
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="revenue",
        value=Decimal("5000000000"), unit="EUR", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    db.add(CustomMetricDefinition(
        tenant_id=tenant.id, metric_key="ingresos_custom", name="Ingresos",
        formula="revenue", unit="decimal", description="", version=1,
        active=True, metadata_={},
    ))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "ingresos_custom", "operator": ">", "right": "1000000000"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "EURX")
    assert row["matched"] is False, row
    assert row["criteria"][0]["status"] == "fx_unavailable", row
    assert "left_value" not in row["criteria"][0], row
    db.close()
    engine.dispose()


def test_run_frescura_mezcla_cierre_date_y_updated_at_datetime():
    # Regresión r12 sobre A21: un hecho con cierre parseable aporta as_of
    # date y otro sin cierre cae a updated_at (datetime); max/min de la
    # fila y el min de la personalizada no pueden comparar date con
    # datetime (TypeError que tumbaba la corrida entera).
    from datetime import UTC, datetime

    engine, db, tenant = _db_with_tenant("frescura-mixta-r12")
    company = _company("MIXX")
    db.add(company)
    db.flush()
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="revenue",
        value=Decimal("1000"), unit="USD", period="2025-12-31:FY",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 3, 1, tzinfo=UTC),
    ))
    db.add(FinancialFact(
        tenant_id=tenant.id, company_id=company.id, metric="ebitda",
        value=Decimal("200"), unit="USD", period="FY2025",
        fiscal_year=2025, fiscal_quarter="FY", source_type="ESEF",
        is_reported=True, updated_at=datetime(2026, 2, 1, tzinfo=UTC),
    ))
    db.add(CustomMetricDefinition(
        tenant_id=tenant.id, metric_key="suma_custom", name="Suma",
        formula="revenue + ebitda", unit="decimal", description="", version=1,
        active=True, metadata_={},
    ))
    db.commit()
    result = ScreenerService().run(db, criteria=[
        {"left": "suma_custom", "operator": ">", "right": "1000"},
        {"left": "revenue", "operator": ">", "right": "0"},
        {"left": "ebitda", "operator": ">", "right": "0"},
    ])
    row = next(r for r in result["results"] if r["ticker"] == "MIXX")
    assert row["matched"] is True, row
    assert row["oldest_data_at"].startswith("2025-12-31"), row
    assert row["latest_data_at"].startswith("2026-02-01"), row
    db.close()
    engine.dispose()
