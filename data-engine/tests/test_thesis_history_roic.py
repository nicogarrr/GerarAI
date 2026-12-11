"""Historial de tesis: el ROIC usa la definición canónica (NOPAT / capital
invertido medio), la misma del terminal (ROIC_STANDARD_V2).

Re-auditoría a10 (fix-canonicals): la tesis usaba solo el capital invertido
de cierre y daba un ROIC distinto al del terminal para el mismo ejercicio.
`history_rows` es pura: no necesita BD.
"""

import pytest

from app.services.expert_team.thesis_v2 import history_rows


def _cites(operating_income_by_year):
    """Citas anuales mínimas: ingresos y resultado operativo por ejercicio.

    Los valores de las citas van en unidades absolutas (`history_rows` los
    pasa a millones); los puntos de balance ya van en millones.
    """
    years = sorted(operating_income_by_year)
    return {
        "annual": {
            "revenue": {str(y): {"value": 1_000_000_000} for y in years},
            "operating_income": {
                str(y): {"value": operating_income_by_year[y]} for y in years
            },
        }
    }


def _points(equity, debt, cash):
    return {
        "total_equity": dict(equity),
        "total_debt": dict(debt),
        "cash_and_equivalents": dict(cash),
    }


def test_roic_uses_average_invested_capital():
    """El segundo ejercicio promedia el capital invertido con el anterior."""
    cites = _cites({2024: 200_000_000, 2025: 220_000_000})
    points = _points(
        {2024: 500.0, 2025: 550.0},
        {2024: 300.0, 2025: 400.0},
        {2024: 100.0, 2025: 150.0},
    )
    rows = history_rows(cites, "pe", points)
    # 2024: sin ejercicio anterior, capital de cierre: 500 + 300 - 100 = 700.
    assert rows[0]["roic"] == pytest.approx(150.0 / 700.0)
    # 2025: capital de cierre 550 + 400 - 150 = 800; media (700 + 800) / 2 = 750.
    # Con capital de cierre daría 165 / 800 = 0,20625; con la media, 0,22.
    assert rows[1]["roic"] == pytest.approx(165.0 / 750.0)


def test_roic_falls_back_to_current_capital_without_prior_year():
    """Un solo ejercicio: el ROIC usa el capital de cierre (fallback)."""
    cites = _cites({2024: 200_000_000})
    points = _points({2024: 500.0}, {2024: 300.0}, {2024: 100.0})
    rows = history_rows(cites, "pe", points)
    assert rows[0]["roic"] == pytest.approx(150.0 / 700.0)


def test_roic_missing_piece_is_not_available_with_reason():
    """Sin una pieza del balance del ejercicio, ROIC N/D con el motivo."""
    cites = _cites({2024: 200_000_000, 2025: 220_000_000})
    points = _points(
        {2024: 500.0, 2025: 550.0},
        {2024: 300.0, 2025: 400.0},
        {2024: 100.0},  # sin caja en 2025
    )
    rows = history_rows(cites, "pe", points)
    assert rows[0]["roic"] == pytest.approx(150.0 / 700.0)
    assert rows[1]["roic"] is None
    assert "caja" in rows[1]["roic_missing"]
