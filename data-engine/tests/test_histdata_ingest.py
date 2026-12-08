"""Ingesta HistData M1: zona horaria, huecos, errores y reemplazo idempotente."""
from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.market_bar import MarketBar, MarketGap
from app.services import histdata_ingest as hd

CSV = (
    "20250102 180000;5898.4;5898.4;5892.6;5894.6;0\n"
    "20250102 180100;5894.7;5895.8;5893.2;5895.8;0\n"
    "20250102 190000;5896.0;5898.1;5895.8;5898.1;0\n"  # hueco de 3540 s
    "20250102 190100;5898.1;5899.0;5897.0;5898.5;0\n"
)


def _zip(pair: str, year: int, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"DAT_ASCII_{pair}_M1_{year}.csv", text)
    return buf.getvalue()


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[MarketBar.__table__, MarketGap.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_parse_converts_est_to_utc_without_dst():
    bars = hd.parse_m1_csv(CSV + "20250715 120000;1;2;0.5;1.5;0\n")
    assert bars[0].ts_utc == datetime(2025, 1, 2, 23, 0, tzinfo=UTC)
    # En julio sigue siendo +5 h: HistData no aplica horario de verano.
    assert bars[-1].ts_utc == datetime(2025, 7, 15, 17, 0, tzinfo=UTC)
    assert str(bars[0].close) == "5894.6"


def test_parse_rejects_a_bad_row_instead_of_skipping_it():
    with pytest.raises(hd.HistDataError, match="fila 2"):
        hd.parse_m1_csv("20250102 180000;1;2;0.5;1.5;0\nbasura;x\n")


def test_find_gaps_reports_only_intervals_over_five_minutes():
    gaps = hd.find_gaps(hd.parse_m1_csv(CSV))
    assert [g.seconds for g in gaps] == [3540]
    assert gaps[0].start_utc == datetime(2025, 1, 2, 23, 1, tzinfo=UTC)


def test_empty_response_is_no_data_not_an_empty_series():
    with pytest.raises(hd.HistDataError, match="respuesta vacia"):
        hd.extract_csv(b"", "WTIUSD", 2025)
    with pytest.raises(hd.HistDataError, match="no es un zip"):
        hd.extract_csv(b"<html>", "SPXUSD", 2025)


def test_unsupported_pair_is_rejected_before_any_download(db):
    called = []
    with pytest.raises(hd.HistDataError, match="no soportado"):
        hd.ingest_histdata_year(db, 1, "WTIUSD", 2025, fetch=lambda p, y: called.append(p) or b"")
    assert called == []


def test_ingest_writes_series_with_provenance_and_is_idempotent(db):
    fetch = lambda pair, year: _zip(pair, year, CSV)  # noqa: E731
    first = hd.ingest_histdata_year(db, 7, "SPXUSD", 2025, fetch=fetch)
    again = hd.ingest_histdata_year(db, 7, "SPXUSD", 2025, fetch=fetch)
    assert first == again
    assert first["bars"] == 4 and first["gaps"] == 1
    assert db.scalar(select(func.count()).select_from(MarketBar)) == 4
    assert db.scalar(select(func.count()).select_from(MarketGap)) == 1
    row = db.scalars(select(MarketBar).order_by(MarketBar.ts_utc)).first()
    assert (row.tenant_id, row.symbol, row.source, row.interval) == (7, "SPXUSD", "histdata", "1m")


def test_ingest_replaces_the_range_and_keeps_other_tenants(db):
    hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, CSV))
    hd.ingest_histdata_year(db, 2, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, CSV))
    corrected = CSV.replace("5894.6", "5894.7")
    hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, corrected))
    closes = {
        t: str(db.scalars(select(MarketBar.close).where(MarketBar.tenant_id == t).order_by(MarketBar.ts_utc)).first())
        for t in (1, 2)
    }
    assert closes == {1: "5894.700000", 2: "5894.600000"}
    assert db.scalar(select(func.count()).select_from(MarketBar)) == 8
