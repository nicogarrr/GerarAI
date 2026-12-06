"""Marcador ``_fallback`` de submissions: se interpreta por veracidad en las 3 rutas de materiales."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from app.services import earnings_materials_service as svc

TSLA = {
    "filings": {
        "recent": {
            "form": ["8-K", "8-K"],
            "items": ["2.02,9.01", "2.02,9.01"],
            "filingDate": ["2026-10-02", "2026-07-22"],
            "accessionNumber": ["0001628280-26-064366", "0001628280-26-049213"],
        }
    }
}
TRUTHY = [True, "efts", "0", 1, ["x"]]  # "0" es texto: verdadero en Python
FALSY = [False, None, 0, "", []]
EVENT_DAY = date(2026, 10, 21)  # sin filing que case: una lectura completa da ausencia, no fallo


class Sec:
    def __init__(self, submissions):
        self._subs = submissions

    @staticmethod
    def filing_index_url(cik, accession):
        return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"

    async def cik_for_ticker(self, ticker, entity_name=None, exchange=None):
        return "0001318605"

    async def submissions(self, cik):
        return self._subs

    async def filing_document(self, url):
        raise RuntimeError("sin red")

    async def filing_document_head(self, url, max_bytes=32768):
        raise RuntimeError("sin red")


@pytest.fixture(autouse=True)
def _clear():
    svc.reset_cache()
    yield
    svc.reset_cache()


def _resolve(marker):
    sec = Sec({**TSLA, "_fallback": marker})
    return asyncio.run(svc.resolve_materials(sec=sec, ticker="TSLA", event_date=EVENT_DAY, fiscal_label=None, confirmed=True))


def _for_events(marker):
    sec = Sec({**TSLA, "_fallback": marker})
    ev = [{"ticker": "TSLA", "date": EVENT_DAY.isoformat(), "confirmed": True}]
    return asyncio.run(svc.materials_for_events(ev, date(2026, 10, 25), sec=sec))[f"TSLA|{EVENT_DAY.isoformat()}"]


def _history(marker):
    sec = Sec({**TSLA, "_fallback": marker})
    return asyncio.run(svc.history_materials(sec=sec, ticker="TSLA", today=date(2026, 10, 25), limit=1))


def test_baseline_without_marker_is_real_absence():
    assert _resolve(None)["status"] == "sin_filing"


@pytest.mark.parametrize("marker", TRUTHY)
def test_truthy_marker_is_unavailable_never_absence(marker):
    assert _resolve(marker)["status"] == "no_disponible"
    assert _for_events(marker)["status"] == "no_disponible"
    assert _history(marker) == {"status": "no_disponible", "items": []}


@pytest.mark.parametrize("marker", FALSY)
def test_falsy_marker_is_a_complete_read(marker):
    assert _resolve(marker)["status"] == "sin_filing"
    assert _for_events(marker)["status"] == "sin_filing"
    assert _history(marker)["status"] == "ok"
