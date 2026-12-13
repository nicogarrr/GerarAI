"""Investigación incremental: caché por ticker y cola de precálculo (P0)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import (
    Company,
    FinancialFact,
    MarketPrice,
    NewsEvent,
    Position,
    Tenant,
    ThesisVersion,
    WatchItem,
)
from app.models.entities import Base
from app.services import research_cache as rc

PROMPT = "prompt-test-v1"
LANG = "es"


@pytest.fixture()
def factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with session_local() as db:
        db.add(Tenant(id=1, external_id="t1", name="T1", status="active", metadata_={}))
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
            for i, t in ((1, "AAA"), (2, "BBB"), (3, "CCC"))
        )
        db.commit()
        # AAA en cartera; BBB en watchlist activa; CCC en watchlist pausada.
        db.add(Position(tenant_id=1, company_id=1, quantity=Decimal("1"), average_cost=Decimal("1")))
        db.add(WatchItem(tenant_id=1, symbol="BBB", auto_analysis_enabled=True))
        db.add(WatchItem(tenant_id=1, symbol="CCC", auto_analysis_enabled=False))
        db.add(
            FinancialFact(
                tenant_id=1,
                company_id=1,
                metric="revenue",
                value=Decimal("100"),
                period="FY2025",
            )
        )
        db.add(
            MarketPrice(
                company_id=1,
                date=date(2026, 12, 12),
                open=Decimal("10"),
                high=Decimal("10"),
                low=Decimal("10"),
                close=Decimal("10"),
            )
        )
        db.commit()
    return session_local


def _session(factory):
    db = factory()
    db.info["tenant_id"] = 1
    db.info["user_id"] = "u1"
    return db


def _thesis(db, company_id=1, version=1, created_at=None):
    thesis = ThesisVersion(
        tenant_id=1,
        company_id=company_id,
        version=version,
        status="final",
        thesis_markdown="# tesis",
        executive_summary="resumen",
        valuation_basis={},
    )
    if created_at is not None:
        thesis.created_at = created_at
    db.add(thesis)
    db.commit()
    return thesis


def _company(db, ticker="AAA"):
    return db.query(Company).filter_by(ticker=ticker).one()


def test_huella_material_estable_y_sensible_a_cambios(factory):
    with _session(factory) as db:
        company = _company(db)
        first = rc.material_fingerprint(db, company, prompt_version=PROMPT, language=LANG)
        again = rc.material_fingerprint(db, company, prompt_version=PROMPT, language=LANG)
        assert first == again
        # Idioma y versión de prompt forman parte de la identidad.
        assert (
            rc.material_fingerprint(db, company, prompt_version=PROMPT, language="en")
            != first
        )
        assert (
            rc.material_fingerprint(db, company, prompt_version="otro", language=LANG)
            != first
        )
        # Un hecho nuevo cambia la huella.
        db.add(
            FinancialFact(
                tenant_id=1,
                company_id=1,
                metric="net_income",
                value=Decimal("5"),
                period="FY2025",
            )
        )
        db.commit()
        changed = rc.material_fingerprint(db, company, prompt_version=PROMPT, language=LANG)
        assert changed != first
        # Una noticia guardada también.
        db.add(
            NewsEvent(
                tenant_id=1,
                company_id=1,
                title="Resultados",
                source="test",
                url="https://example.com/n1",
            )
        )
        db.commit()
        assert (
            rc.material_fingerprint(db, company, prompt_version=PROMPT, language=LANG)
            != changed
        )


def test_cache_hit_solo_con_huella_estampada_y_fresca(factory, monkeypatch):
    monkeypatch.setattr(rc, "_redis_client", lambda: None)
    rc.reset_research_cache_stats()
    with _session(factory) as db:
        company = _company(db)
        thesis = _thesis(db)
        # Sin huella estampada (versión legacy) no hay atajo.
        assert (
            rc.cached_thesis_if_unchanged(
                db, company, prompt_version=PROMPT, language=LANG, max_age_hours=20
            )
            is None
        )
        rc.stamp_material_fingerprint(
            db, company, thesis, prompt_version=PROMPT, language=LANG, max_age_hours=20
        )
        db.commit()
        hit = rc.cached_thesis_if_unchanged(
            db, company, prompt_version=PROMPT, language=LANG, max_age_hours=20
        )
        assert hit is not None and hit.id == thesis.id
        # Cambio material -> miss.
        db.add(
            MarketPrice(
                company_id=1,
                date=date(2026, 12, 13),
                open=Decimal("11"),
                high=Decimal("11"),
                low=Decimal("11"),
                close=Decimal("11"),
            )
        )
        db.commit()
        assert (
            rc.cached_thesis_if_unchanged(
                db, company, prompt_version=PROMPT, language=LANG, max_age_hours=20
            )
            is None
        )
    stats = rc.research_cache_stats()
    assert stats["hits"] == 1 and stats["misses"] == 2


def test_cache_vencida_no_reutiliza(factory, monkeypatch):
    monkeypatch.setattr(rc, "_redis_client", lambda: None)
    with _session(factory) as db:
        company = _company(db)
        thesis = _thesis(db, created_at=datetime.now(UTC) - timedelta(hours=30))
        rc.stamp_material_fingerprint(
            db, company, thesis, prompt_version=PROMPT, language=LANG, max_age_hours=20
        )
        db.commit()
        # Huella idéntica pero fuera de la ventana: toca re-recoger evidencia.
        assert (
            rc.cached_thesis_if_unchanged(
                db, company, prompt_version=PROMPT, language=LANG, max_age_hours=20
            )
            is None
        )
        assert rc.thesis_is_fresh(thesis, max_age_hours=0) is False


def test_espejo_redis_por_tenant_y_ticker(factory, monkeypatch):
    store = {}

    class FakeRedis:
        def set(self, key, value, ex=None):
            store[key] = (value, ex)
            return True

        def get(self, key):
            entry = store.get(key)
            return entry[0] if entry else None

    monkeypatch.setattr(rc, "_redis_client", lambda: FakeRedis())
    with _session(factory) as db:
        company = _company(db)
        thesis = _thesis(db)
        fingerprint = rc.stamp_material_fingerprint(
            db, company, thesis, prompt_version=PROMPT, language=LANG, max_age_hours=20
        )
        db.commit()
    cached = rc.read_research_cache(1, "aaa")
    assert cached is not None
    assert cached["thesis_id"] == thesis.id
    assert cached["material_fingerprint"] == fingerprint
    # Aislamiento por tenant y sin tenant no hay clave compartida.
    assert rc.read_research_cache(2, "AAA") is None
    assert rc.read_research_cache(None, "AAA") is None  # type: ignore[arg-type]
    assert store[rc.cache_key(1, "AAA")][1] == 20 * 3600


def test_plan_precalculo_prioriza_cartera_respeta_pausa_y_tope(factory, monkeypatch):
    monkeypatch.setattr(rc, "_redis_client", lambda: None)
    with _session(factory) as db:
        plan = rc.plan_precompute(
            db, prompt_version=PROMPT, language=LANG, max_age_hours=20, limit=1
        )
        # AAA (cartera) primero; BBB (watchlist) diferida por el tope;
        # CCC pausada ni se considera.
        assert plan["considered"] == 2
        assert plan["to_enqueue"] == ["AAA"]
        assert plan["cache_hits"] == []
        assert plan["deferred"] == 1

        # Con AAA en caché vigente, el plan encola BBB y salta AAA.
        thesis = _thesis(db)
        rc.stamp_material_fingerprint(
            db, _company(db), thesis, prompt_version=PROMPT, language=LANG, max_age_hours=20
        )
        db.commit()
        plan = rc.plan_precompute(
            db, prompt_version=PROMPT, language=LANG, max_age_hours=20, limit=25
        )
        assert plan["cache_hits"] == ["AAA"]
        assert plan["to_enqueue"] == ["BBB"]
        assert plan["deferred"] == 0


def test_actor_precalculo_apagado_por_defecto():
    from app.workers.dramatiq_app import precompute_research

    result = precompute_research.fn(tenant_id=1, user_id="u1")
    assert result["status"] == "skipped"
    assert result["reason"] == "flag_apagado"
