"""Motor de escenarios ponderados para empresas con ingresos.

TSLA («scenario_auto_energy_fsd»), KRKNF («defense_backlog_scenario_model») y
NBIS («capacity_capex_utilization_model») declaraban en el maestro un método
de escenarios o de capacidad que ningún motor implementaba: corría el DCF
estándar (o pre_revenue) y la traza lo decía como respaldo (#4542). Nico
(4-nov-2026): «sí, construye todo lo que haga falta». Ahora la familia de
métodos de escenarios/capacidad/cartera de pedidos (por el método declarado,
nunca por ticker) corre el motor ``scenario``:

- escenarios declarados EN DATOS (``app/data/valuation_scenarios.py``) con
  probabilidad y método por escenario (DCF con las mismas piezas del DCF
  estándar, o múltiplo sobre una métrica futura);
- sin escenarios con fuente NO hay valor por escenarios (Nico, 4-nov-2026:
  «Que tengan escenarios reales, no hardcodeo»): corre el motor que habría
  corrido sin esta ruta y la traza dice «escenarios pendientes»;
- con datos inválidos o sin ingresos/DCF base, respaldo al motor actual con
  el motivo en ``trace.engine_fallback``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.data import valuation_scenarios
from app.models.entities import Base
from app.services.valuation_service import ValuationService, _engine_that_ran
from app.valuation.engines.registry import declared_engine_fallback, resolve_engine_key
from tests.test_valgrandes_normalized_fcf import M, _seed

# Empresa madura sintética: crece ~5 %, capex por debajo de la amortización
# (sin normalización de capex ni DCF multietapa: DCF plano de 5 años).
MATURE = {
    2022: dict(revenue=10000, operating_cash_flow=1500, capital_expenditure=-400, depreciation_amortization=500),
    2023: dict(revenue=10500, operating_cash_flow=1575, capital_expenditure=-420, depreciation_amortization=525),
    2024: dict(revenue=11025, operating_cash_flow=1654, capital_expenditure=-441, depreciation_amortization=551),
    2025: dict(revenue=11576, operating_cash_flow=1736, capital_expenditure=-463, depreciation_amortization=579),
}
SHARES = 1_000 * M
NET_DEBT = 2_000 * M
WACC = 0.09


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _company(db, model: str, ticker: str = "XSCN", **kw):
    company = _seed(db, ticker, MATURE, shares=SHARES, net_debt=NET_DEBT, price=20.0, wacc=WACC)
    company.valuation_model = model
    company.company_type = kw.pop("company_type", "auto_energy_optionality")
    for key, value in kw.items():
        setattr(company, key, value)
    db.commit()
    return company


def _co(model: str, **kw) -> SimpleNamespace:
    base = dict(ticker="XSCN", valuation_model=model, factor_tags=[],
                company_type="research_candidate", industry="Automobiles")
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize(
    ("model", "kw"),
    [
        ("scenario_auto_energy_fsd", {}),  # TSLA
        ("defense_backlog_scenario_model", {}),  # KRKNF
        # NBIS: la etiqueta «speculative» no gana al método declarado; si el
        # DCF base no es posible, el motor vuelve a pre_revenue con motivo.
        ("capacity_capex_utilization_model", {"factor_tags": ["ai", "infra", "speculative"]}),
    ],
)
def test_declared_scenario_family_routes_to_scenario_engine(model, kw):
    assert resolve_engine_key(_co(model, **kw)) == "scenario"
    assert declared_engine_fallback(_co(model, **kw)) is None


@pytest.mark.parametrize(
    ("model", "kw", "engine"),
    [
        ("speculative_scenario_model", {"factor_tags": ["speculative"]}, "pre_revenue"),
        ("probability_weighted_scenarios+dilution", {"factor_tags": ["pre_fcf"]}, "pre_revenue"),
        ("sotp+backlog_capex_scenario", {}, "sotp"),
        ("dcf+reverse_dcf+ai_capex_sensitivity", {}, "standard_dcf"),
        # Sin ingresos no hay escenarios de negocio: manda el tipo pre-ingresos.
        ("scenario_auto_energy_fsd", {"company_type": "pre_revenue_biotech"}, "pre_revenue"),
    ],
)
def test_other_methods_keep_their_engine(model, kw, engine):
    assert resolve_engine_key(_co(model, **kw)) == engine


SCENARIOS_PENDING = "escenarios pendientes: sin escenarios con fuente"

# Un juego declarado con fuente cualquiera (para probar las salvaguardas del
# motor, que solo corren cuando hay escenarios con fuente).
SOURCED_SET = {
    "source": "test",
    "scenarios": [
        {"name": "bear", "probability": 0.3, "method": "dcf", "revenue_growth": 0.02, "fcf_margin": 0.10},
        {"name": "base", "probability": 0.5, "method": "dcf"},
        {"name": "bull", "probability": 0.2, "method": "dcf", "revenue_growth": 0.09, "fcf_margin": 0.17},
    ],
}


def test_without_sourced_scenarios_no_scenario_value_is_published(db):
    """Nico (4-nov-2026): «Que tengan escenarios reales, no hardcodeo». Sin un
    juego de escenarios con fuente, el motor de escenarios no publica valor:
    corre el motor que habría corrido sin él y la traza dice por qué."""
    company = _company(db, "scenario_auto_energy_fsd")
    result = ValuationService().value_company(db, company)
    trace = result["trace"]
    assert trace["engine"] == "standard_dcf"
    assert "scenario_set" not in trace
    assert trace.get("scenario_style") != "default_scenarios"
    fallback = trace["engine_fallback"]
    assert fallback["reason"] == "scenario_set_missing"
    assert fallback["detail"] == SCENARIOS_PENDING
    assert fallback["resolved_engine"] == "standard_dcf"
    assert fallback["declared_model"] == "scenario_auto_energy_fsd"
    # El valor es exactamente el del DCF estándar con las mismas entradas.
    plain = ValuationService().value_company(db, _company(db, "dcf+reverse_dcf", ticker="XDCF"))
    assert plain["trace"]["engine"] == "standard_dcf"
    for key in ("bear_value", "base_value", "bull_value", "expected_value"):
        assert result[key] == pytest.approx(plain[key])
    # El servicio cuenta el motor que de verdad corrió.
    assert _engine_that_ran(result, company) == "standard_dcf"


def test_without_sourced_scenarios_the_fallback_is_not_publishable(db):
    """Dato ausente = N/D: el modelo declarado (escenarios) no ha corrido, así
    que el número del respaldo no puede presentarse como valoración final. Los
    números se quedan (la ficha los muestra degradados, con el motivo)."""
    company = _company(db, "scenario_auto_energy_fsd")
    result = ValuationService().value_company(db, company)
    assert result["publishable"] is False
    assert result["status"] == "partial"
    assert "scenario_set_missing" in result["publication_blockers"]
    assert "scenario_set_missing" in result["trace"]["publication_blockers"]
    # El DCF estándar con las mismas entradas, sin la ruta de escenarios, sí
    # publica: la degradación viene de que el modelo declarado no corrió.
    plain = ValuationService().value_company(db, _company(db, "dcf+reverse_dcf", ticker="XDCF"))
    assert plain["publishable"] is True
    assert plain["status"] == "ok"
    assert result["expected_value"] == pytest.approx(plain["expected_value"])
    assert result["base_value"] == pytest.approx(plain["base_value"])


def test_without_sourced_scenarios_a_cash_burner_takes_the_classification_engine(db):
    burner = {
        2023: dict(revenue=1000, operating_cash_flow=-300, capital_expenditure=-500, depreciation_amortization=50),
        2024: dict(revenue=1500, operating_cash_flow=-200, capital_expenditure=-700, depreciation_amortization=80),
        2025: dict(revenue=2200, operating_cash_flow=-100, capital_expenditure=-900, depreciation_amortization=120),
    }
    company = _seed(db, "XBRP", burner, shares=SHARES, net_debt=-500 * M, price=20.0, wacc=0.11)
    company.valuation_model = "capacity_capex_utilization_model"
    company.company_type = "ai_infra_capacity"
    company.factor_tags = ["ai", "infra", "speculative"]
    db.commit()
    trace = ValuationService().value_company(db, company)["trace"]
    assert trace["engine"] == "pre_revenue"
    assert trace["engine_fallback"]["reason"] == "scenario_set_missing"
    assert trace["engine_fallback"]["detail"] == SCENARIOS_PENDING
    assert trace["engine_fallback"]["resolved_engine"] == "pre_revenue"


def test_no_default_scenario_set_left_in_the_engine():
    """Ni constantes ni constructor de un juego genérico por defecto."""
    from pathlib import Path

    from app.valuation.engines import scenario_engine

    leftovers = [name for name in dir(scenario_engine) if name.startswith("DEFAULT_") or "default_scenario" in name]
    assert leftovers == []
    source = Path(scenario_engine.__file__).read_text(encoding="utf-8")
    for needle in ("default_scenarios", "default_derived", "default_fixed_25_50_25", "SHIFT_SHARE", "SHIFT_FLOOR"):
        assert needle not in source, needle


def test_sourced_set_named_base_keeps_the_dcf_base(db, monkeypatch):
    monkeypatch.setitem(valuation_scenarios.VALUATION_SCENARIOS, "XSCN", SOURCED_SET)
    company = _company(db, "scenario_auto_energy_fsd")
    result = ValuationService().value_company(db, company)
    trace = result["trace"]
    assert trace["engine"] == "scenario"
    assert "engine_fallback" not in trace
    assert trace["scenario_set"]["source"] == "declared"
    assert trace["scenario_set"]["data_source"] == "test"
    assert trace["probability_method"] == "declared_in_data"
    by_name = {s["name"]: s for s in trace["scenario_set"]["scenarios"]}
    plain = ValuationService().value_company(db, _company(db, "dcf+reverse_dcf", ticker="XDCF"))
    # «base» sin crecimiento ni margen = las entradas del DCF base.
    assert by_name["base"]["value_per_share"] == pytest.approx(plain["base_value"])
    expected = sum(s["probability"] * s["value_per_share"] for s in by_name.values())
    assert result["expected_value"] == pytest.approx(expected)
    for item in by_name.values():
        assert item["assumptions"]["wacc"] == pytest.approx(plain["trace"]["wacc"])


def test_fallback_result_without_sourced_set_is_not_publishable(db, monkeypatch):
    """Sin juego de escenarios con fuente el valor lo da el motor de respaldo
    (trace.engine_fallback): ese número es una orientación degradada con el
    motivo, nunca una valoración final (dato ausente = N/D; la ficha ya tiene
    la rama degradada)."""
    company = _company(db, "scenario_auto_energy_fsd")
    result = ValuationService().value_company(db, company)
    assert result["trace"]["engine_fallback"]["reason"] == "scenario_set_missing"
    assert result["publishable"] is False
    assert result["status"] == "partial"
    assert "scenario_set_missing" in result["publication_blockers"]
    assert "scenario_set_missing" in result["trace"]["publication_blockers"]
    # Los números se quedan: mismo valor del motor de respaldo, solo cambia la etiqueta.
    assert result["expected_value"] is not None

    # Con juego declarado en datos sí publica: la degradación viene de que el
    # juego no tiene fuente, no del motor de escenarios en sí.
    monkeypatch.setitem(
        valuation_scenarios.VALUATION_SCENARIOS,
        "XDCL",
        {
            "source": "test",
            "scenarios": [
                {"name": "bear", "probability": 0.25, "method": "dcf", "revenue_growth": 0.02, "fcf_margin": 0.09},
                {"name": "base", "probability": 0.50, "method": "dcf", "revenue_growth": 0.05, "fcf_margin": 0.11},
                {"name": "bull", "probability": 0.25, "method": "dcf", "revenue_growth": 0.08, "fcf_margin": 0.13},
            ],
        },
    )
    declared = ValuationService().value_company(db, _company(db, "scenario_auto_energy_fsd", ticker="XDCL"))
    assert declared["trace"]["scenario_set"]["source"] == "declared"
    assert "scenario_set_missing" not in (declared.get("publication_blockers") or [])


def test_declared_scenarios_weighted_value_equals_hand_sum(db, monkeypatch):
    monkeypatch.setitem(
        valuation_scenarios.VALUATION_SCENARIOS,
        "XSCN",
        {
            "source": "test",
            "scenarios": [
                {"name": "core", "probability": 0.6, "method": "dcf", "revenue_growth": 0.05, "fcf_margin": 0.11},
                {"name": "bust", "probability": 0.3, "method": "dcf", "revenue_growth": 0.0, "fcf_margin": 0.04},
                {"name": "platform", "probability": 0.1, "method": "forward_multiple", "metric": "revenue",
                 "multiple": 4.0, "year": 5, "revenue_growth": 0.25, "fcf_margin": 0.15},
            ],
        },
    )
    company = _company(db, "scenario_auto_energy_fsd")
    result = ValuationService().value_company(db, company)
    trace = result["trace"]
    assert trace["engine"] == "scenario"
    assert trace["scenario_set"]["source"] == "declared"
    by_name = {s["name"]: s for s in trace["scenario_set"]["scenarios"]}
    assert set(by_name) == {"core", "bust", "platform"}

    # Múltiplo futuro a mano: FCF de los años 1..5 + EV/ventas 4x del año 5,
    # descontados al WACC, menos deuda neta, entre acciones.
    revenue = MATURE[2025]["revenue"] * M
    wacc = trace["wacc"]
    pv = 0.0
    rev = revenue
    for year in range(1, 6):
        rev *= 1.25
        pv += rev * 0.15 / (1 + wacc) ** year
    pv += 4.0 * rev / (1 + wacc) ** 5
    platform = (pv - NET_DEBT) / SHARES
    assert by_name["platform"]["value_per_share"] == pytest.approx(platform, rel=1e-9)

    expected = sum(by_name[n]["probability"] * by_name[n]["value_per_share"] for n in by_name)
    assert result["expected_value"] == pytest.approx(expected)
    assert result["bear_value"] == pytest.approx(by_name["bust"]["value_per_share"])
    assert result["bull_value"] == pytest.approx(max(s["value_per_share"] for s in by_name.values()))
    # Sin escenario llamado «base», el base es el más probable.
    assert result["base_value"] == pytest.approx(by_name["core"]["value_per_share"])


@pytest.mark.parametrize(
    "bad",
    [
        # Las probabilidades no suman 1.
        [{"name": "a", "probability": 0.5, "method": "dcf", "revenue_growth": 0.05, "fcf_margin": 0.1},
         {"name": "b", "probability": 0.3, "method": "dcf", "revenue_growth": 0.0, "fcf_margin": 0.05}],
        # Método desconocido.
        [{"name": "a", "probability": 1.0, "method": "vibes"}],
        # Múltiplo no positivo.
        [{"name": "a", "probability": 1.0, "method": "forward_multiple", "metric": "revenue", "multiple": 0, "year": 5}],
        # Un escenario no puede tocar el WACC (lo decide otro carril).
        [{"name": "a", "probability": 1.0, "method": "dcf", "wacc": 0.05}],
        # Sin fuente no es un juego con fuente.
        {"source": "  ", "scenarios": [{"name": "a", "probability": 1.0, "method": "dcf"}]},
    ],
)
def test_invalid_declared_scenarios_fall_back_with_reason(db, monkeypatch, bad):
    entry = bad if isinstance(bad, dict) else {"source": "test", "scenarios": bad}
    monkeypatch.setitem(valuation_scenarios.VALUATION_SCENARIOS, "XSCN", entry)
    company = _company(db, "scenario_auto_energy_fsd")
    result = ValuationService().value_company(db, company)
    trace = result["trace"]
    assert trace["engine"] == "standard_dcf"
    assert trace["resolved_engine"] == "standard_dcf"
    fallback = trace["engine_fallback"]
    assert fallback["reason"] == "scenario_inputs_invalid"
    assert fallback["resolved_engine"] == "standard_dcf"
    assert fallback["declared_model"] == "scenario_auto_energy_fsd"
    assert fallback["detail"]
    plain = ValuationService().value_company(db, _company(db, "dcf+reverse_dcf", ticker="XDCF"))
    assert result["expected_value"] == pytest.approx(plain["expected_value"])


def test_declared_scenarios_outside_reference_run_with_warnings(db, monkeypatch):
    """Decisión de Nico (4-nov-2026): crecimiento fuera de [-15 %, 45 %] o
    margen > 50 % con fuente NO se rechaza ni se oculta: el escenario corre y
    lleva el aviso estructurado en la traza (lo muestra la ficha)."""
    monkeypatch.setitem(
        valuation_scenarios.VALUATION_SCENARIOS,
        "XSCN",
        {
            "source": "test",
            "scenarios": [
                {"name": "bear", "probability": 0.25, "method": "dcf", "revenue_growth": -0.20, "fcf_margin": 0.09},
                {"name": "base", "probability": 0.50, "method": "dcf", "revenue_growth": 0.60, "fcf_margin": 0.11},
                {"name": "bull", "probability": 0.25, "method": "dcf", "revenue_growth": 0.08, "fcf_margin": 0.55},
            ],
        },
    )
    result = ValuationService().value_company(db, _company(db, "scenario_auto_energy_fsd"))
    trace = result["trace"]
    assert trace["engine"] == "scenario"
    assert "engine_fallback" not in trace
    assert trace["scenario_set"]["source"] == "declared"
    by_name = {s["name"]: s for s in trace["scenario_set"]["scenarios"]}
    assert by_name["bear"]["warnings"] == [
        {"id": "growth_outside_reference", "value": -0.20, "reference_low": -0.15, "reference_high": 0.45}
    ]
    assert by_name["base"]["warnings"] == [
        {"id": "growth_outside_reference", "value": 0.60, "reference_low": -0.15, "reference_high": 0.45}
    ]
    assert by_name["bull"]["warnings"] == [
        {"id": "margin_above_reference", "value": 0.55, "reference": 0.50}
    ]
    # Un juego con fuente dentro de referencias no lleva avisos.
    monkeypatch.setitem(valuation_scenarios.VALUATION_SCENARIOS, "XPLA", SOURCED_SET)
    plain = ValuationService().value_company(db, _company(db, "scenario_auto_energy_fsd", ticker="XPLA"))
    assert all(not s["warnings"] for s in plain["trace"]["scenario_set"]["scenarios"])


def test_tsla_declared_set_is_ark_sourced_and_valid(db):
    """El set declarado de TSLA es el de ARK (2031, 19-oct-2026): pesos de los
    percentiles de su Monte Carlo y CAGRs de su tabla de ventas; el margen se
    hereda del base de TSLA porque ARK no publica margen FCF."""
    entry = valuation_scenarios.VALUATION_SCENARIOS["TSLA"]
    assert "ark-invest.com" in entry["source"]
    assert "2031" in entry["source"]
    scenarios = entry["scenarios"]
    assert [s["name"] for s in scenarios] == ["bear", "base", "bull"]
    assert [s["probability"] for s in scenarios] == [0.25, 0.50, 0.25]
    # CAGRs de la tabla ARK: 95 BUSD (2025A) -> 1.202 / 1.449 / 1.622 BUSD (2031E).
    for spec, target in zip(scenarios, (1202, 1449, 1622), strict=True):
        assert spec["revenue_growth"] == pytest.approx((target / 95) ** (1 / 6) - 1, abs=1e-6)
        # Sin margen declarado: se hereda el del DCF base (regla del motor).
        assert "fcf_margin" not in spec
    # El motor lo acepta y lo etiqueta como declarado, con avisos por
    # crecimiento fuera de la referencia general.
    result = ValuationService().value_company(db, _company(db, "scenario_auto_energy_fsd", ticker="TSLA"))
    trace = result["trace"]
    assert trace["scenario_set"]["source"] == "declared"
    assert "ark-invest.com" in trace["scenario_set"]["data_source"]
    assert "engine_fallback" not in trace
    by_name = {s["name"]: s for s in trace["scenario_set"]["scenarios"]}
    assert [w["id"] for w in by_name["bear"]["warnings"]] == ["growth_outside_reference"]
    values = [by_name[n]["value_per_share"] for n in ("bear", "base", "bull")]
    assert values[0] < values[1] < values[2]
    assert result["expected_value"] == pytest.approx(
        sum(s["probability"] * s["value_per_share"] for s in by_name.values())
    )


def test_cash_burner_falls_back_to_classification_engine_with_reason(db, monkeypatch):
    monkeypatch.setitem(valuation_scenarios.VALUATION_SCENARIOS, "XBRN", SOURCED_SET)
    burner = {
        2023: dict(revenue=1000, operating_cash_flow=-300, capital_expenditure=-500, depreciation_amortization=50),
        2024: dict(revenue=1500, operating_cash_flow=-200, capital_expenditure=-700, depreciation_amortization=80),
        2025: dict(revenue=2200, operating_cash_flow=-100, capital_expenditure=-900, depreciation_amortization=120),
    }
    company = _seed(db, "XBRN", burner, shares=SHARES, net_debt=-500 * M, price=20.0, wacc=0.11)
    company.valuation_model = "capacity_capex_utilization_model"
    company.company_type = "ai_infra_capacity"
    company.factor_tags = ["ai", "infra", "speculative"]
    db.commit()
    result = ValuationService().value_company(db, company)
    trace = result["trace"]
    assert trace["engine"] == "pre_revenue"
    fallback = trace["engine_fallback"]
    assert fallback["reason"] == "scenario_base_dcf_unavailable"
    assert fallback["resolved_engine"] == "pre_revenue"


def test_normalized_margin_does_not_turn_a_cash_burner_into_scenarios(db, monkeypatch):
    """NBIS en prod: FCF reportado negativo por capex de crecimiento; solo el
    margen normalizado (capex de mantenimiento) lo haría positivo. pre_revenue
    se niega a sustituir el margen reportado; los escenarios tampoco lo hacen."""
    capex_heavy = {
        2022: dict(revenue=1000, operating_cash_flow=200, capital_expenditure=-350, depreciation_amortization=80),
        2023: dict(revenue=1300, operating_cash_flow=260, capital_expenditure=-455, depreciation_amortization=104),
        2024: dict(revenue=1690, operating_cash_flow=338, capital_expenditure=-592, depreciation_amortization=135),
        2025: dict(revenue=2197, operating_cash_flow=439, capital_expenditure=-769, depreciation_amortization=176),
    }
    monkeypatch.setitem(valuation_scenarios.VALUATION_SCENARIOS, "XCPX", SOURCED_SET)
    company = _seed(db, "XCPX", capex_heavy, shares=SHARES, net_debt=-500 * M, price=20.0, wacc=0.10)
    company.valuation_model = "capacity_capex_utilization_model"
    company.company_type = "ai_infra_capacity"
    company.factor_tags = ["ai", "infra", "speculative"]
    db.commit()
    result = ValuationService().value_company(db, company)
    trace = result["trace"]
    assert "scenario_set" not in trace
    fallback = trace["engine_fallback"]
    assert fallback["reason"] == "scenario_base_dcf_unavailable"
    assert fallback["resolved_engine"] == "pre_revenue"
    # Con el tope de la normalización (nunca por encima del mejor margen FCF
    # real de 5 ejercicios, aquí negativo) ya ni se normaliza: el DCF base se
    # niega por el margen reportado negativo, que es lo que este caso protege.
    assert fallback["detail"] == (
        "Quema de caja: margen FCF reportado -15.02 %; un DCF FCFF sobre "
        "caja negativa daría un valor por acción menor que cero, y el "
        "capital propio no vale menos de cero: no publicamos rango de "
        "valoración. Hace falta un margen FCF normalizado con fuente o un "
        "modelo de funding-gap/dilución."
    )
    assert trace["engine"] == "pre_revenue"
