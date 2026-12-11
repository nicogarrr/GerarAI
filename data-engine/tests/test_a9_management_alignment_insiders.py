"""Directivos usa las mismas reglas que la tabla de Insiders (auditorias
9/10/11, hallazgo 8): 175 ventas / 1.777,0 M y «0 bajo plan» en Directivos
frente a 170 ventas / 1.762,7 M y 144 con plan en la tabla, en la misma
pagina y la misma ventana de 12 meses.

Causas: Directivos contaba las repeticiones exactas entre filings, aceptaba
P/S con el sentido (A/D) cambiado y solo miraba la evidencia XML explicita
de plan 10b5-1, ignorando la deteccion del parser (checkbox/nota al pie)
que si usa la tabla. Los stubs son SimpleNamespace con los atributos que
lee ``insider_windows`` (via ``transaction_value`` y ``nature_of``).
"""

from datetime import date
from types import SimpleNamespace

from app.services.insider_summary import plan_10b5_1
from app.services.management_alignment import insider_windows

URL = "https://www.sec.gov/Archives/edgar/data/1045810/0001-index.html"


def _tx(**overrides):
    tx = SimpleNamespace(
        insider="Teter Timothy S.",
        insider_cik="0001234567",
        tx_date="2026-11-19",
        code="S",
        shares=1000,
        price=150.0,
        value=None,
        is_derivative=False,
        acquired_disposed="D",
        rule_10b5_1=True,
        data_quality={},
        form="4",
        source_url=URL,
        accession_number="acc-1",
    )
    for key, value in overrides.items():
        setattr(tx, key, value)
    return tx


def _twelve_months(rows):
    today = date(2026, 12, 11)
    windows = insider_windows([(tx, "2026-11-20") for tx in rows], today)
    return next(w for w in windows if w["months"] == 12)


def test_misma_venta_en_dos_filings_cuenta_una_vez():
    window = _twelve_months([
        _tx(accession_number="acc-1", data_quality={"holdings_after": 9000, "ownership": "D", "security_title": "Common stock"}),
        _tx(accession_number="acc-2", data_quality={"holdings_after": 9000, "ownership": "D", "security_title": "Common stock"}),
    ])
    assert len(window["groups"]["planned_sales"]) + len(window["groups"]["unknown_sales"]) == 1


def test_venta_con_sentido_cambiado_no_es_venta_de_mercado():
    window = _twelve_months([_tx(acquired_disposed="A")])
    assert window["groups"]["planned_sales"] == []
    assert window["groups"]["unknown_sales"] == []
    assert window["groups"]["unplanned_sales"] == []


def test_plan_del_parser_cuenta_como_bajo_plan():
    # rule_10b5_1 True (checkbox/nota al pie) sin evidencia XML explicita.
    assert plan_10b5_1(_tx(rule_10b5_1=True, data_quality={})) is True
    window = _twelve_months([_tx(rule_10b5_1=True, data_quality={})])
    assert len(window["groups"]["planned_sales"]) == 1
    assert window["groups"]["unknown_sales"] == []


def test_sin_senal_de_plan_es_desconocido_no_sin_plan():
    assert plan_10b5_1(_tx(rule_10b5_1=False, data_quality={})) is None
    window = _twelve_months([_tx(rule_10b5_1=False, data_quality={})])
    assert len(window["groups"]["unknown_sales"]) == 1
    assert window["groups"]["unplanned_sales"] == []


def test_evidencia_explicita_de_no_plan_es_sin_plan():
    assert plan_10b5_1(_tx(rule_10b5_1=False, data_quality={"alignment_10b5_1": False})) is False
    window = _twelve_months([_tx(rule_10b5_1=False, data_quality={"alignment_10b5_1": False})])
    assert len(window["groups"]["unplanned_sales"]) == 1


def test_limite_inferior_exclusivo_como_insider_summary():
    # 12 meses antes del 11-dic-2026 es el 11-dic-2025: una operacion justo
    # ese dia queda fuera en ambas vistas (eff > cutoff).
    window = _twelve_months([_tx(tx_date="2025-12-11")])
    assert window["groups"]["planned_sales"] == []
    assert window["groups"]["unknown_sales"] == []
