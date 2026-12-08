"""Twelve Data EUR/USD 1min y XAU/USD 1h: paginacion, huecos, presupuesto y aislamiento."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models.market_bar import MarketBar, MarketGap
from app.services import twelvedata_fx_ingest as td
from app.services.provider_catalog import DATA_PROVIDER_CATALOG

KEY = "td-clave-secreta-0001"
NOW = datetime(2026, 12, 8, 17, 19, 30, tzinfo=UTC)
EUR = td.SERIES["EURUSD"]
XAU = td.SERIES["XAUUSD"]


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[MarketBar.__table__, MarketGap.__table__])
    with Session(engine) as session:
        yield session
    engine.dispose()


def _rec(ts: datetime, o="1.1", h="1.2", low="1.0", c="1.15"):
    return {"datetime": ts.strftime("%Y-%m-%d %H:%M:%S"), "open": o, "high": h, "low": low, "close": c}


def _minutes(start: datetime, n: int, step=60):
    return [_rec(start + timedelta(seconds=step * i)) for i in range(n)]


class Pager:
    """Simula la API: devuelve hasta ``size`` barras con datetime <= end (ASC), como end_date inclusivo."""

    def __init__(self, recs, size=3):
        self.recs, self.size, self.calls = sorted(recs, key=lambda r: r["datetime"]), size, []

    def __call__(self, spec, key, end):
        self.calls.append((spec.symbol, key, end))
        ok = [r for r in self.recs if end is None or r["datetime"] <= end.strftime("%Y-%m-%d %H:%M:%S")]
        return ok[-self.size :]


def _count(db, model=MarketBar, **where):
    q = select(func.count()).select_from(model)
    for k, v in where.items():
        q = q.where(getattr(model, k) == v)
    return db.scalar(q)


def test_catalogo_twelvedata_licencia_personal_y_limites():
    spec = DATA_PROVIDER_CATALOG["twelvedata"]
    assert spec.base_url == "https://api.twelvedata.com" and spec.auth_param == "Authorization" and spec.auth_location == "header"
    assert "uso personal" in (spec.license_note or "") and "800/dia" in (spec.license_note or "")


def test_parse_descarta_barra_en_formacion_y_ordena():
    t = datetime(2026, 12, 8, 17, 16, tzinfo=UTC)
    recs = [_rec(t + timedelta(minutes=2)), _rec(t), _rec(t + timedelta(minutes=3)), _rec(t + timedelta(minutes=1))]
    bars = td.parse_values(recs, EUR, now=NOW)
    # 17:18 cierra a 17:19:00 <= 17:19:30 (valida); 17:19 cierra a 17:20 > now (en formacion)
    assert [b.ts_utc.minute for b in bars] == [16, 17, 18]


def test_parse_frontera_barra_cerrada_justo_ahora():
    t = datetime(2026, 12, 8, 17, 18, tzinfo=UTC)
    assert len(td.parse_values([_rec(t)], EUR, now=t + timedelta(seconds=60))) == 1
    assert len(td.parse_values([_rec(t)], EUR, now=t + timedelta(seconds=59))) == 0
    h = datetime(2026, 12, 8, 16, 0, tzinfo=UTC)
    assert len(td.parse_values([_rec(h)], XAU, now=h + timedelta(seconds=3600))) == 1
    assert len(td.parse_values([_rec(h)], XAU, now=h + timedelta(seconds=3599))) == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"datetime": "2026-12-01 10:00:00", "open": "1", "high": "2", "low": "0.5"},  # falta close
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), o="abc"),
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), o="0"),
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), o="-1"),
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), o="0", h="0", low="0", c="0"),
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), c="nan"),
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), h="1.0", low="1.0", o="1.1", c="1.0"),  # open > high
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), h="1.2", low="1.12", o="1.1", c="1.15"),  # open < low
        _rec(datetime(2026, 12, 1, 10, tzinfo=UTC), h="1.1", low="1.0", o="1.05", c="1.15"),  # close > high
        {"datetime": "2026-12-01", "open": "1", "high": "1", "low": "1", "close": "1"},
    ],
)
def test_parse_rechaza_fila_mala_sin_descartarla(bad):
    with pytest.raises(td.TwelveDataError):
        td.parse_values([bad], EUR, now=NOW)


def test_parse_rechaza_marca_duplicada():
    t = datetime(2026, 12, 1, 10, tzinfo=UTC)
    with pytest.raises(td.TwelveDataError, match="duplicada"):
        td.parse_values([_rec(t), _rec(t)], EUR, now=NOW)


def test_backfill_pagina_hacia_atras_hasta_el_inicio_y_no_duplica_el_solape(db):
    start = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    pager = Pager(_minutes(start, 8), size=3)  # 10:00..10:07
    rep = td.backfill_series(db, 1, "EURUSD", KEY, fetch=pager, sleep=lambda s: None, now=NOW)
    assert rep["stopped"] == "start_of_history"
    assert _count(db) == 8 and _count(db, symbol="EURUSD", source="twelvedata", interval="1m", tenant_id=1) == 8
    # cada llamada pide con la clave y pagina por end_date = primera barra de la pagina previa
    assert [c[1] for c in pager.calls] == [KEY] * len(pager.calls)
    assert pager.calls[0][2] is None and pager.calls[1][2] == datetime(2026, 12, 8, 10, 5, tzinfo=UTC)
    assert rep["license"] == td.LICENSE and rep["gaps_in_series"] == 0
    assert rep["first_utc"].startswith("2026-12-08T10:00") and rep["last_utc"].startswith("2026-12-08T10:07")


def test_backfill_respeta_tope_de_llamadas_y_duerme_entre_llamadas(db):
    pager = Pager(_minutes(datetime(2026, 12, 8, 10, 0, tzinfo=UTC), 30), size=3)
    sleeps: list[float] = []
    rep = td.backfill_series(db, 1, "EURUSD", KEY, max_calls=4, fetch=pager, sleep=sleeps.append, now=NOW, pacer=td.Pacer(sleeps.append, lambda: 0.0))
    assert rep["stopped"] == "budget" and rep["calls_used"] == 4 and len(pager.calls) == 4
    assert sleeps == [td.SECONDS_BETWEEN_CALLS] * 3
    assert td.SECONDS_BETWEEN_CALLS >= 60 / 8  # 8 creditos/min del plan Basic
    assert _count(db) == 3 * 4 - 3  # 3 paginas nuevas de 3 + solape de 1 barra por pagina


def test_backfill_incremental_para_al_alcanzar_lo_guardado(db):
    start = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    td.backfill_series(db, 1, "EURUSD", KEY, fetch=Pager(_minutes(start, 6), 3), sleep=lambda s: None, now=NOW)
    pager = Pager(_minutes(start, 12), size=4)  # llegan 6 barras nuevas (10:06..10:11)
    rep = td.backfill_series(db, 1, "EURUSD", KEY, fetch=pager, sleep=lambda s: None, now=NOW)
    assert rep["stopped"] == "caught_up"
    assert _count(db) == 12
    assert len(pager.calls) == 2  # 10:08-10:11 y 10:04-10:07 (ya cubre 10:05 guardada)


def test_backfill_sin_barras_cerradas_y_fuente_que_repite_pagina(db):
    t = NOW - timedelta(seconds=10)
    rep = td.backfill_series(db, 1, "EURUSD", KEY, fetch=lambda s, k, e: [_rec(t)], sleep=lambda s: None, now=NOW)
    assert rep["stopped"] == "no_closed_bars" and _count(db) == 0
    fixed = _minutes(datetime(2026, 12, 8, 10, 0, tzinfo=UTC), 3)
    rep = td.backfill_series(db, 1, "EURUSD", KEY, max_calls=10, fetch=lambda s, k, e: fixed, sleep=lambda s: None, now=NOW)
    assert rep["stopped"] == "no_progress" and rep["calls_used"] == 2


def test_backfill_rechaza_serie_y_tope_invalidos(db):
    with pytest.raises(td.TwelveDataError, match="no soportada"):
        td.backfill_series(db, 1, "SPXUSD", KEY, fetch=lambda *a: [], sleep=lambda s: None, now=NOW)
    with pytest.raises(td.TwelveDataError, match="max_calls"):
        td.backfill_series(db, 1, "EURUSD", KEY, max_calls=0, fetch=lambda *a: [], sleep=lambda s: None, now=NOW)


def test_huecos_umbral_5_intervalos_1m_y_1h(db):
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    recs = [_rec(t0), _rec(t0 + timedelta(seconds=300)), _rec(t0 + timedelta(seconds=601))]  # 300 s: no hueco; 301 s: hueco
    td.backfill_series(db, 1, "EURUSD", KEY, fetch=Pager(recs, 10), sleep=lambda s: None, now=NOW)
    gaps = db.scalars(select(MarketGap)).all()
    assert [g.seconds for g in gaps] == [301] and gaps[0].interval == "1m"
    h0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    hrecs = [_rec(h0), _rec(h0 + timedelta(hours=5)), _rec(h0 + timedelta(hours=10, seconds=1))]  # 5 h: no hueco; >5 h: hueco
    rep = td.backfill_series(db, 1, "XAUUSD", KEY, fetch=Pager(hrecs, 10), sleep=lambda s: None, now=NOW)
    xg = db.scalars(select(MarketGap).where(MarketGap.symbol == "XAUUSD")).all()
    assert [g.seconds for g in xg] == [18001] and rep["gap_threshold_seconds"] == 18000 and xg[0].interval == "1h"


def test_dos_tenants_y_dos_series_no_se_pisan_y_los_vecinos_ajenos_no_cuentan(db):
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    td.backfill_series(db, 2, "EURUSD", KEY, fetch=Pager(_minutes(t0, 5), 10), sleep=lambda s: None, now=NOW)
    td.backfill_series(db, 1, "XAUUSD", KEY, fetch=Pager(_minutes(t0, 4, 3600), 10), sleep=lambda s: None, now=NOW)
    # tenant 1 EURUSD con barras mas viejas y mas nuevas: el hueco no debe cerrarse con las del tenant 2
    pager = Pager([_rec(t0 - timedelta(hours=1)), _rec(t0 + timedelta(hours=1))], 10)
    td.backfill_series(db, 1, "EURUSD", KEY, fetch=pager, sleep=lambda s: None, now=NOW)
    assert _count(db, tenant_id=2) == 5 and _count(db, tenant_id=1, symbol="XAUUSD") == 4
    mine = db.scalars(select(MarketGap).where(MarketGap.tenant_id == 1, MarketGap.symbol == "EURUSD")).all()
    assert [g.seconds for g in mine] == [7200]
    # reingestar tenant 1 no toca tenant 2 ni la otra serie
    td.backfill_series(db, 1, "EURUSD", KEY, fetch=pager, sleep=lambda s: None, now=NOW)
    assert _count(db, tenant_id=2) == 5 and _count(db, tenant_id=1, symbol="XAUUSD") == 4


def test_error_en_pagina_hace_rollback_de_esa_pagina_y_conserva_las_previas(db, monkeypatch):
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    pages = [_minutes(t0 + timedelta(minutes=3), 3), [_rec(t0, o="abc")]]
    seen = iter(pages)
    with pytest.raises(td.TwelveDataError):
        td.backfill_series(db, 1, "EURUSD", KEY, fetch=lambda s, k, e: next(seen), sleep=lambda s: None, now=NOW)
    assert _count(db) == 3


def test_commit_fallido_hace_rollback(db, monkeypatch):
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    td.backfill_series(db, 1, "EURUSD", KEY, fetch=Pager(_minutes(t0, 3), 10), sleep=lambda s: None, now=NOW)
    real = db.commit
    monkeypatch.setattr(db, "commit", lambda: (_ for _ in ()).throw(RuntimeError("commit")))
    with pytest.raises(RuntimeError):
        td.backfill_series(db, 1, "EURUSD", KEY, fetch=Pager(_minutes(t0, 3), 10, ) if False else Pager([_rec(t0 + timedelta(hours=2))], 10), sleep=lambda s: None, now=NOW)
    monkeypatch.setattr(db, "commit", real)
    assert _count(db) == 3


class _Resp:
    def __init__(self, status, body=None):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


def test_fetch_page_parametros_clave_404_y_errores_sin_filtrar_la_clave(monkeypatch):
    seen = {}

    def fake(url, params=None, headers=None, timeout=None):
        seen.update(url=url, params=params, headers=headers)
        return _Resp(200, {"values": [_rec(datetime(2026, 12, 1, 10, tzinfo=UTC))]})

    monkeypatch.setattr(httpx, "get", fake)
    end = datetime(2026, 12, 1, 12, 30, tzinfo=UTC)
    assert len(td.fetch_page(EUR, KEY, end)) == 1
    p = seen["params"]
    assert seen["url"].endswith("/time_series") and "apikey" not in p and KEY not in str(p) and p["timezone"] == "UTC"
    assert (p["symbol"], p["interval"], p["outputsize"], p["order"]) == ("EUR/USD", "1min", 5000, "ASC")
    assert p["end_date"] == "2026-12-01 12:30:00"
    assert seen["headers"] == {"Authorization": f"apikey {KEY}"}  # cabecera, no URL
    td.fetch_page(XAU, KEY, None)
    assert "end_date" not in seen["params"] and seen["params"]["interval"] == "1h"

    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(200, {"status": "error", "code": 404, "message": "Data not found"}))
    assert td.fetch_page(EUR, KEY, end) == []
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(200, {"status": "error", "code": 429, "message": KEY}))
    with pytest.raises(td.TwelveDataError) as e1:
        td.fetch_page(EUR, KEY, end)
    assert KEY not in str(e1.value) and "429" in str(e1.value)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(500, {}))
    with pytest.raises(td.TwelveDataError) as e2:
        td.fetch_page(EUR, KEY, end)
    assert "500" in str(e2.value) and KEY not in str(e2.value)


def test_ingest_sin_clave_no_llama(db, monkeypatch):
    monkeypatch.setattr(td, "resolve_provider_key", lambda d, t, p: (None, "platform"))

    def nunca(*a):
        raise AssertionError("sin clave no se llama")

    out = td.ingest_twelvedata_fx(db, 1, fetch=nunca, sleep=lambda s: None, now=NOW)
    assert out["status"] == "failed" and out["series"] == [] and _count(db) == 0
    assert [e["symbol"] for e in out["errors"]] == ["ALL"] and "sin clave" in out["errors"][0]["error"]


def test_ingest_reparte_presupuesto_aisla_fallos_y_no_filtra_la_clave(db, monkeypatch):
    monkeypatch.setattr(td, "resolve_provider_key", lambda d, t, p: (KEY, "ns"))
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    eur = Pager(_minutes(t0, 30), 3)

    def fetch(spec, key, end):
        if spec.symbol == "XAUUSD":
            raise td.TwelveDataError(f"boom {key}")
        return eur(spec, key, end)

    out = td.ingest_twelvedata_fx(db, 1, max_calls=3, fetch=fetch, sleep=lambda s: None, now=NOW)
    assert out["status"] == "partial"
    assert out["errors"] == [{"symbol": "XAUUSD", "error": "sin presupuesto de llamadas"}]
    assert out["series"][0]["calls_used"] == 3 and KEY not in repr(out)
    out2 = td.ingest_twelvedata_fx(db, 1, max_calls=10, fetch=fetch, sleep=lambda s: None, now=NOW)
    assert {e["symbol"]: e["error"] for e in out2["errors"]} == {"XAUUSD": "TwelveDataError"} and KEY not in repr(out2)


def test_ingest_ok_las_dos_series(db, monkeypatch):
    monkeypatch.setattr(td, "resolve_provider_key", lambda d, t, p: (KEY, "ns"))
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)

    def fetch(spec, key, end):
        return Pager(_minutes(t0, 4, spec.seconds), 10)(spec, key, end)

    out = td.ingest_twelvedata_fx(db, 1, fetch=fetch, sleep=lambda s: None, now=NOW)
    assert out["status"] == "ok" and [s["symbol"] for s in out["series"]] == ["EURUSD", "XAUUSD"]
    assert all(s["license"] == td.LICENSE for s in out["series"])


def test_load_csv_ok_y_errores(db):
    text = "datetime,open,high,low,close\n2026-12-01 10:00:00,1.1,1.2,1.0,1.15\n2026-12-01 10:01:00,1.1,1.2,1.0,1.15\n"
    rep = td.load_csv(db, 1, "EURUSD", text, now=NOW)
    assert rep["bars_written"] == 2 and rep["source"] == "twelvedata" and _count(db) == 2
    for bad in ("datetime,open,high,low\n2026-12-01 10:00:00,1,1,1\n", "datetime,open,high,low,close\n"):
        with pytest.raises(td.TwelveDataError):
            td.load_csv(db, 1, "EURUSD", bad, now=NOW)
    with pytest.raises(td.TwelveDataError, match="no soportada"):
        td.load_csv(db, 1, "SPXUSD", text, now=NOW)
    assert _count(db) == 2


_OWN = {"tenant_id": 1, "symbol": "EURUSD", "source": "twelvedata", "interval": "1m"}
_DIM = {
    "otro_tenant": {"tenant_id": 2},
    "otro_simbolo": {"symbol": "GBPUSD"},
    "otra_fuente": {"source": "histdata"},
    "otro_intervalo": {"interval": "5m"},
}
T0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


def _foreign_bar(db, kind, ts):
    db.add(MarketBar(**{**_OWN, **_DIM[kind]}, ts_utc=ts, open=1, high=1, low=1, close=1))
    db.commit()


def _own_gaps(db):
    rows = db.scalars(
        select(MarketGap).where(*(getattr(MarketGap, k) == v for k, v in _OWN.items())).order_by(MarketGap.gap_start_utc)
    ).all()
    return [(g.gap_start_utc.replace(tzinfo=UTC), g.seconds) for g in rows]


@pytest.mark.parametrize("kind", list(_DIM))
def test_reingesta_no_borra_barras_ni_huecos_de_otra_serie_dentro_del_rango(db, kind):
    foreign_bar_ts = T0 + timedelta(hours=1)
    _foreign_bar(db, kind, foreign_bar_ts)
    db.add(MarketGap(**{**_OWN, **_DIM[kind]}, gap_start_utc=T0 + timedelta(minutes=30), gap_end_utc=T0 + timedelta(minutes=45), seconds=900))
    db.commit()
    page = [_rec(T0), _rec(T0 + timedelta(hours=2))]
    td.backfill_series(db, 1, "EURUSD", KEY, fetch=lambda s, k, e: page, sleep=lambda s: None, now=NOW, max_calls=1)
    foreign = {**_OWN, **_DIM[kind]}
    assert _count(db, **foreign) == 1
    assert _count(db, MarketGap, **foreign) == 1
    assert _own_gaps(db) == [(T0, 7200)]


@pytest.mark.parametrize("kind", list(_DIM))
def test_vecina_anterior_ajena_no_cierra_el_hueco_propio(db, kind):
    td.load_csv(db, 1, "EURUSD", "datetime,open,high,low,close\n2026-12-08 10:00:00,1,1.1,1,1\n2026-12-08 10:01:00,1,1.1,1,1\n", now=NOW)
    _foreign_bar(db, kind, T0 + timedelta(hours=2, minutes=59))
    page2 = "datetime,open,high,low,close\n2026-12-08 13:00:00,1,1.1,1,1\n2026-12-08 13:01:00,1,1.1,1,1\n"
    td.load_csv(db, 1, "EURUSD", page2, now=NOW)
    assert _own_gaps(db) == [(T0 + timedelta(minutes=1), 3 * 3600 - 60)]
    td.load_csv(db, 1, "EURUSD", page2, now=NOW)  # reingesta: el hueco de frontera se sustituye, no se duplica
    assert _own_gaps(db) == [(T0 + timedelta(minutes=1), 3 * 3600 - 60)]


@pytest.mark.parametrize("kind", list(_DIM))
def test_vecina_posterior_ajena_no_parte_el_hueco_propio(db, kind):
    td.load_csv(db, 1, "EURUSD", "datetime,open,high,low,close\n2026-12-08 13:00:00,1,1.1,1,1\n2026-12-08 13:01:00,1,1.1,1,1\n", now=NOW)
    _foreign_bar(db, kind, T0 + timedelta(hours=2, minutes=59))
    td.load_csv(db, 1, "EURUSD", "datetime,open,high,low,close\n2026-12-08 10:00:00,1,1.1,1,1\n2026-12-08 10:01:00,1,1.1,1,1\n", now=NOW)
    assert _own_gaps(db) == [(T0 + timedelta(minutes=1), 3 * 3600 - 60)]


def test_tope_por_ejecucion_fijado_y_dos_ejecuciones_caben_en_el_dia():
    assert td.DEFAULT_MAX_CALLS == 300
    assert 2 * td.DEFAULT_MAX_CALLS < 800  # creditos/dia del plan Basic


def test_pacer_es_global_entre_series_y_descuenta_el_tiempo_ya_pasado():
    now = [0.0]
    sleeps: list[float] = []
    pace = td.Pacer(sleeps.append, lambda: now[0])
    pace.wait()  # primera llamada: sin espera
    now[0] = 2.0
    pace.wait()
    assert sleeps == [td.SECONDS_BETWEEN_CALLS - 2.0]
    now[0] = 100.0
    pace.wait()
    assert len(sleeps) == 1  # ya paso de sobra: no duerme


def test_ingest_espacia_tambien_entre_la_ultima_llamada_de_una_serie_y_la_primera_de_la_otra(db, monkeypatch):
    monkeypatch.setattr(td, "resolve_provider_key", lambda d, t, p: (KEY, "ns"))
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    sleeps: list[float] = []
    monkeypatch.setattr(td.time, "monotonic", lambda: 0.0)

    def fetch(spec, key, end):
        return Pager(_minutes(t0, 4, spec.seconds), 10)(spec, key, end)

    out = td.ingest_twelvedata_fx(db, 1, fetch=fetch, sleep=sleeps.append, now=NOW)
    assert out["status"] == "ok"
    n = sum(s["calls_used"] for s in out["series"])
    assert len(sleeps) == n - 1  # una espera por cada llamada salvo la primera, incluida la frontera de series


def test_primera_pagina_vacia_es_sin_datos_no_inicio_de_historia(db, monkeypatch):
    rep = td.backfill_series(db, 1, "EURUSD", KEY, fetch=lambda s, k, e: [], sleep=lambda s: None, now=NOW)
    assert rep["stopped"] == "no_data" and rep["bars_written"] == 0 and _count(db) == 0
    monkeypatch.setattr(td, "resolve_provider_key", lambda d, t, p: (KEY, "ns"))
    out = td.ingest_twelvedata_fx(db, 1, fetch=lambda s, k, e: [], sleep=lambda s: None, now=NOW)
    assert out["status"] == "failed" and out["series"] == []
    assert {e["symbol"] for e in out["errors"]} == {"EURUSD", "XAUUSD"} and "sin datos" in out["errors"][0]["error"]


def test_segunda_pagina_vacia_sigue_siendo_inicio_de_historia(db):
    t0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    pages = iter([_minutes(t0, 3), []])
    rep = td.backfill_series(db, 1, "EURUSD", KEY, fetch=lambda s, k, e: next(pages), sleep=lambda s: None, now=NOW)
    assert rep["stopped"] == "start_of_history" and rep["bars_written"] == 3
