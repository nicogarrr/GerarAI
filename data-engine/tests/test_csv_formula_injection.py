"""Formula-injection en CSV exportados: el ranking de foso no escapaba
nombre/sector (venidos de proveedores) como sí hacía la exportación anual.
"""

from app.core.csv_safe import csv_safe_cell
from app.services.moat_ranking_service import _csv_rows


def test_csv_safe_cell():
    assert csv_safe_cell("=2+5") == "'=2+5"
    assert csv_safe_cell("  @SUM(A1)") == "'  @SUM(A1)"
    assert csv_safe_cell("\t=2+5") == "'\t=2+5"
    assert csv_safe_cell("ACME") == "ACME"
    assert csv_safe_cell(-1.5) == -1.5
    assert csv_safe_cell(None) is None


def test_moat_ranking_csv_escapa_nombre_y_sector():
    payload = {
        "evaluated": [{
            "ticker": "ACME",
            "name": "=2+5",
            "sector": "@SUM(A1)",
            "country": "ES",
            "aggregate": 3.5,
            "evaluated_categories": 2,
            "assessed_categories": 2,
            "market_structure": {"structure": "oligopolio"},
            "score_versions": ["v1"],
        }],
        "not_evaluable": [],
    }
    text = _csv_rows(payload)
    assert "'=2+5" in text
    assert "'@SUM(A1)" in text
    assert ",3.5," in text
