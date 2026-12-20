"""Degradación por fila del consenso de analistas (watchlist grande).

Dos causas raíz generales, sin parche por ticker:
1. La lectura de filas por firma de Yahoo era la única de las cuatro
   sin guarda: si fallaba, se perdía el consenso agregado ya obtenido,
   el fallo no se cacheaba y cada carga/reintento repetía el error en
   esa fila (error con reintento permanente).
2. Sin tope de concurrencia, una watchlist de 56 en frío lanzaba 224
   peticiones simultáneas a Yahoo que se estorbaban entre sí y varias
   filas agotaban el presupuesto de lista sin llegar a consultar.
"""

import asyncio
import threading
import time

from app.services import analyst_targets_service as svc


def _run(coro):
    return asyncio.run(coro)


def test_records_failure_keeps_aggregate_consensus(monkeypatch):
    monkeypatch.setattr(svc, "_fetch_sync", lambda symbol: {
        "records": [], "records_failed": True,
        "consensus": {"mean": 42.0, "current": 40.0},
        "currency": "USD", "quote_type": "EQUITY",
    })
    service = svc.AnalystTargetsService()
    result = _run(service.get("ACME"))
    assert result.status == "available"
    assert result.consensus is not None and result.consensus.mean == 42.0
    assert result.note_code == "consensus_only"


def test_records_failure_without_coverage_on_real_equity_is_empty_not_error(monkeypatch):
    # Símbolo real confirmado (EQUITY + divisa) sin consenso ni filas:
    # «sin objetivos» cacheable, no un error con reintento eterno.
    monkeypatch.setattr(svc, "_fetch_sync", lambda symbol: {
        "records": [], "records_failed": True, "consensus": {},
        "currency": "EUR", "quote_type": "EQUITY",
    })
    service = svc.AnalystTargetsService()
    result = _run(service.get("ACME.MC"))
    assert result.status == "empty"
    assert result.note_code == "no_targets"


def test_records_failure_without_any_metadata_is_fetch_failed_and_retryable(monkeypatch):
    # Sin consenso, sin filas y sin metadatos: fallo de lectura de
    # verdad. No se cachea; el reintento puede recuperarlo.
    monkeypatch.setattr(svc, "_fetch_sync", lambda symbol: {
        "records": [], "records_failed": True, "consensus": {},
        "currency": None, "quote_type": None,
    })
    service = svc.AnalystTargetsService()
    result = _run(service.get("ACME"))
    assert result.status == "unavailable"
    assert result.note_code == "fetch_failed"
    monkeypatch.setattr(svc, "_fetch_sync", lambda symbol: {
        "records": [], "records_failed": False,
        "consensus": {"mean": 10.0}, "currency": "USD", "quote_type": "EQUITY",
    })
    assert _run(service.get("ACME")).status == "available"


def test_fetch_sync_records_exception_degrades_instead_of_raising(monkeypatch):
    def boom(symbol):
        raise RuntimeError("yahoo 404 upgrades_downgrades")

    monkeypatch.setattr(svc, "_fetch_records", boom)
    monkeypatch.setattr(svc, "_fetch_consensus", lambda symbol: {"mean": 7.0})
    monkeypatch.setattr(
        svc, "_fetch_currency_and_type",
        lambda symbol: {"currency": "USD", "quote_type": "EQUITY"},
    )
    monkeypatch.setattr(svc, "_fetch_first_trade_date", lambda symbol: None)
    data = svc._fetch_sync("ACME")
    assert data["records"] == []
    assert data["records_failed"] is True
    assert data["consensus"] == {"mean": 7.0}


def test_yahoo_concurrency_is_bounded_across_symbols(monkeypatch):
    # 30 símbolos en frío: nunca más de MAX_CONCURRENT_YAHOO_FETCHES
    # consultando a la vez; todos acaban entregando (la cola espera en
    # asyncio y la tarea sigue tras el timeout del consumidor).
    lock = threading.Lock()
    state = {"active": 0, "peak": 0}

    def fetch(symbol):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["active"], state["peak"])
        time.sleep(0.02)
        with lock:
            state["active"] -= 1
        return {"records": [], "consensus": {"mean": 1.0},
                "currency": "USD", "quote_type": "EQUITY"}

    monkeypatch.setattr(svc, "_fetch_sync", fetch)

    async def run():
        service = svc.AnalystTargetsService()
        results = await asyncio.gather(*(
            service.get(f"SYM{i}") for i in range(30)
        ))
        assert all(r.status == "available" for r in results)

    _run(run())
    assert state["peak"] <= svc.MAX_CONCURRENT_YAHOO_FETCHES
    assert state["peak"] > 1  # sigue habiendo paralelismo real


def test_consensus_failure_keeps_firm_rows(monkeypatch):
    # La lectura del agregado era la otra sin guarda: su fallo tiraba
    # también las filas por firma ya obtenidas. Se sirven las filas,
    # sin fabricar una media, y el agregado queda como transitorio.
    from datetime import UTC, datetime, timedelta

    recent = (datetime.now(UTC).date() - timedelta(days=3)).isoformat()
    monkeypatch.setattr(svc, "_fetch_sync", lambda symbol: {
        "records": [{"firm": "Casa Uno", "price_target": 50.0,
                     "date": recent}],
        "records_failed": False,
        "consensus": {}, "consensus_failed": True,
        "currency": "USD", "quote_type": "EQUITY",
    })
    service = svc.AnalystTargetsService()
    result = _run(service.get("ACME"))
    assert result.status == "available"
    assert [row.firm for row in result.rows] == ["Casa Uno"]
    assert result.consensus is None
    assert result.note_code == "fetch_failed"


def test_consensus_failure_without_rows_is_retryable_not_empty(monkeypatch):
    # Sin filas y sin agregado no se declara «sin objetivos»: fallo de
    # lectura reintentable, no un vacío cacheable.
    monkeypatch.setattr(svc, "_fetch_sync", lambda symbol: {
        "records": [], "records_failed": False,
        "consensus": {}, "consensus_failed": True,
        "currency": "USD", "quote_type": "EQUITY",
    })
    service = svc.AnalystTargetsService()
    result = _run(service.get("ACME"))
    assert result.status == "unavailable"
    assert result.note_code == "fetch_failed"


def test_fetch_sync_consensus_exception_degrades_instead_of_raising(monkeypatch):
    def boom(symbol):
        raise RuntimeError("yahoo quoteSummary 429")

    monkeypatch.setattr(svc, "_fetch_records", lambda symbol: [])
    monkeypatch.setattr(svc, "_fetch_consensus", boom)
    monkeypatch.setattr(
        svc, "_fetch_currency_and_type",
        lambda symbol: {"currency": "USD", "quote_type": "EQUITY"},
    )
    monkeypatch.setattr(svc, "_fetch_first_trade_date", lambda symbol: None)
    data = svc._fetch_sync("ACME")
    assert data["consensus"] == {}
    assert data["consensus_failed"] is True
    assert data["records_failed"] is False
