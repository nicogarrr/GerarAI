"""Dedup de operaciones insider identicas (auditorias 9/10/11, hallazgo 8).

Teter Timothy S. aparecia 13-15 veces vendiendo el mismo 19 nov en NVDA:
la misma operacion guardada en varios filings se contaba varias veces e
inflaba los totales de 12 meses. La regla es estricta (mismo insider, dia,
codigo, acciones, precio, derivado y sentido): tramos distintos del mismo
dia difieren en acciones o en precio y se conservan.
"""

from app.services.insider_summary import dedupe_transactions


def _row(**overrides):
    row = {
        "_key": "TETER",
        "tx_date": "2026-11-19",
        "code": "S",
        "shares": 1000,
        "price": 125.5,
        "is_derivative": False,
        "acquired_disposed": "D",
        "filing_date": "2026-11-20",
        "accession_number": "acc-1",
        "form": "4",
        "holdings_after": 100000,
        "ownership": "D",
        "_security": "Common stock",
    }
    row.update(overrides)
    return row


def test_misma_operacion_en_varios_filings_cuenta_una_vez():
    rows, removed = dedupe_transactions([
        _row(accession_number="acc-1", form="4"),
        _row(accession_number="acc-2", form="4"),
        _row(accession_number="acc-3", form="4/A"),
    ])
    assert len(rows) == 1
    assert removed == 2
    assert rows[0]["accession_number"] == "acc-1"


def test_tramos_distintos_del_mismo_dia_se_conservan():
    rows, removed = dedupe_transactions([
        _row(shares=1000, price=125.5),
        _row(shares=2000, price=125.5, accession_number="acc-2"),
        _row(shares=1000, price=126.0, accession_number="acc-3"),
    ])
    assert len(rows) == 3
    assert removed == 0


def test_mismo_dia_distinto_insider_o_codigo_se_conserva():
    rows, removed = dedupe_transactions([
        _row(),
        _row(_key="OTRO", accession_number="acc-2"),
        _row(code="P", acquired_disposed="A", accession_number="acc-3"),
    ])
    assert len(rows) == 3
    assert removed == 0


def test_conserva_multiplicidad_en_una_misma_presentacion():
    rows, removed = dedupe_transactions([_row(), _row(), _row(accession_number="acc-2")])
    assert len(rows) == 2
    assert removed == 1


def test_no_presume_duplicado_solo_por_precio_y_volumen():
    rows, removed = dedupe_transactions([
        _row(holdings_after=None), _row(holdings_after=None, accession_number="acc-2"),
        _row(holdings_after=50000, accession_number="acc-3"),
        _row(holdings_after=50001, accession_number="acc-4"),
    ])
    assert len(rows) == 4
    assert removed == 0
