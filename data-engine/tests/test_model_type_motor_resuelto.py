"""model_type nombra el motor que corrio, nunca «unassigned».

Con valuation_model="unassigned" (stub sin clasificar) el resultado salia
con model_type «unassigned» y la ficha pintaba «Valoracion bloqueada: sin
asignar» aunque un motor concreto habia corrido (forma BRK.B, auditoria
17-dic-2026). El declarado queda en trace.declared_model.
"""

from types import SimpleNamespace

from app.services.valuation_service import _resolved_model_type


def _company(model="unassigned"):
    return SimpleNamespace(
        ticker="SYN", valuation_model=model, company_type="holding",
        factor_tags=[], industry="Insurance", sector="Financials",
    )


def test_unassigned_names_the_engine_that_ran():
    result = {"model_type": "unassigned", "trace": {"resolved_engine": "holding_company"}}
    assert _resolved_model_type(result, _company()) == "holding_company"


def test_empty_model_type_falls_back_to_trace_engine():
    result = {"model_type": "", "trace": {"engine": "standard_dcf"}}
    assert _resolved_model_type(result, _company()) == "standard_dcf"


def test_declared_model_type_is_kept():
    result = {"model_type": "insurer", "trace": {"resolved_engine": "insurer"}}
    assert _resolved_model_type(result, _company("insurer")) == "insurer"
