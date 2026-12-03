"""Tope de lotes /snapshots en curso: 503 + Retry-After en vez de encolar."""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import companies as mod
from app.models.entities import Base, Company


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        for t in ("AAA", "BBB"):
            session.add(Company(
                ticker=t, name=f"{t} Co", exchange="NASDAQ", currency="USD", sector="T", industry="T",
                company_type="holding", valuation_model="unassigned",
                special_sources=[], special_risks=[], factor_tags=[]))
        session.commit()
        yield session


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    monkeypatch.setattr(mod, "_snapshots_inflight", 0)
    monkeypatch.setattr(mod, "get_settings", lambda: SimpleNamespace(snapshots_max_inflight="2"))
    yield
    assert mod._snapshots_inflight == 0


def test_bajo_el_tope_el_resultado_es_el_mismo_que_sin_tope(db, monkeypatch):
    with_cap = mod.company_snapshots_batch(tickers="AAA,BBB,NOPE", db=db)
    direct_companies, missing = mod.resolve_companies(db, ["AAA", "BBB", "NOPE"])
    direct = mod.CompanySnapshotService().build_many(db, direct_companies)
    assert with_cap.missing == missing == ["NOPE"]
    assert {t: s.model_dump() for t, s in with_cap.snapshots.items()} == {
        c.ticker: direct[c.id].model_dump() for c in direct_companies}


def test_en_el_tope_responde_503_con_retry_after_y_sin_trabajo(db, monkeypatch):
    monkeypatch.setattr(mod, "_snapshots_inflight", 2)
    called = []
    monkeypatch.setattr(mod, "resolve_companies", lambda *a, **k: called.append(1))
    with pytest.raises(HTTPException) as e:
        mod.company_snapshots_batch(tickers="AAA", db=db)
    assert e.value.status_code == 503
    assert e.value.headers == {"Retry-After": str(mod.SNAPSHOTS_RETRY_AFTER_SECONDS)}
    assert called == []
    assert mod._snapshots_inflight == 2  # el rechazado no cuenta ni libera
    monkeypatch.setattr(mod, "_snapshots_inflight", 0)


def test_justo_debajo_del_tope_entra(db, monkeypatch):
    monkeypatch.setattr(mod, "_snapshots_inflight", 1)
    assert mod.company_snapshots_batch(tickers="AAA", db=db).missing == []
    assert mod._snapshots_inflight == 1
    monkeypatch.setattr(mod, "_snapshots_inflight", 0)


def test_el_slot_se_libera_si_el_servicio_falla(db, monkeypatch):
    def boom(self, db, companies):
        raise RuntimeError("fallo")

    monkeypatch.setattr(mod.CompanySnapshotService, "build_many", boom)
    with pytest.raises(RuntimeError):
        mod.company_snapshots_batch(tickers="AAA", db=db)
    assert mod._snapshots_inflight == 0


def test_400_por_exceso_de_tickers_no_consume_slot(db):
    with pytest.raises(HTTPException) as e:
        mod.company_snapshots_batch(tickers=",".join(f"X{i}" for i in range(mod.MAX_SNAPSHOT_BATCH_TICKERS + 1)), db=db)
    assert e.value.status_code == 400
    assert mod._snapshots_inflight == 0


@pytest.mark.parametrize("raw,expected", [
    ("3", 3), (" 7 ", 7), ("1", 1), ("0", mod.SNAPSHOTS_MAX_INFLIGHT_DEFAULT),
    ("-2", mod.SNAPSHOTS_MAX_INFLIGHT_DEFAULT), ("", mod.SNAPSHOTS_MAX_INFLIGHT_DEFAULT),
    ("abc", mod.SNAPSHOTS_MAX_INFLIGHT_DEFAULT), (None, mod.SNAPSHOTS_MAX_INFLIGHT_DEFAULT),
])
def test_limite_configurable_y_defecto_ante_valores_invalidos(monkeypatch, raw, expected):
    monkeypatch.setattr(mod, "get_settings", lambda: SimpleNamespace(snapshots_max_inflight=raw))
    assert mod._snapshots_max_inflight() == expected


def test_settings_con_valor_vacio_o_basura_no_se_rompe():
    from app.core.config import Settings

    for raw in ("", "abc", "0"):
        assert Settings(snapshots_max_inflight=raw).snapshots_max_inflight == raw
    assert Settings.model_fields["snapshots_max_inflight"].default is None


def test_carga_12_hilos_exactamente_el_tope_entra_y_el_resto_503(db, monkeypatch):
    """Carga: 12 llamadas simultaneas con el servicio bloqueado. Entran 2, 10 reciben
    503 al instante (no se encolan), y al soltar todo el contador vuelve a 0."""
    inside = threading.Barrier(3)  # 2 hilos dentro + el test
    release = threading.Event()

    def slow(self, db, companies):
        inside.wait(timeout=10)
        release.wait(timeout=10)
        return {}

    monkeypatch.setattr(mod.CompanySnapshotService, "build_many", slow)
    monkeypatch.setattr(mod, "resolve_companies", lambda db, req: ([], []))
    results: list[str] = []
    lock = threading.Lock()

    def call():
        try:
            mod.company_snapshots_batch(tickers="AAA", db=db)
            out = "ok"
        except HTTPException as exc:
            out = f"http{exc.status_code}"
        with lock:
            results.append(out)

    first = [threading.Thread(target=call) for _ in range(2)]
    for t in first:
        t.start()
    inside.wait(timeout=10)  # ambos dentro
    rest = [threading.Thread(target=call) for _ in range(10)]
    for t in rest:
        t.start()
    for t in rest:
        t.join(timeout=10)
    assert sorted(results) == ["http503"] * 10  # rechazados mientras los 2 siguen dentro
    assert mod._snapshots_inflight == 2
    release.set()
    for t in first:
        t.join(timeout=10)
    assert sorted(results) == ["http503"] * 10 + ["ok"] * 2
    assert mod._snapshots_inflight == 0


def test_leave_sin_entrar_no_deja_el_contador_negativo():
    mod._snapshots_leave()
    assert mod._snapshots_inflight == 0
