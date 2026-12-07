"""Un margen FCF reportado negativo no produce valores por accion negativos."""

from types import SimpleNamespace

from app.valuation.engines.base import ValuationContext
from app.valuation.engines.pre_revenue import PreRevenueScenarioEngine


class _Snap:
    # FinancialSnapshot.excluded_present (928a2cec): los motores lo leen siempre.
    excluded_present: list = []
    coherent = True
    as_of_period = None
    income_statement = None
    balance_sheet = None
    shares_period = None
    warnings: list = []
    facts: dict = {}
    missing_inputs: list = []

    def __init__(self, values):
        self._v = values

    def value(self, metric):
        return self._v.get(metric)

    def fact_ids(self):
        return {}

    def periods(self):
        return {}


REPORTED_VALUES = {
    "revenue": 70_918_000.0,
    "shares_diluted": 255_982_592.0,
    "fcf_margin": -0.1546,
    "net_debt": 100_000_000.0,
}

# Veredicto exacto del rechazo por dato reportado (_reported_non_positive_fcf):
# la cifra viaja en el texto y no se edita a mano.
REPORTED_REASON = (
    "Quema de caja: margen FCF reportado -15.46 %. Un margen inferido no "
    "puede sustituir ese dato: no publicamos valor por acción hasta tener "
    "un margen normalizado con fuente."
)

# Veredicto exacto del rechazo por margen derivado no positivo sin dato
# reportado (_value_ordinary, margen inferido): defensivo, mismo criterio.
DERIVED_REASON = (
    "Quema de caja: no hay FCF reportado y el único margen disponible "
    "(inferido, con fuente) es -5.00 %, no positivo. Un modelo de "
    "descuento de flujos sobre caja negativa daría un valor por acción "
    "menor que cero, y el capital propio no vale menos de cero: no "
    "publicamos rango de valoración. Para valorarla haría falta un "
    "margen FCF normalizado con fuente, o tratarla como empresa "
    "pre-beneficio con escenarios."
)


def _run(values, db=None, company_id=None):
    company = SimpleNamespace(
        id=company_id,
        ticker="BURN",
        valuation_model="probability_weighted_scenarios+dilution",
        company_type="space_telecom_pre_fcf",
        factor_tags=["pre_fcf"],
        special_risks=[],
    )
    ctx = ValuationContext(
        db=db, company=company, snapshot=_Snap(values), current_price=63.12, engine_key="pre_revenue"
    )
    return PreRevenueScenarioEngine().value(ctx)


def test_negative_fcf_margin_publishes_no_negative_per_share_value():
    result = _run(REPORTED_VALUES)
    assert result["status"] == "quema_de_caja"
    assert result["publishable"] is False
    assert "non_negative_fcf_margin" in result["missing_inputs"]
    # Veredicto honesto (decision 7-dic-2026): la quema es un hecho, no un
    # hueco; el texto declara el dato reportado y por que no hay rango.
    # Igualdad exacta: la cifra reportada viaja en el texto (ratio -> %).
    assert result["trace"]["reason"] == REPORTED_REASON
    # Traza estructurada: origen real y cifra con unidad para el front.
    assert result["trace"]["input_source"] == "financial_facts"
    assert result["trace"]["reported_fcf_margin"] == -0.1546
    assert result["trace"]["reported_fcf_margin_unit"] == "decimal"
    for field in ("bear_value", "base_value", "bull_value", "expected_value", "margin_of_safety"):
        assert result[field] is None, field


def test_reported_reason_lists_each_rejected_metric():
    """Con margen y FCF reportados no positivos, el veredicto nombra cada
    dato con su formato (ratio en %, FCF absoluto con miles)."""
    result = _run({**REPORTED_VALUES, "free_cash_flow": -7_300_000.0})
    assert result["status"] == "quema_de_caja"
    assert result["trace"]["reason"] == (
        "Quema de caja: margen FCF reportado -15.46 %; FCF reportado "
        "-7,300,000. Un margen inferido no puede sustituir ese dato: no "
        "publicamos valor por acción hasta tener un margen normalizado "
        "con fuente."
    )


def test_derived_non_positive_margin_without_reported_figure(monkeypatch):
    """Sin FCF reportado, un margen inferido no positivo (objetivo de
    analista inconsistente) tambien es quema de caja: el motor no publica
    un valor por accion negativo ni lo maquilla de insufficient_data."""
    from decimal import Decimal

    from app.services.inferred_input_service import InferredInputService

    monkeypatch.setattr(
        InferredInputService,
        "latest_valid",
        lambda self, db, company_id, key, as_of=None: SimpleNamespace(value=Decimal("-0.05")),
    )
    monkeypatch.setattr(
        PreRevenueScenarioEngine, "_margin_convergence_orientation", lambda self, *a, **k: None
    )
    values = {
        "revenue": 70_918_000.0,
        "shares_diluted": 255_982_592.0,
        "net_debt": 100_000_000.0,
    }
    result = _run(values, db=object(), company_id=1)
    assert result["status"] == "quema_de_caja"
    assert result["publishable"] is False
    assert "non_negative_fcf_margin" in result["missing_inputs"]
    assert result["trace"]["reason"] == DERIVED_REASON
    # El margen aqui es INFERIDO (sin dato reportado): la traza lo declara
    # con su nombre (inferred_), nunca como dato reportado.
    assert result["trace"]["input_source"] == "inferred_inputs"
    assert result["trace"]["inferred_fcf_margin"] == -0.05
    assert result["trace"]["inferred_fcf_margin_unit"] == "decimal"
    assert "reported_fcf_margin" not in result["trace"]
    for field in ("bear_value", "base_value", "bull_value", "expected_value", "margin_of_safety"):
        assert result[field] is None, field


def test_quema_de_caja_no_es_insufficient_data_generico():
    """El estado nuevo viaja tambien en la traza (la UI y el informe de
    cobertura lo distinguen de un hueco de datos)."""
    result = _run(REPORTED_VALUES)
    assert result["trace"]["status"] == "quema_de_caja"
    assert result["status"] != "insufficient_data"
