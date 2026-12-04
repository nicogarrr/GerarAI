"""Regla B paso 2: recuperacion de huecos de total_debt con fuentes gratuitas.

Cadena fijada (3-dic-2026, aprobado por Nico): hueco -> (1) FMP balance-sheet
totalDebt -> (2) instancia XBRL del filing anual de ese ejercicio -> (3) balance
anual de yfinance. La primera cifra documentada gana con fuente citada; si
ninguna la tiene, el hueco se queda con su motivo. Nada se inventa.
"""

import sys
import types

import pandas as pd
import pytest

import app.services.financial_ingestion_service as fis
from app.services.financial_ingestion_service import (
    _annual_filings_by_report_date,
    _recover_total_debt_gaps,
)

END = "2024-12-31"


def _gap_notes(*ends):
    return {
        end: {
            "reason": "declared_zero_contradicted_but_no_positive_total",
            "dropped_zero_tags": ["DebtLongtermAndShorttermCombinedAmount"],
            "positive_debt_evidence": {"FinanceLeaseLiability": "100"},
        }
        for end in ends
    }


class _FakeFMP:
    def __init__(self, rows, configured=True):
        self._rows = rows
        self._configured = configured

    def configured(self):
        return self._configured

    async def balance_sheet(self, ticker, limit=10):
        return self._rows


class _FakeSEC:
    def __init__(self, submissions):
        self._last_submissions_payload = submissions

    async def filing_document(self, url):
        return b"<xbrl/>", "text/xml"


def _submissions(**overrides):
    recent = {
        "form": ["10-K"],
        "accessionNumber": ["0000000000-25-000002"],
        "filingDate": ["2025-02-10"],
        "reportDate": [END],
        "primaryDocument": ["f-20241231.htm"],
        "isXBRL": [1],
    }
    recent.update(overrides)
    return {"filings": {"recent": recent}}


def test_annual_filings_by_report_date_indexa_solo_anuales_xbrl():
    subs = _submissions(
        form=["10-K", "10-Q", "8-K", "20-F"],
        accessionNumber=["a1", "a2", "a3", "a4"],
        filingDate=["2025-02-10"] * 4,
        reportDate=[END, "2024-09-30", "2024-12-31", "2023-12-31"],
        primaryDocument=["p1", "p2", "p3", "p4"],
        isXBRL=[1, 1, 0, 1],
    )
    filings = _annual_filings_by_report_date(subs)
    assert filings[END] == {
        "form": "10-K", "accn": "a1", "filed": "2025-02-10",
        "report": END, "primary": "p1",
    }
    assert filings["2023-12-31"]["form"] == "20-F"
    assert "2024-09-30" not in filings  # 10-Q no es anual
    assert len(filings) == 2  # el 8-K sin XBRL tampoco entra


@pytest.mark.anyio
async def test_fmp_total_debt_recupera_el_hueco_con_fuente_citada(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(
        fis, "FMPClient",
        lambda: _FakeFMP([{"date": END, "totalDebt": 5_000_000_000, "fillingDate": "2025-02-11"}]),
    )
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    entry = recovered[END]
    assert entry["val"] == 5_000_000_000
    assert entry["_concept"] == "fmp:totalDebt"
    assert entry["_third_party_recovered"] is True
    assert entry["_recovered_from"]["source"] == "fmp_balance_sheet"
    assert notes[END]["recovered_via"]["source"] == "fmp_balance_sheet"
    # El motivo del hueco NO se borra: documenta el 0 declarado contradictorio.
    assert notes[END]["reason"] == "declared_zero_contradicted_but_no_positive_total"


@pytest.mark.anyio
async def test_fmp_gana_aunque_yfinance_tambien_tenga_la_cifra(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(
        fis, "FMPClient", lambda: _FakeFMP([{"date": END, "totalDebt": 100}])
    )
    monkeypatch.setattr(
        fis, "_yfinance_total_debt_by_end",
        lambda ticker: _async_return({END: 999}),
    )
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert recovered[END]["_recovered_from"]["source"] == "fmp_balance_sheet"
    assert recovered[END]["val"] == 100


async def _async_return(value):
    return value


@pytest.mark.anyio
async def test_instancia_xbrl_del_filing_recupera_cuando_fmp_no_tiene_el_cierre(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(fis, "FMPClient", lambda: _FakeFMP([], configured=True))
    # Hermetico: sin este stub, si el paso 2 no recupera, el paso 3 llama a yfinance REAL
    # (XYZ = Block, 7.918.613.000 en el gate con red) y el fallo sale como un numero absurdo.
    monkeypatch.setattr(fis, "_yfinance_total_debt_by_end", lambda ticker: _async_return({}))
    parsed = {
        "us-gaap": {
            "LongTermDebt": {
                "units": {
                    "USD": [
                        {"end": END, "val": 700, "form": "10-K", "fp": "FY",
                         "filed": "2025-02-10", "accn": "0000000000-25-000002"}
                    ]
                }
            }
        }
    }
    from app.services.connectors import sec_filing_instance as fin

    monkeypatch.setattr(fin, "parse_instance", lambda *a, **k: parsed)
    recovered = await _recover_total_debt_gaps(
        _FakeSEC(_submissions()), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert END in recovered, "el paso 2 (instancia XBRL del filing) no recupero el cierre"
    entry = recovered[END]
    assert entry["_recovered_from"]["source"] == "sec_filing_instance"
    assert entry["val"] == 700
    assert entry["_concept"] == "LongTermDebt@filing_instance"
    assert entry["_recovered_from"]["source"] == "sec_filing_instance"
    assert entry["_recovered_from"]["accession"] == "0000000000-25-000002"
    # Dato del propio emisor (documento oficial): NO es tercera parte.
    assert "_third_party_recovered" not in entry
    assert notes[END]["recovered_via"]["source"] == "sec_filing_instance"


@pytest.mark.anyio
async def test_yfinance_recupera_cuando_fmp_e_instancia_no_tienen_el_cierre(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(fis, "FMPClient", lambda: _FakeFMP([], configured=False))
    monkeypatch.setattr(
        fis, "_yfinance_total_debt_by_end",
        lambda ticker: _async_return({END: 321_000_000}),
    )
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    entry = recovered[END]
    assert entry["val"] == 321_000_000
    assert entry["_concept"] == "yfinance:TotalDebt"
    assert entry["_third_party_recovered"] is True
    assert notes[END]["recovered_via"]["source"] == "yfinance_balance_sheet"


@pytest.mark.anyio
async def test_ninguna_fuente_tiene_el_cierre_y_el_hueco_queda_con_su_motivo(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(fis, "FMPClient", lambda: _FakeFMP([], configured=False))
    monkeypatch.setattr(fis, "_yfinance_total_debt_by_end", lambda ticker: _async_return({}))
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert recovered == {}
    assert notes[END]["reason"] == "declared_zero_contradicted_but_no_positive_total"
    assert "recovered_via" not in notes[END]


@pytest.mark.anyio
async def test_solo_se_recuperan_huecos_no_otros_motivos(monkeypatch):
    notes = {
        END: {
            "reason": "declared_zero_contradicted_alternative_xbrl_used",
            "dropped_zero_tags": ["DebtLongtermAndShorttermCombinedAmount"],
            "positive_debt_evidence": {"LongTermDebt": "700"},
        }
    }
    monkeypatch.setattr(
        fis, "FMPClient", lambda: _FakeFMP([{"date": END, "totalDebt": 100}])
    )
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert recovered == {}
    assert "recovered_via" not in notes[END]


@pytest.mark.anyio
async def test_yfinance_total_debt_por_cierre(monkeypatch):
    frame = pd.DataFrame(
        {"Total Debt": [12.5e9, None]},
        index=[pd.Timestamp("2024-12-31"), pd.Timestamp("2023-12-31")],
    ).T
    fake_module = types.SimpleNamespace(
        Ticker=lambda ticker: types.SimpleNamespace(balance_sheet=frame)
    )
    monkeypatch.setitem(sys.modules, "yfinance", fake_module)
    from app.services.financial_ingestion_service import _yfinance_total_debt_by_end

    debt = await _yfinance_total_debt_by_end("XYZ")
    assert debt == {"2024-12-31": 12_500_000_000}


@pytest.mark.anyio
async def test_yfinance_sin_fila_total_debt_devuelve_vacio(monkeypatch):
    frame = pd.DataFrame(
        {"Cash": [1.0]}, index=[pd.Timestamp("2024-12-31")]
    ).T
    fake_module = types.SimpleNamespace(
        Ticker=lambda ticker: types.SimpleNamespace(balance_sheet=frame)
    )
    monkeypatch.setitem(sys.modules, "yfinance", fake_module)
    from app.services.financial_ingestion_service import _yfinance_total_debt_by_end

    assert await _yfinance_total_debt_by_end("XYZ") == {}


# --- Mutante M3: quitar el filtro value <= 0 de la rama FMP SOBREVIVIA. ---
# FMP alimentado con 0 o negativo NUNCA recupera: la cadena sigue a las
# siguientes fuentes o el hueco se queda con su motivo.


@pytest.mark.anyio
async def test_fmp_total_debt_cero_no_recupera_y_cae_a_yfinance(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(
        fis, "FMPClient", lambda: _FakeFMP([{"date": END, "totalDebt": 0}])
    )
    monkeypatch.setattr(
        fis, "_yfinance_total_debt_by_end",
        lambda ticker: _async_return({END: 777}),
    )
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert recovered[END]["_recovered_from"]["source"] == "yfinance_balance_sheet"
    assert recovered[END]["val"] == 777


@pytest.mark.anyio
async def test_fmp_total_debt_negativo_no_recupera(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(
        fis, "FMPClient", lambda: _FakeFMP([{"date": END, "totalDebt": -250}])
    )
    monkeypatch.setattr(fis, "_yfinance_total_debt_by_end", lambda ticker: _async_return({}))
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert recovered == {}
    assert "recovered_via" not in notes[END]


@pytest.mark.anyio
async def test_fmp_fila_de_otro_cierre_no_recupera_este(monkeypatch):
    notes = _gap_notes(END)
    monkeypatch.setattr(
        fis, "FMPClient",
        lambda: _FakeFMP([{"date": "2023-12-31", "totalDebt": 5_000}]),
    )
    monkeypatch.setattr(fis, "_yfinance_total_debt_by_end", lambda ticker: _async_return({}))
    recovered = await _recover_total_debt_gaps(
        _FakeSEC({}), "0000000000", "XYZ", notes, xbrl_unit_key="USD"
    )
    assert recovered == {}
    assert "recovered_via" not in notes[END]
