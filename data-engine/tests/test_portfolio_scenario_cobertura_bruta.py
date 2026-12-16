"""Cobertura de escenarios sobre base bruta Σ|valor|, no sobre el neto firmado.

La cobertura es una cuota de exposición estimable: tiene que vivir en
[0, 100 %] en cualquier cartera. Sobre el total firmado (posiciones +
caja con signo) salía −100 % con deuda de margen, 80 % cuando lo
estimable era el 26,7 % del bruto y N/D con cobertura completa si el
neto era negativo: la misma cifra que el reparto entre posiciones mide
sobre el bruto (Σ|posición|) aquí se medía sobre otra base. El impacto
y su % no cambian: siguen siendo variación del patrimonio neto firmado.
"""

from decimal import Decimal

import pytest

from app.services.portfolio_scenario import ScenarioPosition, build_scenario


def _tipos(positions):
    return build_scenario(
        positions, kind="rates", base_currency="EUR", shock_pp=Decimal("1")
    )


def _divisa(positions):
    return build_scenario(
        positions, kind="currency", base_currency="EUR",
        currency="USD", shock_pct=Decimal("-10"),
    )


def test_deuda_de_margen_no_da_cobertura_negativa():
    # Largo 150, corto −50, caja −50 (deuda): en tipos solo la caja es
    # estimable. Antes: −50/50 = −100 %. Bruto conocido 250, estimable
    # bruto 50 → 20 %.
    out = _tipos([
        ScenarioPosition("LARGO", "USD", Decimal("150")),
        ScenarioPosition("CORTO", "USD", Decimal("-50")),
        ScenarioPosition("Caja", "EUR", Decimal("-50"), is_cash=True),
    ])
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(0.20)
    assert out["base_total_known_base"] == pytest.approx(50.0)


def test_cobertura_completa_con_neto_negativo_no_es_nd():
    # Largo 50, corto −100: neto −50 pero todo es estimable en divisa.
    # Antes el % salía None pese a complete=True.
    out = _divisa([
        ScenarioPosition("LARGO", "USD", Decimal("50")),
        ScenarioPosition("CORTO", "USD", Decimal("-100")),
    ])
    assert out["coverage"]["complete"] is True
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(1.0)
    # El impacto % sobre un neto negativo sigue sin publicarse (ratio
    # sobre neto no positivo, misma regla que el panel de riesgo).
    assert out["total_impact_pct"] is None


def test_caja_positiva_con_cortos_mide_sobre_el_bruto():
    # Largo 60, corto −50, caja 40: antes 40/50 = 80 %; lo estimable es
    # 40 de un bruto de 150 → 26,7 %.
    out = _tipos([
        ScenarioPosition("LARGO", "USD", Decimal("60")),
        ScenarioPosition("CORTO", "USD", Decimal("-50")),
        ScenarioPosition("Caja", "EUR", Decimal("40"), is_cash=True),
    ])
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(40 / 150)


def test_cartera_larga_sin_deuda_no_cambia():
    # Sin cortos ni deuda, bruto = firmado: la cifra de siempre.
    out = _tipos([
        ScenarioPosition("LARGO", "USD", Decimal("150")),
        ScenarioPosition("Caja", "EUR", Decimal("50"), is_cash=True),
    ])
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(0.25)


def test_sin_nada_estimable_es_cero_no_negativo():
    out = _tipos([
        ScenarioPosition("LARGO", "USD", Decimal("150")),
        ScenarioPosition("CORTO", "USD", Decimal("-50")),
    ])
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(0.0)


def test_apalancamiento_extremo_sigue_en_rango():
    # Largo 10.000, corto −9.900, deuda −99: neto 1. En tipos lo
    # estimable (la deuda) es 99 de un bruto de 19.999, no 99/1 = 9.900 %.
    out = _tipos([
        ScenarioPosition("LARGO", "USD", Decimal("10000")),
        ScenarioPosition("CORTO", "USD", Decimal("-9900")),
        ScenarioPosition("Caja", "EUR", Decimal("-99"), is_cash=True),
    ])
    pct = out["coverage"]["pct_of_known_value"]
    assert pct == pytest.approx(99 / 19999)
    assert 0.0 <= pct <= 1.0


def test_sin_valor_conocido_sigue_nd_y_parcial_cuadra():
    # Valor conocido cero: no hay cuota que publicar.
    out = _divisa([ScenarioPosition("CERO", "USD", Decimal("0"))])
    assert out["coverage"]["pct_of_known_value"] is None
    # Una fila SIN_DATOS no entra ni en el numerador ni en el denominador:
    # la cuota es sobre el valor conocido, como declara el campo.
    out = _tipos([
        ScenarioPosition("LARGO", "USD", Decimal("100")),
        ScenarioPosition("SINFX", "GBP", None),
        ScenarioPosition("Caja", "EUR", Decimal("-100"), is_cash=True),
    ])
    assert out["coverage"]["pct_of_known_value"] == pytest.approx(0.5)
    assert out["coverage"]["complete"] is False
