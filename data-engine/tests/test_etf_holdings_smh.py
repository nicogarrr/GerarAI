"""SMH (VanEck Semiconductor ETF, US): Excel oficial «Daily Holdings (%)».

Formato verificado contra el fichero real descargado de vaneck.com el
10-dic-2026 (25 posiciones, 99,91 % total, corte 08-dic-2026).
"""

import io
import zipfile
from datetime import date
from decimal import Decimal
from xml.sax.saxutils import escape

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.entities import Base, EtfHolding
from app.services import etf_holdings as eh

DIRECT = "https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/downloads/holdings/"
PAGE = "https://www.vaneck.com/us/en/investments/semiconductor-etf-smh/holdings/"

# Filas copiadas del fichero real SMH del 08-dic-2026.
REAL_ROWS = [
    ["1", "NVDA", "Nvidia Corp", "BBG000BBJQV0", "65,658,754", "Stock", "$8,526,445,794.44", " -- ", "15.84%"],
    ["2", "TSM", "Taiwan Semiconductor Manufacturing Co L", "BBG000BD8ZK0", "15,688,931", "Stock", "$5,297,210,662.84", " -- ", "9.84%"],
    ["3", "AVGO", "Broadcom Inc", "BBG00KHY5S69", "11,471,917", "Stock", "$3,579,696,980.68", " -- ", "6.65%"],
    ["26", " -- ", "Other/Cash", " -- ", " -- ", "Cash", "$10,000.00", " -- ", "0.01%"],
]
FILLER_TICKERS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ", "KKK", "LLL"]

COLUMNS = ["Number", "Ticker", "Holding Name", "Identifier (FIGI)", "Shares", "Asset Class", "Market Value (US$)", "Notional Value", "% of Net Assets"]


def make_xlsx_us(header: str, rows: list[list[str]], columns: list[str] | None = None) -> bytes:
    """xlsx minimo con el esquema del fichero US de VanEck (9 columnas)."""
    table = [[header] + [""] * 8, [""] * 9, columns or COLUMNS, *rows]
    strings: list[str] = []
    sheet_rows = []
    for r, cells in enumerate(table, 1):
        out = []
        for c, val in enumerate(cells):
            if val not in strings:
                strings.append(val)
            out.append(f'<x:c r="{chr(65 + c)}{r}" t="s"><x:v>{strings.index(val)}</x:v></x:c>')
        sheet_rows.append(f'<x:row r="{r}">{"".join(out)}</x:row>')
    ns = 'xmlns:x="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sst = "".join(f"<x:si><x:t>{escape(s)}</x:t></x:si>" for s in strings)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", f'<?xml version="1.0"?><x:sst {ns}>{sst}</x:sst>')
        zf.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0"?><x:worksheet {ns}><x:sheetData>{"".join(sheet_rows)}</x:sheetData></x:worksheet>')
    return buf.getvalue()


def filler() -> list[list[str]]:
    return [[str(10 + i), t, f"N{t}", "BBG0000000000", "1", "Stock", "$ 1.00", " -- ", "1.00%"] for i, t in enumerate(FILLER_TICKERS)]


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def test_parse_vaneck_us_keeps_stocks_with_weight_and_header_date():
    as_of, rows = eh.parse_vaneck_us(make_xlsx_us("Daily Holdings (%)  12/08/2026", REAL_ROWS))
    assert as_of == date(2026, 12, 8)
    assert dict(rows) == {"NVDA": Decimal("15.84"), "TSM": Decimal("9.84"), "AVGO": Decimal("6.65")}
    # Other/Cash fuera (asset class Cash, ticker « -- »).


def test_parse_vaneck_us_rejects_bad_date_weight_and_schema():
    with pytest.raises(ValueError, match="invalid equity date"):
        eh.parse_vaneck_us(make_xlsx_us("Holdings sin fecha", REAL_ROWS))
    with pytest.raises(ValueError, match="invalid equity weight"):
        eh.parse_vaneck_us(make_xlsx_us("Daily Holdings (%)  12/08/2026", [["1", "XYZ", "X", "F", "1", "Stock", "$ 1", " -- ", "n/d"]]))
    with pytest.raises(ValueError, match="unexpected holdings columns"):
        eh.parse_vaneck_us(make_xlsx_us("Daily Holdings (%)  12/08/2026", REAL_ROWS, columns=["Number", "Ticker", "Holding Name", "ISIN", "Shares", "Asset Class", "Market Value (US$)", "Notional Value", "% of Net Assets"]))


def _client(payload: bytes, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=payload) if str(request.url) == DIRECT else httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_refresh_stores_smh_and_nvda_links_to_chip(db):
    out = eh.refresh_etf_holdings(db, _client(make_xlsx_us("Daily Holdings (%)  12/08/2026", REAL_ROWS + filler())))
    assert out["SMH"].startswith("ok 15 holdings as_of 2026-12-08")
    row = db.scalar(select(EtfHolding).where(EtfHolding.etf == "SMH", EtfHolding.ticker == "NVDA"))
    assert row.weight_pct == Decimal("15.84") and row.as_of == date(2026, 12, 8) and row.source_url == DIRECT
    chips = eh.etfs_for_tickers(db, {"NVDA"}, today=date(2026, 12, 10))["NVDA"]
    assert chips[0]["ticker"] == "SMH" and chips[0]["weight_pct"] == 15.84
    assert chips[0]["currency"] == "USD"


def test_refresh_keeps_previous_when_us_download_fails(db):
    eh.refresh_etf_holdings(db, _client(make_xlsx_us("Daily Holdings (%)  12/08/2026", REAL_ROWS + filler())))
    out = eh.refresh_etf_holdings(db, _client(b"", 403))
    assert "se conserva la carga anterior" in out["SMH"]
    assert db.scalar(select(EtfHolding.weight_pct).where(EtfHolding.etf == "SMH", EtfHolding.ticker == "NVDA")) == Decimal("15.84")
