"""Rango de escenarios en la lectura canónica del valor justo.

La cifra de 1 segundo no puede ser un punto con precisión falsa: viaja con
el rango bajista–alcista DE LA MISMA tesis/corrida que la produce, en la
misma base por acción cotizada. Sin ambos extremos positivos no hay rango
(nunca se reconstruye), y si la cifra se retiene por divisa/base sin
verificar, el rango se retiene con ella.
"""
from datetime import date, timedelta

from app.services.fair_value_service import Candidate, _scenario_range, choose

TODAY = date(2026, 12, 12)


def test_reading_carries_range_from_same_candidate():
    thesis = Candidate(
        value=100.0, as_of=TODAY - timedelta(days=2), thesis_version=4,
        range_low=70.0, range_high=140.0,
    )
    out = choose(thesis, None, today=TODAY)
    assert out["value"] == 100.0
    assert out["scenario_range"] == {"low": 70.0, "high": 140.0}


def test_no_range_without_both_positive_extremes():
    for low, high in [(None, 140.0), (70.0, None), (0.0, 140.0), (140.0, 70.0), (100.0, 100.0)]:
        thesis = Candidate(
            value=100.0, as_of=TODAY, thesis_version=1,
            range_low=low, range_high=high,
        )
        assert choose(thesis, None, today=TODAY)["scenario_range"] is None


def test_no_value_reading_has_null_range():
    out = choose(None, None, today=TODAY)
    assert out["value"] is None
    assert out["scenario_range"] is None


def test_scenario_range_uses_listed_values_for_adr():
    payload = {
        "adr_ratio": 8,
        "listed_share_values": {"bear": 80.0, "base": 100.0, "bull": 130.0},
    }
    # Los fallback por ordinaria (10/16) NO se mezclan con el precio del ADR.
    assert _scenario_range(payload, 10.0, 16.25) == {"range_low": 80.0, "range_high": 130.0}


def test_scenario_range_withheld_for_adr_without_listed_values():
    payload = {"adr_ratio": 8}
    assert _scenario_range(payload, 10.0, 16.25) == {"range_low": None, "range_high": None}


def test_scenario_range_plain_fallbacks():
    assert _scenario_range({}, 70.0, 140.0) == {"range_low": 70.0, "range_high": 140.0}
    assert _scenario_range({}, None, 140.0) == {"range_low": None, "range_high": None}


def test_reading_carries_base_expected_and_blockers_from_same_run():
    # Forma BRK.B: esperado 238 y base 268 de la MISMA corrida orientativa.
    # Antes la lectura solo llevaba el esperado y el Resumen enseñaba un base
    # de otro modelo frente a una Valoración «bloqueada sin razones».
    from app.services.fair_value_service import _base_expected, _blockers_of

    payload = {
        "expected_value": 238.0, "base_value": 268.0,
        "publication_blockers": ["traceable_wacc"],
        "trace": {"publication_blockers": ["traceable_wacc", "consenso_sin_conciliar"]},
    }
    assert _base_expected(payload, 268.0, 238.0) == {"base_value": 268.0, "expected_value": 238.0}
    assert _blockers_of(payload) == ("traceable_wacc", "consenso_sin_conciliar")
    engine = Candidate(
        value=238.0, as_of=TODAY, publishable=False,
        base_value=268.0, expected_value=238.0,
        publication_blockers=_blockers_of(payload),
    )
    out = choose(None, engine, today=TODAY)
    assert out["value"] == 238.0
    assert out["base_value"] == 268.0
    assert out["expected_value"] == 238.0
    assert out["publication_blockers"] == ["traceable_wacc", "consenso_sin_conciliar"]


def test_withheld_expected_is_not_dressed_as_base():
    from app.services.fair_value_service import _base_expected

    payload = {"scenario_notes": {"expected": "esperado retenido"}}
    assert _base_expected(payload, 268.0, 238.0) == {"base_value": 268.0, "expected_value": None}
    # ADR sin valores cotizados: ni base ni esperado por ordinaria.
    assert _base_expected({"adr_ratio": 8}, 268.0, 238.0) == {"base_value": None, "expected_value": None}


def test_engine_block_reason_names_blockers_and_note():
    from types import SimpleNamespace

    from app.services.fair_value_service import _engine_block

    model = SimpleNamespace(
        status="insufficient_data", created_at=TODAY,
        calculation_trace={
            "missing_inputs": ["net_debt"],
            "publication_blockers": ["traceable_wacc"],
            "scenario_notes": {"expected": "esperado N/D por equity negativo"},
        },
    )
    block = _engine_block(model)  # type: ignore[arg-type]
    assert block.blockers == ("traceable_wacc",)
    assert "traceable_wacc" in block.reason
    assert "net_debt" in block.reason
    assert "esperado N/D" in block.reason


def test_range_must_contain_base_expected_and_value():
    # Rango 70-140 con base 268 (otra corrida): no se pinta junto a la cifra.
    for kwargs in (
        {"base_value": 268.0, "expected_value": 100.0},
        {"base_value": 100.0, "expected_value": 50.0},
        {"base_value": None, "expected_value": None},  # value=200 fuera
    ):
        value = 200.0 if kwargs["base_value"] is None else 100.0
        thesis = Candidate(
            value=value, as_of=TODAY, thesis_version=1,
            range_low=70.0, range_high=140.0, **kwargs,
        )
        out = choose(thesis, None, today=TODAY)
        assert out["value"] == value
        assert out["scenario_range"] is None
    # Conteniendo base y esperado (bordes incluidos), el rango se conserva.
    thesis = Candidate(
        value=100.0, as_of=TODAY, thesis_version=1,
        range_low=70.0, range_high=140.0, base_value=70.0, expected_value=140.0,
    )
    assert choose(thesis, None, today=TODAY)["scenario_range"] == {"low": 70.0, "high": 140.0}


def test_tiny_positive_figures_never_round_to_zero():
    thesis = Candidate(
        value=0.00002, as_of=TODAY, thesis_version=1,
        range_low=0.00001, range_high=0.00003,
        base_value=0.00001234, expected_value=0.00002,
    )
    out = choose(thesis, None, today=TODAY)
    assert out["value"] == 0.00002
    assert out["base_value"] == 0.00001234
    assert out["expected_value"] == 0.00002
    assert out["scenario_range"] == {"low": 0.00001, "high": 0.00003}


def test_non_positive_base_expected_are_none_not_zero():
    thesis = Candidate(
        value=100.0, as_of=TODAY, thesis_version=1,
        base_value=-5.0, expected_value=float("inf"),
    )
    out = choose(thesis, None, today=TODAY)
    assert out["base_value"] is None
    assert out["expected_value"] is None


def test_stored_negative_expected_is_not_dressed_as_base():
    # Esperado ponderado guardado -3,81 sin nota ni bruto: el base
    # (15,63) NO sustituye al esperado como valor justo.
    from app.services.fair_value_service import _base_expected, listed_value

    payload = {"expected_value": -3.81, "base_value": 15.63}
    assert listed_value(payload, fallback=payload) is None
    assert listed_value({}, fallback=payload) is None
    assert _base_expected(payload, 15.63, -3.81) == {
        "base_value": 15.63, "expected_value": None,
    }
    # listed_share_values con esperado no positivo: tampoco cae al base.
    listed = {"listed_share_values": {"expected": -3.81, "base": 15.63}}
    assert listed_value(listed, fallback={"expected_value": 15.63}) is None
    # Sin esperado (ausente, no retenido) el base histórico sigue valiendo.
    assert listed_value({}, fallback={"base_value": 15.63}) == 15.63
