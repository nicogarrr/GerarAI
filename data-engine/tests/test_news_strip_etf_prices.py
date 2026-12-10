"""Cierres diarios de los ETFs de la tira de noticias (UFO, NASA, JEDI).

Veracidad: cierres datados de Yahoo en benchmark_prices, nunca un dia futuro
ni un valor no positivo; si la fuente falla se conserva lo anterior; la
variacion solo entre las dos ultimas sesiones distintas, con ajustados cuando
ambos existen.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.benchmark_price import BenchmarkPrice
from app.models.entities import Base, EtfHolding
from app.services import etf_holdings as eh
from app.services import news_strip_etf_prices as nsp
from app.services.propicks_price_service import PriceBar

TODAY = date(2026, 12, 9)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _bar(day: date, close: str, adj: str | None = None) -> PriceBar:
    return PriceBar(day=day, close=Decimal(close), adj_close=Decimal(adj or close), volume=100)


def _fetcher(history: dict[str, list[PriceBar]]):
    return lambda symbols, *, period="1y": history


ALL_YAHOO = {src.yahoo_symbol for src in eh.SOURCES.values()}


def test_ingest_writes_dated_closes_for_every_strip_etf(db):
    history = {
        yahoo: [_bar(TODAY - timedelta(days=1), "10.5"), _bar(TODAY, "11.0")]
        for yahoo in ALL_YAHOO
    }
    out = nsp.ingest_strip_etf_prices(db, fetcher=_fetcher(history), today=TODAY)
    assert set(out) == set(eh.SOURCES)
    assert all(status.startswith("ok 2 barras") for status in out.values())
    rows = db.scalars(select(BenchmarkPrice).where(BenchmarkPrice.symbol.in_(eh.SOURCES))).all()
    assert len(rows) == 2 * len(eh.SOURCES)
    assert all(row.source == "yfinance" for row in rows)


def test_ingest_drops_future_and_nonpositive_and_keeps_previous(db):
    db.add(BenchmarkPrice(symbol="UFO", date=TODAY - timedelta(days=1), close=Decimal("9"), adj_close=Decimal("9"), source="yfinance"))
    db.commit()
    history = {
        "UFO": [
            _bar(TODAY - timedelta(days=1), "9"),  # mismo valor: no se reescribe
            _bar(TODAY + timedelta(days=1), "99"),  # futuro: se descarta
            _bar(TODAY, "0"),  # no positivo: se descarta
        ],
        "NASA": [],  # sin barras: conserva lo anterior
        # JEDI ausente del dict: conserva lo anterior
    }
    out = nsp.ingest_strip_etf_prices(db, fetcher=_fetcher(history), today=TODAY)
    assert out["UFO"] == f"ok 1 barras hasta {(TODAY - timedelta(days=1)).isoformat()}"
    assert out["NASA"].startswith("sin barras validas")
    assert out["JEDI"].startswith("sin barras validas")
    rows = db.scalars(select(BenchmarkPrice).where(BenchmarkPrice.symbol == "UFO")).all()
    assert [(r.date, r.close) for r in rows] == [(TODAY - timedelta(days=1), Decimal("9"))]


def test_ingest_updates_changed_close(db):
    db.add(BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("9"), adj_close=Decimal("9"), source="yfinance"))
    db.commit()
    nsp.ingest_strip_etf_prices(db, fetcher=_fetcher({"UFO": [_bar(TODAY, "9.5")]}), today=TODAY)
    row = db.scalar(select(BenchmarkPrice).where(BenchmarkPrice.symbol == "UFO"))
    assert row.close == Decimal("9.5")


def test_quotes_change_uses_adj_close_between_distinct_sessions(db):
    # Split 2:1 entre sesiones: el cierre sin ajustar baja a la mitad, el
    # ajustado no; la variacion publicada usa el ajustado (+2 %), no -50 %.
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=TODAY - timedelta(days=1), close=Decimal("20"), adj_close=Decimal("10"), source="yfinance"),
        BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("10.2"), adj_close=Decimal("10.2"), source="yfinance"),
    ])
    db.commit()
    quotes = nsp.strip_etf_quotes(db, today=TODAY)
    assert quotes["UFO"]["price"] == 10.2
    assert quotes["UFO"]["date"] == TODAY.isoformat()
    assert quotes["UFO"]["change_pct"] == 2.0
    assert quotes["UFO"]["currency"] == "USD"
    # JEDI cotiza en Xetra: su divisa es EUR.
    assert quotes.get("JEDI", {}).get("currency") in (None, "EUR")


def test_quotes_single_session_has_no_change_and_ignores_future(db):
    db.add_all([
        BenchmarkPrice(symbol="NASA", date=TODAY, close=Decimal("30"), adj_close=Decimal("30"), source="yfinance"),
        BenchmarkPrice(symbol="NASA", date=TODAY + timedelta(days=3), close=Decimal("99"), adj_close=Decimal("99"), source="yfinance"),
    ])
    db.commit()
    quotes = nsp.strip_etf_quotes(db, today=TODAY)
    assert quotes["NASA"]["price"] == 30.0
    assert quotes["NASA"]["change_pct"] is None
    assert set(quotes) == {"NASA"}


def test_quotes_empty_table_returns_empty(db):
    assert nsp.strip_etf_quotes(db, today=TODAY) == {}


def test_etfs_for_tickers_attaches_dated_close(db):
    db.add(EtfHolding(etf="UFO", ticker="ASTS", weight_pct=Decimal("3.5"), as_of=TODAY - timedelta(days=10), source_url="https://procureetfs.com/x.csv"))
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=TODAY - timedelta(days=1), close=Decimal("10"), adj_close=Decimal("10"), source="yfinance"),
        BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("11"), adj_close=Decimal("11"), source="yfinance"),
    ])
    db.commit()
    chips = eh.etfs_for_tickers(db, {"ASTS"}, today=TODAY)["ASTS"]
    assert len(chips) == 1
    chip = chips[0]
    assert chip["kind"] == "etf" and chip["weight_pct"] == 3.5
    assert chip["price"] == 11.0 and chip["date"] == TODAY.isoformat()
    assert chip["change_pct"] == 10.0
    assert chip["currency"] == "USD"
    assert chip["holdings_page"] == "https://procureetfs.com/ufo/"


def test_etfs_for_tickers_without_quotes_still_shows_weight(db):
    db.add(EtfHolding(etf="UFO", ticker="ASTS", weight_pct=Decimal("3.5"), as_of=TODAY - timedelta(days=10), source_url="https://procureetfs.com/x.csv"))
    db.commit()
    chip = eh.etfs_for_tickers(db, {"ASTS"}, today=TODAY)["ASTS"][0]
    assert chip["weight_pct"] == 3.5
    assert chip["price"] is None and chip["change_pct"] is None
    assert chip["currency"] == "USD"


def test_quotes_older_than_max_age_hide_price_but_keep_date(db):
    # Regla de veracidad: un cierre con mas de MAX_QUOTE_AGE_DAYS no se
    # muestra como precio; el chip sale solo con el peso (fecha conservada).
    old = TODAY - timedelta(days=nsp.MAX_QUOTE_AGE_DAYS + 1)
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=old - timedelta(days=1), close=Decimal("10"), adj_close=Decimal("10"), source="yfinance"),
        BenchmarkPrice(symbol="UFO", date=old, close=Decimal("11"), adj_close=Decimal("11"), source="yfinance"),
    ])
    db.commit()
    quote = nsp.strip_etf_quotes(db, today=TODAY)["UFO"]
    assert quote["price"] is None
    assert quote["change_pct"] is None
    assert quote["date"] == old.isoformat()


def test_quotes_at_max_age_boundary_still_show_price(db):
    edge = TODAY - timedelta(days=nsp.MAX_QUOTE_AGE_DAYS)
    db.add(BenchmarkPrice(symbol="UFO", date=edge, close=Decimal("11"), adj_close=Decimal("11"), source="yfinance"))
    db.commit()
    quote = nsp.strip_etf_quotes(db, today=TODAY)["UFO"]
    assert quote["price"] == 11.0
    assert quote["date"] == edge.isoformat()


def test_etfs_for_tickers_quotes_failure_logs_and_keeps_session(db, monkeypatch, caplog):
    # Reserva del auditor: nada de except Exception pelado. Un fallo de la
    # lectura de cotizaciones se registra y la sesion queda operativa.
    db.add(EtfHolding(etf="UFO", ticker="ASTS", weight_pct=Decimal("3.5"), as_of=TODAY, source_url="https://procureetfs.com/x.csv"))
    db.commit()

    def _boom(_db, *, today=None):
        raise RuntimeError("caida simulada")

    monkeypatch.setattr(nsp, "strip_etf_quotes", _boom)
    with caplog.at_level("ERROR", logger="app.services.etf_holdings"):
        chips = eh.etfs_for_tickers(db, {"ASTS"}, today=TODAY)["ASTS"]
    assert chips[0]["weight_pct"] == 3.5
    assert chips[0]["price"] is None and chips[0]["change_pct"] is None
    assert any("cotizaciones" in r.message for r in caplog.records)
    # La sesion sigue viva tras el rollback del manejador.
    assert db.scalar(select(EtfHolding).where(EtfHolding.ticker == "ASTS")) is not None

def test_ingest_fetcher_roto_no_tumba_el_job(db):
    class _Roto(dict):
        def get(self, key, default=None):
            raise RuntimeError("fetcher roto")

    out = nsp.ingest_strip_etf_prices(db, fetcher=lambda symbols, *, period="1y": _Roto(), today=TODAY)
    assert out["UFO"].startswith("sin barras validas")
    # Y el resto de ETFs del strip tambien salen con estado, sin excepcion.
    assert set(out) == set(nsp._strip_symbols())


def test_quotes_change_falls_back_to_unadjusted_close(db):
    # Sin cierres ajustados en alguna fila, la variacion se calcula con los
    # cierres sin ajustar (mejor eso que N/D), 10 -> 11 = +10 %.
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=TODAY - timedelta(days=1), close=Decimal("10"), adj_close=None, source="yfinance"),
        BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("11"), adj_close=None, source="yfinance"),
    ])
    db.commit()
    quote = nsp.strip_etf_quotes(db, today=TODAY)["UFO"]
    assert quote["price"] == 11.0
    assert quote["change_pct"] == 10.0


def test_quotes_one_row_adjusted_other_not_never_mixes_bases(db):
    # Auditor: mezclar ajustado de una fila con close sin ajustar de la otra
    # inventaria una variacion (+2 %). Ambas filas usan close sin ajustar.
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=TODAY - timedelta(days=1), close=Decimal("20"), adj_close=Decimal("10"), source="yfinance"),
        BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("10.2"), adj_close=None, source="yfinance"),
    ])
    db.commit()
    quote = nsp.strip_etf_quotes(db, today=TODAY)["UFO"]
    assert quote["change_pct"] == -49.0
    assert quote["change_pct"] != 2.0


def test_quotes_non_positive_close_means_no_price_and_no_change(db):
    # Auditor: dato ausente/malo = None, nunca 0 ni 1 por defecto.
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=TODAY - timedelta(days=1), close=Decimal("10"), adj_close=Decimal("10"), source="yfinance"),
        BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("0"), adj_close=Decimal("0"), source="yfinance"),
    ])
    db.commit()
    quote = nsp.strip_etf_quotes(db, today=TODAY)["UFO"]
    assert quote["price"] is None
    assert quote["change_pct"] is None


def test_quotes_etfs_param_only_reads_requested(db):
    db.add_all([
        BenchmarkPrice(symbol="UFO", date=TODAY, close=Decimal("11"), adj_close=Decimal("11"), source="yfinance"),
        BenchmarkPrice(symbol="NASA", date=TODAY, close=Decimal("30"), adj_close=Decimal("30"), source="yfinance"),
    ])
    db.commit()
    assert set(nsp.strip_etf_quotes(db, today=TODAY, etfs={"UFO"})) == {"UFO"}
    assert nsp.strip_etf_quotes(db, today=TODAY, etfs=set()) == {}
    assert set(nsp.strip_etf_quotes(db, today=TODAY)) == {"UFO", "NASA"}


def test_etfs_for_tickers_without_matches_reads_no_quotes(db, monkeypatch):
    called = []
    monkeypatch.setattr(nsp, "strip_etf_quotes", lambda *a, **k: called.append(1) or {})
    assert eh.etfs_for_tickers(db, {"AAPL"}, today=TODAY) == {}
    assert called == []


def test_ingest_sin_fetcher_usa_yfinance_y_pide_los_simbolos_del_strip(db, monkeypatch):
    from app.services import propicks_price_service as pps

    calls = []

    def _fake(symbols, *, period="1y"):
        calls.append((sorted(symbols), period))
        return {}

    monkeypatch.setattr(pps, "fetch_history_yfinance", _fake)
    out = nsp.ingest_strip_etf_prices(db, today=TODAY)
    assert calls == [(sorted(nsp._strip_symbols().values()), "5d")]
    assert set(out) == set(nsp._strip_symbols())
