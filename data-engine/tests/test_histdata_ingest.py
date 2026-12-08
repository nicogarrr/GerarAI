"""Ingesta HistData M1: zona horaria, huecos, errores y reemplazo idempotente."""
from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta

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
    gaps = hd.find_gaps([b.ts_utc for b in hd.parse_m1_csv(CSV)])
    assert [g.seconds for g in gaps] == [3540]
    assert gaps[0].start_utc == datetime(2025, 1, 2, 23, 1, tzinfo=UTC)


def test_gap_threshold_boundary_300_is_not_a_gap_301_is():
    t0 = datetime(2025, 1, 2, 23, 0, tzinfo=UTC)
    assert hd.find_gaps([t0, t0 + timedelta(seconds=300)]) == []
    gaps = hd.find_gaps([t0, t0 + timedelta(seconds=301)])
    assert [g.seconds for g in gaps] == [301]


def test_empty_csv_inside_a_valid_zip_is_an_error(db):
    with pytest.raises(hd.HistDataError, match="sin filas"):
        hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, ""))
    assert db.scalar(select(func.count()).select_from(MarketBar)) == 0


@pytest.mark.parametrize(
    "extra",
    [
        "20250102 190100;1;2;0.5;1.5;0\n",  # repetida
        "20250102 185900;1;2;0.5;1.5;0\n",  # hacia atras
    ],
)
def test_non_increasing_timestamps_are_rejected_before_touching_the_db(db, extra):
    ok = lambda p, y: _zip(p, y, CSV)  # noqa: E731
    hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=ok)
    with pytest.raises(hd.HistDataError, match="no estrictamente crecientes"):
        hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, CSV + extra))
    assert db.scalar(select(func.count()).select_from(MarketBar)) == 4
    assert db.scalar(select(func.count()).select_from(MarketGap)) == 1


def test_failure_while_writing_rolls_back_and_keeps_the_previous_data(db, monkeypatch):
    ok = lambda p, y: _zip(p, y, CSV)  # noqa: E731
    hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=ok)
    real = db.bulk_insert_mappings

    def boom(mapper, rows):
        if mapper is MarketGap.__mapper__:
            raise RuntimeError("fallo simulado")
        return real(mapper, rows)

    monkeypatch.setattr(db, "bulk_insert_mappings", boom)
    corrected = CSV.replace("5894.6", "5894.7")
    with pytest.raises(RuntimeError, match="fallo simulado"):
        hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, corrected))
    monkeypatch.undo()
    assert db.scalar(select(func.count()).select_from(MarketBar)) == 4
    assert db.scalar(select(func.count()).select_from(MarketGap)) == 1
    first = db.scalars(select(MarketBar.close).order_by(MarketBar.ts_utc)).first()
    assert str(first) == "5894.600000"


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


def _counts(db, **where):
    bars = select(func.count()).select_from(MarketBar)
    gaps = select(func.count()).select_from(MarketGap)
    for col, val in where.items():
        bars = bars.where(getattr(MarketBar, col) == val)
        gaps = gaps.where(getattr(MarketGap, col) == val)
    return db.scalar(bars), db.scalar(gaps)


def _seed_other_source(db):
    """Misma serie (tenant 1, SPXUSD, 1m) pero fuente distinta, con barra y hueco dentro del rango."""
    ts = datetime(2025, 1, 2, 23, 0, tzinfo=UTC)
    common = {"tenant_id": 1, "symbol": "SPXUSD", "source": "otra", "interval": "1m"}
    db.add(MarketBar(**common, ts_utc=ts, open=1, high=1, low=1, close=1))
    db.add(
        MarketGap(**common, gap_start_utc=ts, gap_end_utc=ts + timedelta(hours=1), seconds=3600)
    )
    db.commit()


def test_reingest_only_replaces_its_own_series_bars_and_gaps(db):
    """Dos tenants, dos simbolos y dos fuentes con el mismo rango: la reingesta toca solo la suya."""
    fetch = lambda p, y: _zip(p, y, CSV)  # noqa: E731
    for tenant, pair in ((1, "SPXUSD"), (2, "SPXUSD"), (1, "NSXUSD")):
        hd.ingest_histdata_year(db, tenant, pair, 2025, fetch=fetch)
    _seed_other_source(db)
    before = {
        "t2": _counts(db, tenant_id=2),
        "nsx": _counts(db, symbol="NSXUSD"),
        "otra": _counts(db, source="otra"),
    }
    assert before == {"t2": (4, 1), "nsx": (4, 1), "otra": (1, 1)}

    corrected = CSV.replace("5894.6", "5894.7")
    hd.ingest_histdata_year(db, 1, "SPXUSD", 2025, fetch=lambda p, y: _zip(p, y, corrected))

    assert _counts(db, tenant_id=2) == (4, 1)
    assert _counts(db, symbol="NSXUSD") == (4, 1)
    assert _counts(db, source="otra") == (1, 1)
    assert _counts(db, tenant_id=1, symbol="SPXUSD", source="histdata") == (4, 1)
    closes = db.scalars(
        select(MarketBar.close)
        .where(MarketBar.tenant_id == 1, MarketBar.symbol == "SPXUSD", MarketBar.source == "histdata")
        .order_by(MarketBar.ts_utc)
    ).all()
    assert str(closes[0]) == "5894.700000"
    assert str(db.scalars(select(MarketBar.close).where(MarketBar.tenant_id == 2).order_by(MarketBar.ts_utc)).first()) == "5894.600000"


YEAR_2024 = "20241231 165800;1;2;0.5;1.5;0\n20241231 165900;1;2;0.5;1.5;0\n"  # 21:58, 21:59 UTC
YEAR_2025 = "20250102 180000;1;2;0.5;1.5;0\n20250102 180100;1;2;0.5;1.5;0\n"  # 23:00, 23:01 UTC


def _year_gaps(db):
    return [
        (g.gap_start_utc.replace(tzinfo=UTC), g.seconds)
        for g in db.scalars(select(MarketGap).order_by(MarketGap.gap_start_utc))
    ]


@pytest.mark.parametrize("order", [(2024, 2025), (2025, 2024)])
def test_gap_between_years_exists_in_either_ingestion_order_and_is_not_duplicated(db, order):
    texts = {2024: YEAR_2024, 2025: YEAR_2025}
    for year in order:
        hd.ingest_histdata_year(db, 1, "SPXUSD", year, fetch=lambda p, y, t=texts: _zip(p, y, t[y]))
    gaps = _year_gaps(db)
    assert len(gaps) == 1
    start, seconds = gaps[0]
    assert start == datetime(2024, 12, 31, 21, 59, tzinfo=UTC)
    assert seconds == int((datetime(2025, 1, 2, 23, 0, tzinfo=UTC) - start).total_seconds())
    # reingestar cualquiera de los dos anos no duplica ni pierde el hueco de frontera
    for year in order:
        hd.ingest_histdata_year(db, 1, "SPXUSD", year, fetch=lambda p, y, t=texts: _zip(p, y, t[y]))
    assert _year_gaps(db) == gaps


_FOREIGN = {
    "otro_tenant": {"tenant_id": 2},
    "otro_simbolo": {"symbol": "NSXUSD"},
    "otra_fuente": {"source": "otra"},
    "otro_intervalo": {"interval": "5m"},
}


def _seed_foreign_bar(db, kind: str, ts: datetime) -> None:
    common = {"tenant_id": 1, "symbol": "SPXUSD", "source": "histdata", "interval": "1m", **_FOREIGN[kind]}
    db.add(MarketBar(**common, ts_utc=ts, open=1, high=1, low=1, close=1))
    db.commit()


def _ingest(db, year: int):
    texts = {2024: YEAR_2024, 2025: YEAR_2025}
    hd.ingest_histdata_year(db, 1, "SPXUSD", year, fetch=lambda p, y: _zip(p, y, texts[y]))


@pytest.mark.parametrize("kind", list(_FOREIGN))
def test_prev_neighbor_ignores_bars_of_other_tenant_symbol_source_or_interval(db, kind):
    """Ano contiguo anterior: una barra ajena justo antes de ``lo`` no puede cerrar el hueco de frontera."""
    _ingest(db, 2024)
    _seed_foreign_bar(db, kind, datetime(2025, 1, 2, 22, 59, tzinfo=UTC))  # 1 min antes de 2025
    _ingest(db, 2025)
    own = [
        g
        for g in db.scalars(select(MarketGap).where(MarketGap.tenant_id == 1, MarketGap.symbol == "SPXUSD", MarketGap.source == "histdata", MarketGap.interval == "1m"))
    ]
    assert [(g.gap_start_utc.replace(tzinfo=UTC), g.seconds) for g in own] == [
        (datetime(2024, 12, 31, 21, 59, tzinfo=UTC), 176460)
    ]


@pytest.mark.parametrize("kind", list(_FOREIGN))
def test_next_neighbor_ignores_bars_of_other_tenant_symbol_source_or_interval(db, kind):
    """Ano contiguo posterior: una barra ajena justo despues de ``hi`` no puede partir el hueco de frontera."""
    _ingest(db, 2025)
    _seed_foreign_bar(db, kind, datetime(2024, 12, 31, 22, 0, tzinfo=UTC))  # 1 min despues de 2024
    _ingest(db, 2024)
    own = db.scalars(
        select(MarketGap).where(MarketGap.tenant_id == 1, MarketGap.symbol == "SPXUSD", MarketGap.source == "histdata", MarketGap.interval == "1m")
    ).all()
    assert [(g.gap_start_utc.replace(tzinfo=UTC), g.seconds) for g in own] == [
        (datetime(2024, 12, 31, 21, 59, tzinfo=UTC), 176460)
    ]
