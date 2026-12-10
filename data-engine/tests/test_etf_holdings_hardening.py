"""Bordes de parseo y limites de descarga de etf_holdings (10-dic-2026)."""

import io
import zipfile
from decimal import Decimal
from xml.sax.saxutils import escape

import httpx
import pytest

from app.services import etf_holdings as eh

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _xlsx(
    sheet_xml: str, shared: str = f'<sst xmlns="{NS}"></sst>', extra: dict | None = None,
    compression: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as zf:
        zf.writestr("xl/sharedStrings.xml", shared)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        for name, body in (extra or {}).items():
            zf.writestr(name, body)
    return buf.getvalue()


def _sheet(rows: str) -> str:
    return f'<worksheet xmlns="{NS}"><sheetData>{rows}</sheetData></worksheet>'


def test_pct_bordes():
    assert eh._pct("12.5%", fraction=False) == Decimal("12.5")
    assert eh._pct("1,234", fraction=False) is None  # 1234 > 100
    assert eh._pct("0.25", fraction=True) == Decimal("25.00")
    assert eh._pct("abc", fraction=False) is None
    assert eh._pct(None, fraction=False) is None
    assert eh._pct("-1", fraction=False) is None
    assert eh._pct("101", fraction=False) is None
    assert eh._pct("1.5", fraction=True) is None
    assert eh._pct("NaN", fraction=False) is None


def test_parse_procure_errores():
    head = "StockTicker,Weightings,Date\n"
    with pytest.raises(ValueError, match="invalid equity date"):
        eh.parse_procure(head + "AAPL,5,no-fecha\n")
    with pytest.raises(ValueError, match="invalid equity weight"):
        eh.parse_procure(head + "AAPL,abc,01/02/2026\n")
    with pytest.raises(ValueError, match="mixed snapshot dates"):
        eh.parse_procure(head + "AAPL,5,01/02/2026\nMSFT,4,01/03/2026\n")
    as_of, rows = eh.parse_procure("\ufeff" + head + "XYZ LN,5,01/02/2026\nAAPL,5,01/02/2026\n")
    assert [r[0] for r in rows] == ["AAPL"] and as_of.isoformat() == "2026-01-02"


def test_parse_tema_errores_y_filtros():
    head = "ticker,percent_of_nav,is_cash,cusip,country,holdings_date\n"
    ok = "AAPL,0.05,0,037833100,United States,2026-01-02\n"
    assert eh.parse_tema(head + ok)[1] == [("AAPL", Decimal("5.00"))]
    # Cash, sin CUSIP y no EE.UU. se excluyen sin error.
    skipped = (
        "AAPL,0.05,1,037833100,United States,2026-01-02\n"
        "AAPL,0.05,0,,United States,2026-01-02\n"
        "AAPL,0.05,0,037833100,Japan,2026-01-02\n"
    )
    assert eh.parse_tema(head + skipped) == (None, [])
    with pytest.raises(ValueError, match="invalid equity date"):
        eh.parse_tema(head + "AAPL,0.05,0,037833100,United States,mal\n")
    with pytest.raises(ValueError, match="invalid equity weight"):
        eh.parse_tema(head + "AAPL,9,0,037833100,United States,2026-01-02\n")
    with pytest.raises(ValueError, match="mixed snapshot dates"):
        eh.parse_tema(head + ok + "MSFT,0.04,0,594918104,United States,2026-01-03\n")


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_download_bytes_ok_y_limites():
    assert eh._download_bytes(_client(lambda r: httpx.Response(200, content=b"abc")), "https://x.test/a") == b"abc"
    big = b"x" * (eh.MAX_DOWNLOAD_BYTES + 1)
    with pytest.raises(ValueError, match="download bytes"):
        eh._download_bytes(_client(lambda r: httpx.Response(200, content=big)), "https://x.test/a")
    # Sin content-length (cuerpo en streaming): manda el limite acumulado, exacto al byte.
    exact = eh._download_bytes(_client(lambda r: httpx.Response(200, stream=httpx.ByteStream(b"x" * eh.MAX_DOWNLOAD_BYTES))), "https://x.test/a")
    assert len(exact) == eh.MAX_DOWNLOAD_BYTES
    with pytest.raises(ValueError, match="ETF resource limit: download bytes"):
        eh._download_bytes(
            _client(lambda r: httpx.Response(200, stream=httpx.ByteStream(b"x" * (eh.MAX_DOWNLOAD_BYTES + 1)))),
            "https://x.test/a",
        )
    with pytest.raises(ValueError, match="declared download bytes"):
        eh._download_bytes(
            _client(lambda r: httpx.Response(200, content=b"a", headers={"content-length": str(eh.MAX_DOWNLOAD_BYTES + 1)})),
            "https://x.test/a",
        )
    with pytest.raises(ValueError, match="declared download bytes"):
        eh._download_bytes(
            _client(lambda r: httpx.Response(200, content=b"a", headers={"content-length": "abc"})), "https://x.test/a"
        )
    with pytest.raises(ValueError, match="encoded HTTP body"):
        eh._download_bytes(
            _client(lambda r: httpx.Response(200, content=b"a", headers={"content-encoding": "gzip"})), "https://x.test/a"
        )


def test_download_bytes_redirects():
    def hop(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return httpx.Response(302, headers={"location": "/b"})
        return httpx.Response(200, content=b"final")

    assert eh._download_bytes(_client(hop), "https://x.test/a") == b"final"
    with pytest.raises(ValueError, match="redirect without location"):
        eh._download_bytes(_client(lambda r: httpx.Response(302)), "https://x.test/a")
    with pytest.raises(ValueError, match="non-HTTPS redirect"):
        eh._download_bytes(
            _client(lambda r: httpx.Response(302, headers={"location": "http://x.test/b"})), "https://x.test/a"
        )
    with pytest.raises(ValueError, match="redirect count"):
        eh._download_bytes(
            _client(lambda r: httpx.Response(302, headers={"location": "/loop"})), "https://x.test/a"
        )
    with pytest.raises(httpx.HTTPStatusError):
        eh._download_bytes(_client(lambda r: httpx.Response(404)), "https://x.test/a")


def test_xlsx_rows_limites_de_zip(monkeypatch):
    sheet = _sheet('<row r="1"><c r="A1" t="inlineStr"><is><t>hola</t></is></c></row>')
    assert eh._xlsx_rows(_xlsx(sheet), 2) == [["hola", ""]]
    monkeypatch.setattr(eh, "MAX_DOWNLOAD_BYTES", 10)
    with pytest.raises(ValueError, match="workbook bytes"):
        eh._xlsx_rows(_xlsx(sheet))
    monkeypatch.undo()
    monkeypatch.setattr(eh, "MAX_XLSX_ENTRIES", 1)
    with pytest.raises(ValueError, match="ZIP entries"):
        eh._xlsx_rows(_xlsx(sheet))
    monkeypatch.undo()
    monkeypatch.setattr(eh, "MAX_XLSX_TOTAL_BYTES", 10)
    with pytest.raises(ValueError, match="ZIP total bytes"):
        eh._xlsx_rows(_xlsx(sheet))
    monkeypatch.undo()
    monkeypatch.setattr(eh, "MAX_XLSX_MEMBER_BYTES", 10)
    with pytest.raises(ValueError, match="ZIP member bytes"):
        eh._xlsx_rows(_xlsx(sheet))
    monkeypatch.undo()
    monkeypatch.setattr(eh, "MAX_XLSX_COMPRESSION_RATIO", 0)
    with pytest.raises(ValueError, match="compression ratio"):
        eh._xlsx_rows(_xlsx(sheet))


def test_xlsx_rows_limite_de_filas(monkeypatch):
    rows = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>x</t></is></c></row>' for i in range(1, 4))
    monkeypatch.setattr(eh, "MAX_XLSX_ROWS", 2)
    with pytest.raises(ValueError, match="worksheet rows"):
        eh._xlsx_rows(_xlsx(_sheet(rows)))


@pytest.mark.parametrize(
    "row",
    [
        '<row r="1"><c r="A9"><v>1</v></c></row>',  # fila de la celda no coincide
        '<row r="1"><c r="AA1"><v>1</v></c></row>',  # columna de 2 letras
        '<row r="1"><c r="H1"><v>1</v></c></row>',  # fuera de rango (7 columnas)
        '<row r="1"><c r="A1"><v>1</v></c><c r="A1"><v>2</v></c></row>',  # duplicada
        '<row r="1"><c r="A1" t="s"><v>5</v></c></row>',  # indice compartido fuera de rango
        '<row r="1"><c r="A1" t="s"><v>x</v></c></row>',  # indice no decimal
    ],
)
def test_xlsx_rows_esquema_invalido(row):
    with pytest.raises(ValueError, match="ETF schema"):
        eh._xlsx_rows(_xlsx(_sheet(row)))


def test_xlsx_rows_cadena_compartida_y_celda_vacia():
    shared = f'<sst xmlns="{NS}"><si><t>NVDA</t></si></sst>'
    sheet = _sheet('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"/></row>')
    assert eh._xlsx_rows(_xlsx(sheet, shared), 2) == [["NVDA", ""]]


def _sizes(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.infolist()


_FILA = '<row r="1"><c r="A1" t="inlineStr"><is><t>hola</t></is></c></row>'


def test_frontera_exacta_bytes_del_libro(monkeypatch):
    data = _xlsx(_sheet(_FILA))
    monkeypatch.setattr(eh, "MAX_DOWNLOAD_BYTES", len(data))
    assert eh._xlsx_rows(data, 2) == [["hola", ""]]  # MAX pasa
    monkeypatch.setattr(eh, "MAX_DOWNLOAD_BYTES", len(data) - 1)
    with pytest.raises(ValueError, match="workbook bytes"):  # MAX+1 rechaza
        eh._xlsx_rows(data, 2)


def test_frontera_exacta_total_descomprimido(monkeypatch):
    data = _xlsx(_sheet(_FILA))
    total = sum(e.file_size for e in _sizes(data))
    monkeypatch.setattr(eh, "MAX_XLSX_TOTAL_BYTES", total)
    assert eh._xlsx_rows(data, 2) == [["hola", ""]]
    monkeypatch.setattr(eh, "MAX_XLSX_TOTAL_BYTES", total - 1)
    with pytest.raises(ValueError, match="ZIP total bytes"):
        eh._xlsx_rows(data, 2)


def test_frontera_exacta_miembro(monkeypatch):
    data = _xlsx(_sheet(_FILA))
    biggest = max(e.file_size for e in _sizes(data))
    monkeypatch.setattr(eh, "MAX_XLSX_MEMBER_BYTES", biggest)
    assert eh._xlsx_rows(data, 2) == [["hola", ""]]  # tambien cubre len(content) == MAX
    monkeypatch.setattr(eh, "MAX_XLSX_MEMBER_BYTES", biggest - 1)
    with pytest.raises(ValueError, match="ZIP member bytes"):
        eh._xlsx_rows(data, 2)


def test_frontera_exacta_ratio_de_compresion(monkeypatch):
    # ZIP_STORED: file_size == compress_size, ratio exacto 1.
    data = _xlsx(_sheet(_FILA), compression=zipfile.ZIP_STORED)
    monkeypatch.setattr(eh, "MAX_XLSX_COMPRESSION_RATIO", 1)
    assert eh._xlsx_rows(data, 2) == [["hola", ""]]
    monkeypatch.setattr(eh, "MAX_XLSX_COMPRESSION_RATIO", 0)
    with pytest.raises(ValueError, match="compression ratio"):
        eh._xlsx_rows(data, 2)


def test_indice_compartido_igual_a_len_es_valueerror_no_indexerror():
    shared = f'<sst xmlns="{NS}"><si><t>NVDA</t></si></sst>'
    sheet = _sheet('<row r="1"><c r="A1" t="s"><v>1</v></c></row>')
    with pytest.raises(ValueError, match="invalid shared string index"):
        eh._xlsx_rows(_xlsx(sheet, shared), 2)
    ok = _sheet('<row r="1"><c r="A1" t="s"><v>0</v></c></row>')
    assert eh._xlsx_rows(_xlsx(ok, shared), 2) == [["NVDA", ""]]


def _vaneck_us_book(date_text: str, rows: list[list[str]]) -> bytes:
    def cell(col: int, row: int, text: str) -> str:
        return f'<c r="{chr(65 + col)}{row}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'

    def line(n: int, cells: list[str]) -> str:
        return f'<row r="{n}">' + "".join(cell(i, n, c) for i, c in enumerate(cells) if c != "") + "</row>"

    xml = [line(1, [f"Daily Holdings (%) {date_text}"]), line(2, ["x"]), line(3, eh._VANECK_US_COLUMNS)]
    xml += [line(4 + i, r) for i, r in enumerate(rows)]
    return _xlsx(_sheet("".join(xml)))


def _us_row(ticker: str, kind: str = "Stock", pct: str = "5.5") -> list[str]:
    return ["1", ticker, "Name", "BBG000", "10", kind, "100", "100", pct]


def test_parse_vaneck_us_fecha_imposible_es_valueerror():
    # Casa con la regex de cabecera pero no es una fecha real (mes 13).
    with pytest.raises(ValueError, match="invalid equity date"):
        eh.parse_vaneck_us(_vaneck_us_book("13/45/2026", [_us_row("NVDA")]))


def test_parse_vaneck_us_filtra_no_stock_y_tickers_invalidos():
    book = _vaneck_us_book(
        "12/09/2026",
        [
            _us_row("NVDA"),
            _us_row("CASH", kind="Cash & Other"),
            _us_row("9412 JP"),  # ticker no EE.UU.: se salta sin error
        ],
    )
    as_of, rows = eh.parse_vaneck_us(book)
    assert as_of.isoformat() == "2026-12-09"
    assert rows == [("NVDA", Decimal("5.5"))]
    with pytest.raises(ValueError, match="invalid equity weight"):
        eh.parse_vaneck_us(_vaneck_us_book("12/09/2026", [_us_row("NVDA", pct="abc")]))
