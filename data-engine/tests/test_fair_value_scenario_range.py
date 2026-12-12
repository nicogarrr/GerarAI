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
