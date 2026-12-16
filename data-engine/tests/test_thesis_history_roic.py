"""Historial de tesis: el ROIC usa la definición canónica (NOPAT / capital
invertido medio), la misma del terminal (ROIC_STANDARD_V2).

Re-auditoría a10 (fix-canonicals): la tesis usaba solo el capital invertido
de cierre y daba un ROIC distinto al del terminal para el mismo ejercicio.
`history_rows` es pura: no necesita BD.

El impuesto también es el canónico: tipo efectivo del ejercicio (gasto por
impuestos / resultado antes de impuestos) y, sin pareja coherente, el mismo
fallback estatutario declarado del terminal (21 %). Antes era un 25 % fijo
silencioso: con resultado operativo 200 y capital 700 la tesis pintaba
21,4 % donde el terminal, con tipo efectivo del 10 %, pinta 25,7 %.
"""

import pytest

from app.services.expert_team.thesis_v2 import ROIC_TAX_FALLBACK, history_rows


def _cites(operating_income_by_year, tax_by_year=None):
    """Citas anuales mínimas: ingresos y resultado operativo por ejercicio.

    Los valores de las citas van en unidades absolutas (`history_rows` los
    pasa a millones); los puntos de balance ya van en millones.
    `tax_by_year`: {ejercicio: (resultado antes de impuestos, gasto fiscal)}.
    """
    years = sorted(operating_income_by_year)
    annual = {
        "revenue": {str(y): {"value": 1_000_000_000} for y in years},
        "operating_income": {
            str(y): {"value": operating_income_by_year[y]} for y in years
        },
    }
    if tax_by_year:
        annual["income_before_tax"] = {
            str(y): {"value": pair[0]} for y, pair in tax_by_year.items()
        }
        annual["income_tax_expense"] = {
            str(y): {"value": pair[1]} for y, pair in tax_by_year.items()
        }
    return {"annual": annual}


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
    # Sin pareja fiscal en las citas manda el fallback del terminal (21 %):
    # NOPAT 2024 = 200 * 0,79 = 158; capital de cierre 500 + 300 - 100 = 700.
    assert rows[0]["roic"] == pytest.approx(158.0 / 700.0)
    assert rows[0]["roic_tax_rate"] == ROIC_TAX_FALLBACK == 0.21
    assert rows[0]["roic_tax_source"] == "statutory_fallback"
    # 2025: capital de cierre 550 + 400 - 150 = 800; media (700 + 800) / 2 = 750.
    assert rows[1]["roic"] == pytest.approx(173.8 / 750.0)


def test_roic_falls_back_to_current_capital_without_prior_year():
    """Un solo ejercicio: el ROIC usa el capital de cierre (fallback)."""
    cites = _cites({2024: 200_000_000})
    points = _points({2024: 500.0}, {2024: 300.0}, {2024: 100.0})
    rows = history_rows(cites, "pe", points)
    assert rows[0]["roic"] == pytest.approx(158.0 / 700.0)


def test_roic_uses_effective_tax_rate_of_the_year():
    """Con pareja fiscal coherente, el NOPAT usa el tipo efectivo, no un fijo."""
    # Resultado antes de impuestos 250, gasto 25: tipo efectivo 10 %.
    # NOPAT = 200 * 0,90 = 180 sobre capital 700 -> 25,7 %, el del terminal;
    # con el 25 % fijo anterior salía 21,4 %.
    cites = _cites({2024: 200_000_000}, {2024: (250_000_000, 25_000_000)})
    points = _points({2024: 500.0}, {2024: 300.0}, {2024: 100.0})
    rows = history_rows(cites, "pe", points)
    assert rows[0]["roic"] == pytest.approx(180.0 / 700.0)
    assert rows[0]["roic_tax_rate"] == pytest.approx(0.10)
    assert rows[0]["roic_tax_source"] == "reported_income_statement"


def test_roic_incoherent_tax_pair_uses_declared_fallback():
    """Pretax negativo o tipo fuera de [0, 1]: fallback declarado, no invento."""
    points = _points({2024: 500.0}, {2024: 300.0}, {2024: 100.0})
    for pair in ((-50_000_000, 10_000_000), (100_000_000, 150_000_000)):
        rows = history_rows(_cites({2024: 200_000_000}, {2024: pair}), "pe", points)
        assert rows[0]["roic"] == pytest.approx(158.0 / 700.0)
        assert rows[0]["roic_tax_source"] == "statutory_fallback"


def test_roic_missing_piece_is_not_available_with_reason():
    """Sin una pieza del balance del ejercicio, ROIC N/D con el motivo."""
    cites = _cites({2024: 200_000_000, 2025: 220_000_000})
    points = _points(
        {2024: 500.0, 2025: 550.0},
        {2024: 300.0, 2025: 400.0},
        {2024: 100.0},  # sin caja en 2025
    )
    rows = history_rows(cites, "pe", points)
    assert rows[0]["roic"] == pytest.approx(158.0 / 700.0)
    assert rows[1]["roic"] is None
    assert "caja" in rows[1]["roic_missing"]
