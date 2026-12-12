"""Hoja XLSX dispersa en la importación de transacciones (DoS).

Un XLSX de pocos KB con dos celdas (A1 y XFD1048576) declara millones de
filas por miles de columnas: la guarda ZIP no lo ve (descomprimido
pequeño) y el lector genérico/XTB recorría todas las filas en memoria.
La ingesta de documentos ya tenía presupuesto de dimensiones
(guard_xlsx_dimensions); la importación no lo aplicaba.
"""

import io

import pytest

from app.services.transaction_import_service import parse_file_rows


def _xlsx(cells: dict[str, object]) -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    for coordinate, value in cells.items():
        ws[coordinate] = value
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def test_hoja_dispersa_rechazada_antes_de_recorrerla():
    content = _xlsx({"A1": "ticker", "XFD1048576": 1})
    assert len(content) < 100_000  # el fichero es pequeño: el ZIP no delata nada
    with pytest.raises(ValueError, match="dimensiones del XLSX"):
        parse_file_rows(content, "extracto.xlsx")


def test_xlsx_normal_sigue_parseando():
    content = _xlsx({"A1": "ticker", "B1": "cantidad", "A2": "ACME", "B2": 3})
    headers, rows = parse_file_rows(content, "extracto.xlsx")
    assert headers == ["ticker", "cantidad"]
    assert rows == [["ACME", "3"]]
