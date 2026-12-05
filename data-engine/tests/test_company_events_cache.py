"""Cache de las llamadas Finnhub de /events (calendario de mercado e historial EPS)."""

import asyncio
from types import SimpleNamespace

import pytest

from app.services import company_events_service as ces
from app.services.company_events_service import CompanyEventsService


class FakeFinnhub:
    def __init__(self, configured=True):
        self._configured = configured
        self.calls = []
        self.fail = False
        self.eps_payload = [{"symbol": "ABC", "period": "2025-09-30", "actual": 1.0, "estimate": 0.9, "surprisePercent": 11.1}]

    def configured(self):
        return self._configured

    async def _get(self, path, params):
        self.calls.append((path, tuple(sorted(params.items()))))
        if self.fail:
            raise RuntimeError("boom")
        if path == "/calendar/earnings":
            return {"earningsCalendar": [{"symbol": "ABC", "date": "2099-01-01", "quarter": 1, "year": 2099}]}
        return self.eps_payload


@pytest.fixture()
def svc(monkeypatch):
    service = CompanyEventsService(SimpleNamespace())
    service._finnhub = FakeFinnhub()
    return service


def run(coro):
    return asyncio.run(coro)


COMPANY = SimpleNamespace(ticker="ABC", name="ABC Inc")


def test_segunda_ficha_no_llama_a_finnhub_y_da_lo_mismo(svc):
    first = run(svc.get_events(COMPANY))
    n = len(svc._finnhub.calls)
    assert n >= 7  # 6 trozos de calendario + historial EPS
    second = run(svc.get_events(COMPANY))
    assert len(svc._finnhub.calls) == n
    assert {k: v for k, v in first.items() if k != "as_of"} == {k: v for k, v in second.items() if k != "as_of"}


def test_el_calendario_se_comparte_entre_tickers_y_solo_el_eps_es_por_simbolo(svc):
    run(svc.get_events(COMPANY))
    before = len(svc._finnhub.calls)
    run(svc.get_events(SimpleNamespace(ticker="XYZ", name="XYZ")))
    new = svc._finnhub.calls[before:]
    assert [path for path, _ in new] == ["/stock/earnings"]


def test_el_simbolo_del_eps_no_distingue_mayusculas(svc):
    run(svc._fetch_eps_history("abc"))
    run(svc._fetch_eps_history(" ABC "))
    assert len(svc._finnhub.calls) == 1


def test_un_fallo_no_se_cachea_y_se_reintenta(svc):
    svc._finnhub.fail = True
    assert run(svc._fetch_calendar_chunk("2025-01-01", "2025-03-31")) is None
    assert run(svc._fetch_eps_history("ABC")) is None
    svc._finnhub.fail = False
    assert run(svc._fetch_calendar_chunk("2025-01-01", "2025-03-31")) is not None
    assert run(svc._fetch_eps_history("ABC")) is not None
    assert len(svc._finnhub.calls) == 4


def test_payload_de_forma_invalida_no_se_cachea(svc, monkeypatch):
    async def bad(path, params):
        svc._finnhub.calls.append(path)
        return {"earningsCalendar": "no es lista"} if path == "/calendar/earnings" else {"x": 1}

    svc._finnhub._get = bad
    assert run(svc._fetch_calendar_chunk("a", "b")) == {"earningsCalendar": "no es lista"}
    run(svc._fetch_calendar_chunk("a", "b"))
    assert run(svc._fetch_eps_history("ABC")) is None
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 4


def test_sin_clave_no_llama_ni_cachea(svc):
    svc._finnhub = FakeFinnhub(configured=False)
    assert run(svc._fetch_calendar_chunk("a", "b")) is None
    assert run(svc._fetch_eps_history("ABC")) is None
    assert svc._finnhub.calls == [] and ces._events_cache == {}


def test_ttl_caduca(svc, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(ces.time, "monotonic", lambda: clock[0])
    run(svc._fetch_eps_history("ABC"))
    clock[0] += ces.EVENTS_CACHE_TTL_SECONDS - 1
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 1
    clock[0] += 2
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 2


def test_cache_acotada_se_vacia_al_llegar_al_maximo(svc, monkeypatch):
    monkeypatch.setattr(ces, "EVENTS_CACHE_MAX", 2)
    for sym in ("A", "B", "C"):
        run(svc._fetch_eps_history(sym))
    assert len(ces._events_cache) == 1
    run(svc._fetch_eps_history("A"))
    assert len(svc._finnhub.calls) == 4


def test_clear_events_cache_vacia(svc):
    run(svc._fetch_eps_history("ABC"))
    ces.clear_events_cache()
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 2


def test_la_clave_del_calendario_incluye_ambos_extremos(svc):
    run(svc._fetch_calendar_chunk("2025-01-01", "2025-03-31"))
    run(svc._fetch_calendar_chunk("2025-01-01", "2025-04-30"))
    assert len(svc._finnhub.calls) == 2


def _clock(monkeypatch, start=100.0):
    clock = [start]
    monkeypatch.setattr(ces.time, "monotonic", lambda: clock[0])
    return clock


def test_trozo_de_calendario_vacio_se_cachea_solo_ttl_corto(svc, monkeypatch):
    clock = _clock(monkeypatch)
    calls = svc._finnhub.calls

    async def empty(path, params):
        calls.append(path)
        return {"earningsCalendar": []}

    svc._finnhub._get = empty
    run(svc._fetch_calendar_chunk("a", "b"))
    clock[0] += 59
    run(svc._fetch_calendar_chunk("a", "b"))
    assert len(calls) == 1
    clock[0] += 2  # pasado el TTL corto, muy por debajo de 1 h
    run(svc._fetch_calendar_chunk("a", "b"))
    assert len(calls) == 2
    assert ces.EVENTS_EMPTY_CACHE_TTL_SECONDS == 60.0


def test_historial_eps_vacio_se_cachea_solo_ttl_corto(svc, monkeypatch):
    clock = _clock(monkeypatch)
    svc._finnhub.eps_payload = []
    run(svc._fetch_eps_history("ABC"))
    clock[0] += 59
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 1
    clock[0] += 2
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 2


def test_respuesta_con_datos_sigue_con_ttl_largo(svc, monkeypatch):
    clock = _clock(monkeypatch)
    run(svc._fetch_calendar_chunk("a", "b"))
    run(svc._fetch_eps_history("ABC"))
    clock[0] += ces.EVENTS_EMPTY_CACHE_TTL_SECONDS + 5
    run(svc._fetch_calendar_chunk("a", "b"))
    run(svc._fetch_eps_history("ABC"))
    assert len(svc._finnhub.calls) == 2
