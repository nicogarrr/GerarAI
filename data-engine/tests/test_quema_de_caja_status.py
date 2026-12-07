"""Estado quema_de_caja (decision 7-dic-2026): la quema de caja es un hecho
con dato reportado y fuente, no un hueco de cobertura. El veredicto sale del
motor; la tesis no usa precio, se deduplica por firma y no puntua como final,
igual que insufficient_data, pero se mide aparte."""

from app.services.thesis_service import ThesisService

VERDICT = (
    "Quema de caja: en el último ejercicio la empresa consumió caja "
    "(margen FCF -15.46 % reportado). Un modelo de descuento de flujos sobre "
    "caja negativa daría un valor por acción menor que cero, y el capital "
    "propio no vale menos de cero: no publicamos rango de valoración."
)


def _valuation(status="quema_de_caja", reason=VERDICT):
    trace = {"engine": "pre_revenue", "status": status}
    if reason is not None:
        trace["reason"] = reason
    return {
        "status": status,
        "publishable": False,
        "missing_inputs": ["non_negative_fcf_margin"],
        "trace": trace,
    }


def test_markdown_quema_de_caja_es_veredicto_no_hueco():
    md = ThesisService()._valuation_markdown(_valuation())
    assert md.startswith("**SIN VALORACIÓN — quema de caja**")
    assert VERDICT in md
    assert "datos insuficientes" not in md
    assert "Faltan" not in md
    assert "no publica un valor justo a partir de supuestos" in md


def test_markdown_quema_de_caja_sin_reason_tiene_texto_honesto():
    md = ThesisService()._valuation_markdown(_valuation(reason=None))
    assert md.startswith("**SIN VALORACIÓN — quema de caja**")
    assert "margen FCF reportado negativo" in md


def test_rating_quema_de_caja_es_propio_no_insufficient():
    service = ThesisService()
    assert service._rating(0.5, True, "quema_de_caja") == "quema_de_caja"
    assert service._rating(None, True, "quema_de_caja") == "quema_de_caja"
    assert service._rating(0.5, False, "quema_de_caja") == "quema_de_caja"


def test_rating_insufficient_data_no_cambia():
    service = ThesisService()
    assert service._rating(0.5, True, "insufficient_data") == "insufficient_data"


def test_insufficient_result_default_status_y_campos_intactos():
    """El parametro status es opt-in: sin el, todo sigue insufficient_data."""
    from app.valuation.engines.base import insufficient_result

    result = insufficient_result(
        ticker="X",
        model_type="m",
        engine_key="e",
        current_price=None,
        missing_inputs=["a"],
        reason="r",
    )
    assert result["status"] == "insufficient_data"
    assert result["trace"]["status"] == "insufficient_data"
    assert result["trace"]["input_source"] == "insufficient_data"
    assert result["publishable"] is False
    assert result["trace"]["publishable"] is False
    assert result["missing_inputs"] == ["a"]
    assert result["trace"]["missing_inputs"] == ["a"]
    assert result["trace"]["reason"] == "r"
