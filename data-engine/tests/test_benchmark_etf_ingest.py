"""ETFs Tiingo (BYOK) y DTB3 (FRED) en benchmark_prices: todo o nada, sin inventar."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.benchmark_price import BenchmarkPrice
from app.models.entities import Base
from app.services import benchmark_etf_ingest as svc
from app.services.benchmark_etf_ingest import BenchRow
from app.services.provider_catalog import DATA_PROVIDER_CATALOG

TODAY = date(2026, 12, 8)
D0 = date(2026, 12, 1)
KEY = "tiingo-key-secreta-0001"


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        yield session


def _row(symbol="EFA", day=D0, close="100", adj="90"):
    adj_v = None if adj is None else Decimal(adj)
    return BenchRow(symbol, day, Decimal(close), adj_v)


def _all(db):
    return {
        (r.symbol, r.date): (r.close, r.adj_close, r.source)
        for r in db.scalars(select(BenchmarkPrice))
    }


def test_catalogo_tiingo_declara_licencia_personal():
    spec = DATA_PROVIDER_CATALOG["tiingo"]
    assert spec.base_url == "https://api.tiingo.com"
    assert spec.license_note and "uso personal" in spec.license_note


def test_upsert_inserta_y_reingesta_no_reescribe(db):
    rows = [_row(day=D0), _row(day=D0 + timedelta(days=1), close="101", adj="91")]
    rep = svc.upsert_rows(db, rows, source=svc.SOURCE_TIINGO, today=TODAY)
    assert rep[0]["rows_written"] == 2
    assert rep[0]["license"] == svc.LICENSE[svc.SOURCE_TIINGO]
    assert _all(db)[("EFA", D0)] == (Decimal("100"), Decimal("90"), "tiingo_eod")
    again = svc.upsert_rows(db, rows, source=svc.SOURCE_TIINGO, today=TODAY)
    assert again[0]["rows_written"] == 0 and again[0]["rows_received"] == 2
    assert len(_all(db)) == 2


def test_upsert_actualiza_valor_y_fuente(db):
    svc.upsert_rows(db, [_row()], source=svc.SOURCE_TIINGO, today=TODAY)
    rep = svc.upsert_rows(db, [_row(close="105")], source=svc.SOURCE_TIINGO, today=TODAY)
    assert rep[0]["rows_written"] == 1
    assert _all(db)[("EFA", D0)][0] == Decimal("105")
    rep = svc.upsert_rows(db, [_row(close="105")], source=svc.SOURCE_TIINGO_CSV, today=TODAY)
    assert rep[0]["rows_written"] == 1
    assert _all(db)[("EFA", D0)][2] == "tiingo_eod_csv"
    rep = svc.upsert_rows(db, [_row(close="105", adj="91")], source=svc.SOURCE_TIINGO_CSV, today=TODAY)
    assert rep[0]["rows_written"] == 1


def test_series_no_se_mezclan_por_simbolo(db):
    svc.upsert_rows(db, [_row("EFA", close="100"), _row("EEM", close="50", adj="40")], source=svc.SOURCE_TIINGO, today=TODAY)
    svc.upsert_rows(db, [_row("EFA", close="111")], source=svc.SOURCE_TIINGO, today=TODAY)
    got = _all(db)
    assert got[("EEM", D0)][0] == Decimal("50")
    assert got[("EFA", D0)][0] == Decimal("111")


@pytest.mark.parametrize(
    "bad",
    [
        _row("SPY"),
        _row("XYZ"),
        _row(day=TODAY + timedelta(days=1)),
        _row(close="0"),
        _row(close="-1"),
        _row(adj=None),
        _row(adj="0"),
        _row("DTB3", close="4.2", adj="4.2"),
    ],
)
def test_validacion_rechaza_y_no_escribe_nada(db, bad):
    good = _row("EEM", close="50", adj="40")
    with pytest.raises(ValueError):
        svc.upsert_rows(db, [good, bad], source=svc.SOURCE_TIINGO, today=TODAY)
    assert _all(db) == {}


def test_fecha_hoy_es_valida_y_duplicado_se_rechaza(db):
    svc.upsert_rows(db, [_row(day=TODAY)], source=svc.SOURCE_TIINGO, today=TODAY)
    with pytest.raises(ValueError, match="duplicada"):
        svc.upsert_rows(db, [_row(day=D0), _row(day=D0)], source=svc.SOURCE_TIINGO, today=TODAY)
    assert len(_all(db)) == 1


def test_fuente_desconocida(db):
    # «yfinance» dejo de ser desconocida en #10862 (respaldo Yahoo sin
    # clave, con licencia declarada); la desconocida tiene que ser otra.
    with pytest.raises(ValueError, match="fuente"):
        svc.upsert_rows(db, [_row()], source="fuente_inventada", today=TODAY)


def test_error_en_base_hace_rollback(db, monkeypatch):
    svc.upsert_rows(db, [_row(day=D0)], source=svc.SOURCE_TIINGO, today=TODAY)
    real_commit = db.commit

    def boom():
        raise RuntimeError("fallo de commit")

    monkeypatch.setattr(db, "commit", boom)
    with pytest.raises(RuntimeError):
        svc.upsert_rows(db, [_row(day=D0 + timedelta(days=1))], source=svc.SOURCE_TIINGO, today=TODAY)
    monkeypatch.setattr(db, "commit", real_commit)
    assert list(_all(db)) == [("EFA", D0)]


def test_dtb3_acepta_cero_negativo_y_sin_adj(db):
    rows = [_row("DTB3", close="0", adj=None), _row("DTB3", day=D0 + timedelta(days=1), close="-0.1", adj=None)]
    svc.upsert_rows(db, rows, source=svc.SOURCE_FRED, today=TODAY)
    assert _all(db)[("DTB3", D0)] == (Decimal("0"), None, "fred_dtb3_pct_annual")


def test_huecos_frontera_6_y_7_dias(db):
    six = svc.upsert_rows(db, [_row(day=D0), _row(day=D0 + timedelta(days=6))], source=svc.SOURCE_TIINGO, today=TODAY)
    assert six[0]["gaps_over_6_days"] == 0
    seven = svc.upsert_rows(db, [_row("EEM", day=D0, adj="1"), _row("EEM", day=D0 + timedelta(days=7), adj="1")], source=svc.SOURCE_TIINGO, today=TODAY)
    assert seven[0]["gaps_over_6_days"] == 1
    assert seven[0]["gap_ranges"] == [("2026-12-01", "2026-12-08")]
    assert seven[0]["first_date"] == "2026-12-01" and seven[0]["last_date"] == "2026-12-08"


def test_parse_csv_ok_y_errores():
    text = "symbol,date,close,adj_close\nefa,2026-12-01,100,90\nDTB3,2026-12-01,4.2,\n"
    rows = svc.parse_csv(text)
    assert rows[0] == _row("EFA") and rows[1].adj_close is None and rows[1].symbol == "DTB3"
    for bad in (
        "symbol,date,close\nEFA,2026-12-01,1\n",
        "symbol,date,close,adj_close\n",
        "symbol,date,close,adj_close\nEFA,2026-13-01,1,1\n",
        "symbol,date,close,adj_close\nEFA,2026-12-01,abc,1\n",
        "symbol,date,close,adj_close\nEFA,2026-12-01,nan,1\n",
    ):
        with pytest.raises(ValueError):
            svc.parse_csv(bad)


def test_load_csv_vacio_con_cabecera_no_escribe(db):
    with pytest.raises(ValueError, match="sin filas"):
        svc.load_csv(db, "symbol,date,close,adj_close\n", today=TODAY)
    rep = svc.load_csv(db, "symbol,date,close,adj_close\nGLD,2026-12-01,300,300\n", today=TODAY)
    assert rep[0]["source"] == "tiingo_eod_csv"


@pytest.mark.parametrize("head", ["observation_date,DTB3", "DATE,DTB3"])
def test_parse_fred_descarta_puntos_y_los_cuenta(head):
    rows, missing = svc.parse_fred_csv(f"{head}\n2026-12-01,4.2\n2026-12-02,.\n2026-12-03,4.25\n")
    assert [r.day.day for r in rows] == [1, 3] and missing == 1
    assert rows[0].close == Decimal("4.2") and rows[0].adj_close is None


class _Resp:
    def __init__(self, status, payload=None, text=""):
        self.status_code, self._p, self.text = status, payload, text

    def json(self):
        return self._p


def test_fetch_tiingo_parsea_y_no_filtra_la_clave(monkeypatch):
    seen = {}

    def fake_get(url, params=None, timeout=None, **kw):
        seen.update(url=url, params=params)
        return _Resp(200, [{"date": "2026-12-01T00:00:00.000Z", "close": 100.5, "adjClose": 90.25}])

    monkeypatch.setattr(httpx, "get", fake_get)
    rows = svc.fetch_tiingo("EFA", KEY, D0)
    assert rows == [BenchRow("EFA", D0, Decimal("100.5"), Decimal("90.25"))]
    assert seen["url"] == "https://api.tiingo.com/tiingo/daily/EFA/prices"
    assert seen["params"]["token"] == KEY and seen["params"]["startDate"] == "2026-12-01"

    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(429, text=KEY))
    with pytest.raises(RuntimeError) as exc:
        svc.fetch_tiingo("EFA", KEY, D0)
    assert KEY not in str(exc.value) and "429" in str(exc.value)


def test_fetch_fred_usa_cosd_y_sigue_redirect(monkeypatch):
    seen = {}

    def fake_get(url, params=None, timeout=None, follow_redirects=None):
        seen.update(params=params, fr=follow_redirects)
        return _Resp(200, text="observation_date,DTB3\n2026-12-01,4.2\n")

    monkeypatch.setattr(httpx, "get", fake_get)
    rows, missing = svc.fetch_fred_dtb3(D0)
    assert len(rows) == 1 and missing == 0
    assert seen["params"] == {"id": "DTB3", "cosd": "2026-12-01"} and seen["fr"] is True
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(503))
    with pytest.raises(RuntimeError, match="503"):
        svc.fetch_fred_dtb3(D0)


def _fred_ok(start):
    return [BenchRow("DTB3", D0, Decimal("4.2"), None)], 2


def test_ingest_sin_clave_no_llama_a_tiingo_y_cae_a_yahoo(db, monkeypatch):
    # Sin clave BYOK los 7 ETF entraban bloqueados (panel a 13 dias);
    # Yahoo sin clave, misma fuente que SPY, los mantiene al dia.
    from types import SimpleNamespace

    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (None, "platform"))

    def nunca(*a):
        raise AssertionError("no debe llamar a Tiingo sin clave del tenant")

    def yahoo(symbols, *, period):
        assert list(symbols) == list(svc.ETF_SYMBOLS)
        return {s: [SimpleNamespace(day=D0, close=Decimal("10"), adj_close=Decimal("9"))]
                for s in symbols}

    out = svc.ingest_benchmark_series(db, 7, tiingo_fetcher=nunca, fred_fetcher=_fred_ok,
                                      yahoo_fetcher=yahoo, today=TODAY)
    assert out["status"] == "ok" and out["errors"] == []
    assert {s["symbol"] for s in out["series"]} == set(svc.ETF_SYMBOLS) | {"DTB3"}
    assert all(v[2] == "yfinance" for k, v in _all(db).items() if k[0] != "DTB3")


def test_ingest_con_clave_pide_cada_etf_con_su_clave_y_aisla_fallos(db, monkeypatch):
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (KEY, "t7:kabc"))
    calls = []

    def tiingo(symbol, token, start):
        calls.append((symbol, token, start))
        if symbol == "TLT":
            raise RuntimeError(f"tiingo TLT: HTTP 500 {token}")
        return [_row(symbol, close="10", adj="9")]

    out = svc.ingest_benchmark_series(db, 7, tiingo_fetcher=tiingo, fred_fetcher=_fred_ok, today=TODAY)
    assert [c[0] for c in calls] == list(svc.ETF_SYMBOLS)
    assert all(c[1] == KEY and c[2] == svc.DEFAULT_START for c in calls)
    assert out["status"] == "partial"
    assert out["errors"] == [{"symbol": "TLT", "error": "RuntimeError"}]
    assert KEY not in repr(out)
    assert {s["symbol"] for s in out["series"]} == (set(svc.ETF_SYMBOLS) - {"TLT"}) | {"DTB3"}
    assert all(s["license"] for s in out["series"])


def test_ingest_ok_y_arranque_incremental_con_solape(db, monkeypatch):
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (KEY, "x"))
    svc.upsert_rows(db, [_row("EFA", day=date(2026, 12, 4))], source=svc.SOURCE_TIINGO, today=TODAY)
    svc.upsert_rows(db, [_row("DTB3", day=date(2026, 12, 4), close="4", adj=None)], source=svc.SOURCE_FRED, today=TODAY)
    starts, fred_starts = {}, []

    def tiingo(symbol, token, start):
        starts[symbol] = start
        return [_row(symbol, day=D0, close="10", adj="9")]

    def fred(start):
        fred_starts.append(start)
        return _fred_ok(start)

    out = svc.ingest_benchmark_series(db, 7, tiingo_fetcher=tiingo, fred_fetcher=fred, today=TODAY)
    assert out["status"] == "ok" and out["errors"] == []
    assert starts["EFA"] == date(2026, 11, 27) and starts["EEM"] == svc.DEFAULT_START
    assert fred_starts == [date(2026, 11, 27)]


def test_ingest_no_toca_spy(db, monkeypatch):
    db.add(BenchmarkPrice(symbol="SPY", date=D0, close=Decimal("500"), adj_close=Decimal("500"), source="yfinance"))
    db.commit()
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (KEY, "x"))
    svc.ingest_benchmark_series(
        db, 7, tiingo_fetcher=lambda s, t, st: [_row(s, close="10", adj="9")], fred_fetcher=_fred_ok, today=TODAY
    )
    assert _all(db)[("SPY", D0)] == (Decimal("500"), Decimal("500"), "yfinance")


def test_ingest_falla_total_si_todo_falla(db, monkeypatch):
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (None, "platform"))

    def fred_roto(start):
        raise RuntimeError("503")

    out = svc.ingest_benchmark_series(db, 7, fred_fetcher=fred_roto,
                                      yahoo_fetcher=lambda symbols, *, period: {}, today=TODAY)
    assert out["status"] == "failed" and out["series"] == []


def test_serie_vacia_de_tiingo_es_error_por_simbolo_y_status_no_ok(db, monkeypatch):
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (KEY, "x"))

    def tiingo(symbol, token, start):
        return [] if symbol == "GLD" else [_row(symbol, close="10", adj="9")]

    out = svc.ingest_benchmark_series(db, 7, tiingo_fetcher=tiingo, fred_fetcher=_fred_ok, today=TODAY)
    assert out["status"] == "partial"
    assert out["errors"] == [{"symbol": "GLD", "error": "EmptySeriesError"}]
    assert "GLD" not in {s["symbol"] for s in out["series"]}
    assert {s["symbol"] for s in out["series"]} == (set(svc.ETF_SYMBOLS) - {"GLD"}) | {"DTB3"}


def test_serie_vacia_de_fred_es_error_y_no_escribe(db, monkeypatch):
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (KEY, "x"))
    out = svc.ingest_benchmark_series(
        db,
        7,
        tiingo_fetcher=lambda s, t, st: [_row(s, close="10", adj="9")],
        fred_fetcher=lambda start: ([], 5),
        today=TODAY,
    )
    assert out["status"] == "partial"
    assert out["errors"] == [{"symbol": "DTB3", "error": "EmptySeriesError"}]
    assert "DTB3" not in {k[0] for k in _all(db)}


def test_todo_vacio_es_failed_no_ok(db, monkeypatch):
    monkeypatch.setattr(svc, "resolve_provider_key", lambda db_, t, p: (KEY, "x"))
    out = svc.ingest_benchmark_series(
        db, 7, tiingo_fetcher=lambda s, t, st: [], fred_fetcher=lambda start: ([], 0), today=TODAY
    )
    assert out["status"] == "failed" and out["series"] == []
    assert [e["symbol"] for e in out["errors"]] == [*svc.ETF_SYMBOLS, "DTB3"]
    assert _all(db) == {}


def test_ingest_dtb3_sin_tenant_ni_clave(db):
    # La corrida diaria programada: DTB3 entra sin clave BYOK ni tenant,
    # que era lo que dejaba el panel del Strategy Lab sin la serie.
    out = svc.ingest_dtb3(db, fred_fetcher=_fred_ok, today=TODAY)
    assert out["status"] == "ok" and out["errors"] == []
    assert [s["symbol"] for s in out["series"]] == ["DTB3"]
    assert out["series"][0]["days_without_value"] == 2
    assert _all(db)[("DTB3", D0)] == (Decimal("4.2"), None, "fred_dtb3_pct_annual")


def test_ingest_dtb3_vacia_es_error_declarado(db):
    with pytest.raises(svc.EmptySeriesError):
        svc.ingest_dtb3(db, fred_fetcher=lambda start: ([], 5), today=TODAY)
    assert _all(db) == {}


def test_tenants_con_clave_tiingo_solo_presencia_sin_descifrar(db):
    from app.models.entities import TenantProviderSettings

    db.add_all([
        TenantProviderSettings(tenant_id=7, provider_id="tiingo",
                               api_key_ciphertext="cifrado", api_key_last4="0001"),
        TenantProviderSettings(tenant_id=8, provider_id="tiingo",
                               api_key_ciphertext=None),
        TenantProviderSettings(tenant_id=9, provider_id="finnhub",
                               api_key_ciphertext="cifrado"),
    ])
    db.commit()
    assert svc.tenants_con_clave_tiingo(db) == [7]
    assert svc.tenant_tiene_clave_tiingo(db, 7) is True
    assert svc.tenant_tiene_clave_tiingo(db, 8) is False
    assert svc.tenant_tiene_clave_tiingo(db, None) is False
