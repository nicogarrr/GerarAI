"""Precalentado de caches en proceso (app.core.cache_prewarm)."""

from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import cache_prewarm as cp
from app.models import Company, Position, Tenant, WatchItem
from app.models.entities import Base


@pytest.fixture()
def factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with SessionLocal() as db:
        db.add_all(
            [
                Tenant(id=i, external_id=f"t{i}", name=f"T{i}", status="active", metadata_={})
                for i in (1, 2, 3)
            ]
        )
        db.add_all(
            Company(
                id=i,
                ticker=t,
                name=t,
                exchange="X",
                currency="USD",
                sector="s",
                industry="i",
                company_type="mature",
                valuation_model="standard_dcf",
                factor_tags=[],
            )
            for i, t in ((1, "AAA"), (2, "BBB"), (3, "CCC"), (4, "DDD"))
        )
        db.commit()
        # AAA: tenants 1,2 (watch) y 3 (cartera); DDD: 1,2 (watch) y 3 (cartera); BBB: 1 y 2; CCC: 1.
        for t, sym in (
            (1, "AAA"),
            (2, "aaa"),
            (1, "BBB"),
            (2, "BBB"),
            (1, "CCC"),
            (1, "ZZZ"),
            (1, "DDD"),
            (2, "DDD"),
        ):
            db.add(WatchItem(tenant_id=t, symbol=sym))
        db.add(Position(tenant_id=3, company_id=1, quantity=Decimal("1"), average_cost=Decimal("1")))
        db.add(Position(tenant_id=3, company_id=4, quantity=Decimal("1"), average_cost=Decimal("1")))
        db.commit()
    return SessionLocal


def test_top_n_ordena_por_tenants_distintos_y_normaliza_simbolos(factory):
    with factory() as db:
        ids, items = cp.top_followed_company_ids(db, 2)
        all_ids, _ = cp.top_followed_company_ids(db, 10)
    assert ids == [1, 4]  # AAA y DDD empatan a 3 tenants: gana el id menor
    assert all_ids == [1, 4, 2, 3]  # ZZZ no existe
    assert items == {1: 4, 2: 3, 3: 2}


def test_warm_caches_llena_donante_y_margen_por_tenant_con_tope(factory, monkeypatch):
    donor, margin, pauses = [], [], []
    monkeypatch.setattr(
        "app.services.shared_public_fundamentals.select_donor_tenants_for_facts_batch",
        lambda db, ids, current_tenant_id: donor.append((current_tenant_id, list(ids))),
    )
    monkeypatch.setattr(
        "app.services.screener_context_metrics._margin_of_safety_cached",
        lambda db: margin.append(db.info["tenant_id"]),
    )
    stats = cp.warm_caches(factory, top_n=3, max_tenants=2, sleep=pauses.append, pause_seconds=0.5)
    assert stats == {"tenants": 2, "companies": 3, "errors": 0}
    assert donor == [(1, [1, 4, 2]), (2, [1, 4, 2])]  # tenant 1 (4 items) y 2 (3); el 3 queda fuera
    assert margin == [1, 2]
    assert pauses and set(pauses) == {0.5}


def test_top_n_cero_no_hace_nada(factory):
    assert cp.warm_caches(factory, top_n=0) == {"tenants": 0, "companies": 0, "errors": 0}


def test_un_tenant_que_falla_no_corta_a_los_demas(factory, monkeypatch):
    seen = []

    def margin(db):
        seen.append(db.info["tenant_id"])
        if db.info["tenant_id"] == 1:
            raise RuntimeError("boom")

    monkeypatch.setattr(
        "app.services.shared_public_fundamentals.select_donor_tenants_for_facts_batch", lambda *a, **k: {}
    )
    monkeypatch.setattr("app.services.screener_context_metrics._margin_of_safety_cached", margin)
    stats = cp.warm_caches(factory, top_n=3, max_tenants=3, sleep=lambda s: None)
    assert seen == [1, 2, 3]
    assert stats == {"tenants": 2, "companies": 3, "errors": 1}


def test_fallo_al_leer_el_top_n_se_registra_y_no_propaga(monkeypatch):
    @contextmanager
    def broken():
        raise RuntimeError("sin BD")
        yield

    assert cp.warm_caches(broken, top_n=5, sleep=lambda s: None) == {
        "tenants": 0,
        "companies": 0,
        "errors": 1,
    }


def test_el_hilo_espera_el_retardo_y_ejecuta_el_precalentado(monkeypatch):
    calls = []
    waited = []
    monkeypatch.setattr(cp.time, "sleep", waited.append)
    monkeypatch.setattr(
        cp,
        "warm_caches",
        lambda f, top_n: calls.append((f, top_n)) or {"tenants": 1, "companies": 2, "errors": 0},
    )
    thread = cp.start_cache_prewarm("fabrica", top_n=7, delay_seconds=12)
    thread.join(5)
    assert thread.name == "gerarai-cache-prewarm" and thread.daemon is True
    assert waited == [12] and calls == [("fabrica", 7)]


def test_el_hilo_no_propaga_si_el_precalentado_revienta(monkeypatch):
    monkeypatch.setattr(cp.time, "sleep", lambda s: None)

    def boom(f, top_n):
        raise RuntimeError("x")

    monkeypatch.setattr(cp, "warm_caches", boom)
    thread = cp.start_cache_prewarm("f", top_n=1, delay_seconds=0)
    thread.join(5)
    assert not thread.is_alive()


def test_por_defecto_el_precalentado_esta_apagado():
    from app.core.config import Settings

    assert Settings.model_fields["cache_prewarm_top_n"].default == 0
    assert Settings.model_fields["cache_prewarm_delay_seconds"].default == 90.0
