"""Fallback de FCF al ultimo ejercicio casado: tope 2 anos fiscales, periodo visible.

Decision 7-dic-2026 (medido en prod, tenant 2): cuando la ancla de revenue no
tiene OCF y capex casados en su periodo, el FCF se deriva del ultimo
fiscal_year con OCF y capex casados por ejercicio (no por string de periodo)
y misma unidad, hasta 2 ejercicios fiscales atras del ancla; el periodo del
dato viaja visible en los avisos. Mas de 2 ejercicios, sin ejercicio casado o
unidad distinta: N/D con motivo, nunca una cifra mezclada.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.models.entities import FinancialFact
from app.valuation.financial_snapshot import FinancialSnapshotBuilder
from tests.test_snapshot_derived_net_debt import _company, db  # noqa: F401


def _f(db, c, metric, value, period, year, quarter="FY", unit="USD", source="SEC"):
    f = FinancialFact(
        company_id=c.id,
        metric=metric,
        value=Decimal(str(value)),
        unit=unit,
        period=period,
        fiscal_year=year,
        fiscal_quarter=quarter,
        source_type=source,
    )
    db.add(f)
    db.commit()
    return f


def test_fallback_un_ejercicio_atras_deriva_con_periodo_visible(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 900, "2024-12-31:FY", 2024)
    ocf = _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    capex = _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 200.0
    fcf = snap.facts["free_cash_flow"]
    assert fcf.period == "2024-12-31:FY" and fcf.fiscal_year == 2024
    assert snap.derived["free_cash_flow"] == [ocf.id, capex.id]
    assert snap.value("fcf_margin") == pytest.approx(200.0 / 900.0)
    assert "normalized_fcf_or_fcf_margin" not in snap.missing_inputs
    assert any("2024" in w for w in snap.warnings)


def test_fallback_dos_ejercicios_atras_deriva(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 500, "2023-12-31:FY", 2023)
    _f(db, c, "operating_cash_flow", 300, "2023-12-31:FY", 2023)
    _f(db, c, "capital_expenditure", -100, "2023-12-31:FY", 2023)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 200.0
    assert snap.facts["free_cash_flow"].fiscal_year == 2023


def test_fallback_tres_ejercicios_es_nd_con_motivo_visible(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 400, "2022-12-31:FY", 2022)
    _f(db, c, "operating_cash_flow", 300, "2022-12-31:FY", 2022)
    _f(db, c, "capital_expenditure", -100, "2022-12-31:FY", 2022)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") is None
    assert "normalized_fcf_or_fcf_margin" in snap.missing_inputs
    assert any(
        "FCF no derivado: ningun ejercicio con OCF, capex y revenue casados" in w for w in snap.warnings
    )


def test_caso_eng_casa_por_fiscal_year_no_por_string_de_periodo(db):
    """ENG (Enagas, medido en prod): OCF/revenue «2025-01-01:FY» y capex
    «2025-12-31:FY», todo FY2025 EUR: casa por fiscal_year, no por string."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-01-01:FY", 2025, unit="EUR", source="ESEF")
    _f(db, c, "operating_cash_flow", 300, "2025-01-01:FY", 2025, unit="EUR", source="ESEF")
    _f(db, c, "capital_expenditure", -100, "2025-12-31:FY", 2025, unit="EUR", source="YAHOO_FUNDAMENTALS")
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 200.0


def test_fallback_sin_ejercicio_casado_no_deriva(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -100, "2023-12-31:FY", 2023)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") is None
    assert "normalized_fcf_or_fcf_margin" in snap.missing_inputs
    assert any("FCF no derivado" in w for w in snap.warnings)


def test_fallback_unidad_distinta_no_casa(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024, unit="EUR")
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024, unit="USD")
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") is None


def test_ancla_ttm_componentes_fy_con_revenue_fy_casado_deriva(db):
    """Ancla TTM con componentes FY del mismo ejercicio fiscal (edad 0): el
    fallback casa por fiscal_year aunque la clase de duracion difiera, y el
    margen sale del revenue FY del MISMO ejercicio."""
    c = _company(db)
    # created_at posterior gana el ancla a igual fiscal_year: la TTM va ultima.
    _f(db, c, "revenue", 1000, "2025-06-30:FY", 2025)
    _f(db, c, "revenue", 1050, "2025-12-31:TTM", 2025)
    _f(db, c, "operating_cash_flow", 300, "2025-12-31:FY", 2025)
    _f(db, c, "capital_expenditure", -100, "2025-12-31:FY", 2025)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.period_type == "TTM"
    assert snap.value("free_cash_flow") == 200.0
    assert snap.facts["free_cash_flow"].fiscal_year == 2025
    assert snap.value("fcf_margin") == pytest.approx(0.2)
    assert any("2025" in w for w in snap.warnings)


def test_ancla_ttm_sin_revenue_fy_casado_es_nd(db):
    """Veracidad (A2 7-dic-2026): sin revenue FY del mismo ejercicio NO se
    deriva; dividir el FCF FY entre el revenue TTM mezclaria ventanas."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:TTM", 2025)
    _f(db, c, "revenue", 900, "2024-12-31:FY", 2024)
    _f(db, c, "operating_cash_flow", 300, "2025-12-31:FY", 2025)
    _f(db, c, "capital_expenditure", -100, "2025-12-31:FY", 2025)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") is None
    assert any("FCF no derivado" in w for w in snap.warnings)


def test_directo_gana_al_fallback(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    ocf_new = _f(db, c, "operating_cash_flow", 400, "2025-12-31:FY", 2025)
    capex_new = _f(db, c, "capital_expenditure", -150, "2025-12-31:FY", 2025)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 250.0
    assert snap.derived["free_cash_flow"] == [ocf_new.id, capex_new.id]


def test_fallback_sin_revenue_del_ejercicio_es_nd(db):
    """Veracidad (A2 7-dic-2026): sin revenue del MISMO ejercicio no se deriva
    FCF alguno; el motor dividiria el FCF de FY2024 entre el revenue FY2025
    del ancla y publicaria una cifra mezclada."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") is None
    assert "fcf_margin" not in snap.facts
    assert "normalized_fcf_or_fcf_margin" in snap.missing_inputs
    assert any("FCF no derivado" in w for w in snap.warnings)


def test_fallback_componentes_ttm_no_casan(db):
    """El fallback solo casa hechos de ejercicio completo (FY): un OCF TTM
    nunca se empareja con un capex FY aunque compartan fiscal_year."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:TTM", 2024)
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") is None


def test_fallback_dentro_del_ejercicio_gana_el_hecho_mas_reciente(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 900, "2024-12-31:FY", 2024)
    _f(db, c, "operating_cash_flow", 999, "2024-06-30:FY", 2024)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 200.0


def test_fallback_ejercicio_posterior_al_ancla_no_se_usa(db):
    """Componentes de un ejercicio POSTERIOR al ancla (revenue aun no
    reportado) nunca entran: el fallback usa el casado bueno hacia atras."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 800, "2024-12-31:FY", 2024)
    _f(db, c, "operating_cash_flow", 400, "2026-06-30:FY", 2026)
    _f(db, c, "capital_expenditure", -150, "2026-06-30:FY", 2026)
    _f(db, c, "operating_cash_flow", 260, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -60, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.fiscal_year == 2025
    assert snap.value("free_cash_flow") == 200.0
    assert snap.facts["free_cash_flow"].fiscal_year == 2024


def test_fallback_unidad_mala_salta_a_ejercicio_anterior_bueno(db):
    """FY2024 con unidades mezcladas no casa; el fallback sigue hacia atras y
    usa el casado bueno de FY2023."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 900, "2024-12-31:FY", 2024, unit="EUR")
    _f(db, c, "revenue", 800, "2023-12-31:FY", 2023, unit="EUR")
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024, unit="EUR")
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024, unit="USD")
    _f(db, c, "operating_cash_flow", 260, "2023-12-31:FY", 2023, unit="EUR")
    _f(db, c, "capital_expenditure", -60, "2023-12-31:FY", 2023, unit="EUR")
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 200.0
    assert snap.facts["free_cash_flow"].fiscal_year == 2023
    assert snap.value("fcf_margin") == pytest.approx(200.0 / 800.0)


def test_fallback_dos_pares_casados_gana_el_mas_reciente(db):
    c = _company(db)
    _f(db, c, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, c, "revenue", 900, "2024-12-31:FY", 2024)
    _f(db, c, "revenue", 800, "2023-12-31:FY", 2023)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    _f(db, c, "operating_cash_flow", 150, "2023-12-31:FY", 2023)
    _f(db, c, "capital_expenditure", -100, "2023-12-31:FY", 2023)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.value("free_cash_flow") == 200.0
    assert snap.facts["free_cash_flow"].fiscal_year == 2024


def test_fallback_ancla_sin_fiscal_year_es_nd_sin_error(db):
    """Ancla sin fiscal_year (periodo solo string): N/D con motivo, nunca un
    TypeError por comparar con None."""
    c = _company(db)
    _f(db, c, "revenue", 1000, "FY2025", None)
    _f(db, c, "revenue", 900, "FY2024", None)
    _f(db, c, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, c, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    snap = FinancialSnapshotBuilder().build(db, c)
    assert snap.fiscal_year is None
    assert snap.value("free_cash_flow") is None
    assert any("FCF no derivado" in w for w in snap.warnings)


def test_norev24_no_publica_cifra_mezclada_nivel_motor(db):
    """A2 7-dic-2026: revenue ancla FY2025 con OCF+capex solo FY2024 (sin
    revenue FY2024). En main era N/D; el fallback no puede convertirlo en un
    base_value publicado con margen mezclado."""
    from app.models.entities import Company
    from app.services.valuation_service import ValuationService

    company = Company(
        ticker="NOREV24",
        name="No revenue 24",
        exchange="TEST",
        currency="USD",
        sector="Tech",
        industry="Software",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.commit()
    _f(db, company, "revenue", 1000, "2025-12-31:FY", 2025)
    _f(db, company, "shares_diluted", 100, "2025-12-31:FY", 2025, unit="shares")
    _f(db, company, "net_debt", 50, "2025-12-31:FY", 2025)
    _f(db, company, "operating_cash_flow", 300, "2024-12-31:FY", 2024)
    _f(db, company, "capital_expenditure", -100, "2024-12-31:FY", 2024)
    result = ValuationService().value_company(db, company)
    assert result["status"] == "insufficient_data"
    assert result.get("base_value") is None
    assert result.get("publishable") is not True
