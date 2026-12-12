"""Enqueue por evento de la revisión de tesis (A22 cableado).

Un ThesisChange material ya no espera al barrido diario de las 07:00 UTC:
news_service y earnings_service encolan review_theses(ticker) al crear el
cambio. El helper es best-effort y fail-closed sin contexto de tenant.
"""
from __future__ import annotations

import sys
import types

from app.services.thesis_review_enqueue import enqueue_thesis_review


class _Db:
    def __init__(self, info):
        self.info = info


def _fake_workers(monkeypatch, calls, explode=False):
    module = types.ModuleType("app.workers.dramatiq_app")

    def coalesced_send(actor, **kwargs):
        if explode:
            raise RuntimeError("cola caída")
        calls.append((actor, kwargs))

    module.coalesced_send = coalesced_send
    module.review_theses = "review_theses_actor"
    monkeypatch.setitem(sys.modules, "app.workers.dramatiq_app", module)


def test_encola_con_contexto_de_tenant(monkeypatch):
    calls = []
    _fake_workers(monkeypatch, calls)
    db = _Db({"tenant_id": 2, "user_id": "nico"})
    assert enqueue_thesis_review(db, "aapl") is True
    assert calls == [
        ("review_theses_actor", {"tenant_id": 2, "user_id": "nico", "ticker": "AAPL"})
    ]


def test_sin_tenant_no_encola(monkeypatch):
    calls = []
    _fake_workers(monkeypatch, calls)
    assert enqueue_thesis_review(_Db({}), "AAPL") is False
    assert enqueue_thesis_review(_Db({"tenant_id": "2", "user_id": "nico"}), "AAPL") is False
    assert enqueue_thesis_review(_Db({"tenant_id": 2, "user_id": "nico"}), None) is False
    assert calls == []


def test_cola_caida_no_lanza(monkeypatch):
    calls = []
    _fake_workers(monkeypatch, calls, explode=True)
    db = _Db({"tenant_id": 2, "user_id": "nico"})
    assert enqueue_thesis_review(db, "AAPL") is False
