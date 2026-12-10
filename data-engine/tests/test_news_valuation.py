"""Pack de evidencia de noticias en la valoracion (W-G2).

El pack es evidencia, no senal: los numeros de la valoracion no cambian
con o sin noticias, y sin noticias (o con RAG/BD caidos) el pack lo dice
en vez de inventar nada. Sin modelos ni red: BD SQLite en memoria.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import CalculatedMetric, Company, FinancialFact
from app.models.entities import Base, NewsEvent
from app.services.news_rag import NewsHit
from app.services.news_valuation import (
    attach_news_evidence,
    build_and_attach_news_evidence,
    build_news_evidence_pack,
)
from app.services.valuation_service import ValuationService

TODAY = datetime(2026, 12, 7, tzinfo=UTC).date()


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


@pytest.fixture
def company(db):
    row = Company(
        ticker="HONCONTR",
        name="Honesty Contract Co",
        exchange="NASDAQ",
        currency="USD",
        sector="Technology",
        industry="Software",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(row)
    db.flush()
    return row


def _event(
    db: Session,
    company: Company,
    *,
    title: str = "Titular",
    days_ago: int = 2,
    date_source: str = "source",
    materiality_score: int = 5,
    impact_direction: str = "neutral",
    requires_update: bool = False,
    affected_thesis: bool = False,
) -> NewsEvent:
    row = NewsEvent(
        tenant_id=1,
        company_id=company.id,
        # Fecha relativa a TODAY (el as_of fijo), no a now(): con now()
        # el evento queda en el futuro del as_of y decay_weight sale None
        # en cuanto pasa el 2026-12-07 (flake dependiente de fecha).
        date=datetime.combine(TODAY, time.min, tzinfo=UTC) - timedelta(days=days_ago),
        title=title,
        source="yahoo",
        url="https://example.com/noticia",
        summary="Resumen de la noticia.",
        event_type="general",
        materiality_score=materiality_score,
        impact_direction=impact_direction,
        affected_thesis=affected_thesis,
        requires_update=requires_update,
        metadata_={"date_source": date_source},
    )
    db.add(row)
    db.commit()
    return row


def _facts(db: Session, company: Company) -> None:
    for metric, value in {
        "revenue": 1000,
        "free_cash_flow": 120,
        "revenue_growth": 0.07,
        "shares_diluted": 100,
        "net_debt": 200,
    }.items():
        db.add(
            FinancialFact(
                company_id=company.id,
                metric=metric,
                value=Decimal(str(value)),
                unit="USD",
                period="FY2025",
                fiscal_year=2025,
                fiscal_quarter="FY",
                source_type="contract_test",
                confidence=Decimal("0.9"),
            )
        )
    db.add(
        CalculatedMetric(
            company_id=company.id,
            metric="wacc",
            value=0.08,
            unit="decimal",
            period="2025-12-31:FY",
            fiscal_year=2025,
            status="ok",
            definition_version="WACC_STANDARD_V1",
            formula="ke*E/(D+E) + kd*(1-t)*D/(D+E)",
        )
    )
    db.commit()


# ---------------------------------------------------------------------------
# pack desde BD
# ---------------------------------------------------------------------------


def test_pack_from_db_counts_and_marks_review(db, company):
    _event(
        db,
        company,
        title="Material negativa",
        days_ago=1,
        materiality_score=8,
        impact_direction="negative",
        requires_update=True,
    )
    _event(db, company, title="Leve", days_ago=3, materiality_score=3)
    pack = build_news_evidence_pack(db, company, as_of=TODAY)
    assert pack["status"] == "ok"
    assert pack["source"] == "db"
    assert pack["counts"] == {"total": 2, "material": 1, "negative": 1, "review_required": 1}
    assert pack["review_required"] is True
    assert pack["items"][0]["title"] == "Material negativa"
    assert pack["items"][0]["date_source"] == "source"
    assert pack["items"][0]["decay_weight"] is not None
    assert "Not financial advice" in pack["disclaimer"]


def test_pack_unverified_date_has_no_decay_weight(db, company):
    _event(db, company, date_source="ingested_at_fallback")
    pack = build_news_evidence_pack(db, company, as_of=TODAY)
    assert pack["status"] == "ok"
    item = pack["items"][0]
    assert item["date_source"] == "ingested_at_fallback"
    assert item["decay_weight"] is None


def test_pack_no_news_is_explicit(db, company):
    pack = build_news_evidence_pack(db, company, as_of=TODAY)
    assert pack["status"] == "no_news"
    assert pack["source"] == "none"
    assert pack["items"] == []
    assert pack["review_required"] is False


def test_pack_rag_failure_falls_back_to_db(db, company):
    _event(db, company, title="Desde BD")

    def _boom():
        raise RuntimeError("Qdrant caido")

    pack = build_news_evidence_pack(db, company, as_of=TODAY, rag_search=_boom)
    assert pack["status"] == "ok"
    assert pack["source"] == "db"
    assert pack["rag_status"] == "unavailable"
    assert pack["items"][0]["title"] == "Desde BD"


def test_pack_rag_hits_win_over_db(db, company):
    _event(db, company, title="Desde BD")
    hit = NewsHit(
        news_id=99,
        title="Desde RAG",
        text="Texto RAG",
        source="yahoo",
        url="https://example.com/rag",
        published_date=TODAY,
        date_source="source",
        decay_weight=1.0,
        score=0.9,
        materiality_score=9,
        impact_direction="negative",
        event_type="general",
        requires_update=True,
        affected_thesis=False,
    )
    pack = build_news_evidence_pack(db, company, as_of=TODAY, rag_search=lambda: [hit])
    assert pack["status"] == "ok"
    assert pack["source"] == "news_rag"
    assert pack["rag_status"] == "ok"
    assert [i["title"] for i in pack["items"]] == ["Desde RAG"]
    assert pack["review_required"] is True


def test_pack_unavailable_when_db_fails(db, company, monkeypatch):
    import app.services.news_valuation as nv

    monkeypatch.setattr(
        nv, "recent_company_news", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("BD caida"))
    )
    pack = build_news_evidence_pack(db, company, as_of=TODAY)
    assert pack["status"] == "unavailable"
    assert pack["source"] == "unavailable"
    assert pack["items"] == []


def test_attach_does_not_touch_numbers_and_marks_review():
    result = {"status": "ok", "expected_value": 42.0, "base_value": 40.0, "trace": {}}
    reviewed = {
        "status": "ok",
        "source": "db",
        "items": [],
        "review_required": True,
        "counts": {"total": 0, "material": 0, "negative": 0, "review_required": 1},
    }
    out = attach_news_evidence(result, reviewed)
    assert out["expected_value"] == 42.0
    assert out["base_value"] == 40.0
    assert out["news_evidence"] is reviewed
    assert out["trace"]["news_review_required"] is True


def test_attach_without_review_leaves_trace_clean():
    result = {"status": "ok", "expected_value": 42.0, "trace": {}}
    out = attach_news_evidence(result, {"status": "no_news", "review_required": False})
    assert out["expected_value"] == 42.0
    assert "news_review_required" not in out["trace"]


# ---------------------------------------------------------------------------
# valoracion real: los numeros no cambian con o sin noticias
# ---------------------------------------------------------------------------


def test_value_company_numbers_identical_with_and_without_news(db, company):
    _facts(db, company)
    before = ValuationService().value_company(db, company)
    assert before["news_evidence"]["status"] == "no_news"
    assert before["publishable"] is True
    _event(
        db,
        company,
        title="Material negativa",
        materiality_score=8,
        impact_direction="negative",
        requires_update=True,
    )
    after = ValuationService().value_company(db, company)
    for key in (
        "expected_value",
        "base_value",
        "bear_value",
        "bull_value",
        "margin_of_safety",
        "status",
        "publishable",
    ):
        assert after.get(key) == before.get(key), key
    pack = after["news_evidence"]
    assert pack["status"] == "ok"
    assert pack["source"] == "db"  # RAG apagado por defecto: pack desde BD
    assert pack["review_required"] is True
    assert after["trace"]["news_review_required"] is True


def test_build_and_attach_never_raises(db, company):
    result = {"status": "ok", "trace": {}}
    out = build_and_attach_news_evidence(db, company, result, as_of=TODAY)
    assert out["news_evidence"]["status"] == "no_news"


def test_decay_weight_solo_para_fechas_no_futuras(db, company):
    """age >= 0: un evento posterior al as_of no recibe peso; el mismo dia pesa 1,0."""
    _event(db, company, title="Hoy", days_ago=0)
    _event(db, company, title="Hace 30 dias", days_ago=30)
    pack = build_news_evidence_pack(db, company, as_of=TODAY)
    by_title = {i["title"]: i["decay_weight"] for i in pack["items"]}
    assert by_title["Hoy"] == 1.0  # age 0 cuenta (>= y no >)
    assert by_title["Hace 30 dias"] == 0.5  # una half-life exacta

    # as_of anterior a la publicacion (evento futuro respecto al as_of): sin peso.
    past = build_news_evidence_pack(db, company, as_of=TODAY - timedelta(days=1))
    hoy = [i for i in past["items"] if i["title"] == "Hoy"]
    assert hoy and hoy[0]["decay_weight"] is None


# ---------------------------------------------------------------------------
# gancho completo: ajustes, RAG y degradaciones (entradas distintas, salidas distintas)
# ---------------------------------------------------------------------------

from types import SimpleNamespace  # noqa: E402


def _settings(**over):
    base = {"news_rag_enabled": False, "news_rag_max_age_days": 90, "news_rag_half_life_days": 30.0, "news_rag_top_k": 5}
    base.update(over)
    return SimpleNamespace(**base)


def _patch_settings(monkeypatch, settings):
    import app.core.config as cfg

    monkeypatch.setattr(cfg, "get_settings", lambda: settings)


def test_attach_crea_trace_si_falta_o_no_es_dict():
    pack = {"status": "ok", "review_required": True}
    assert attach_news_evidence({"status": "ok"}, pack)["trace"] == {"news_review_required": True}
    assert attach_news_evidence({"status": "ok", "trace": "x"}, pack)["trace"] == {"news_review_required": True}


def test_gancho_sin_rag_respeta_max_age_de_los_ajustes(db, company, monkeypatch):
    import app.services.news_rag as rag

    llamadas = []
    monkeypatch.setattr(rag, "make_news_store", lambda s: llamadas.append(s))
    _event(db, company, title="Vieja", days_ago=100)
    _patch_settings(monkeypatch, _settings(news_rag_max_age_days=90))
    corto = build_and_attach_news_evidence(db, company, {"trace": {}}, as_of=TODAY)["news_evidence"]
    assert corto["status"] == "no_news" and corto["source"] == "none"
    _patch_settings(monkeypatch, _settings(news_rag_max_age_days=200))
    largo = build_and_attach_news_evidence(db, company, {"trace": {}}, as_of=TODAY)["news_evidence"]
    assert [i["title"] for i in largo["items"]] == ["Vieja"]
    assert largo["source"] == "db" and largo["rag_status"] == "not_configured"
    assert llamadas == []  # news_rag_enabled=False: ni se construye el store


def test_gancho_con_rag_pasa_los_ajustes_al_buscador(db, company, monkeypatch):
    import app.services.news_rag as rag

    capturado = {}
    hit = NewsHit(
        news_id=7, title="Desde RAG", text="t", source="yahoo", url="https://example.com/r",
        published_date=TODAY, date_source="source", decay_weight=1.0, score=0.9, materiality_score=9,
        impact_direction="negative", event_type="general", requires_update=True, affected_thesis=False,
    )

    def _searcher(store, embedder, **kw):
        capturado.update(kw, store=store, embedder=embedder)
        return lambda: [hit]

    monkeypatch.setattr(rag, "make_news_store", lambda s: "STORE")
    monkeypatch.setattr(rag, "make_news_embedder", lambda s: "EMB")
    monkeypatch.setattr(rag, "make_rag_searcher", _searcher)
    _patch_settings(
        monkeypatch,
        _settings(news_rag_enabled=True, news_rag_max_age_days=45, news_rag_half_life_days=12.5, news_rag_top_k=3),
    )
    out = build_and_attach_news_evidence(db, company, {"trace": {}}, as_of=TODAY)
    assert capturado["store"] == "STORE" and capturado["embedder"] == "EMB"
    assert capturado["max_age_days"] == 45 and capturado["half_life_days"] == 12.5 and capturado["top_k"] == 3
    assert capturado["tenant_id"] == 1 and capturado["company"] is company
    assert out["news_evidence"]["source"] == "news_rag" and out["news_evidence"]["rag_status"] == "ok"
    assert out["trace"]["news_review_required"] is True


def test_gancho_con_rag_roto_cae_a_bd(db, company, monkeypatch):
    import app.services.news_rag as rag

    _event(db, company, title="Desde BD")
    monkeypatch.setattr(rag, "make_news_store", lambda s: (_ for _ in ()).throw(RuntimeError("qdrant caido")))
    _patch_settings(monkeypatch, _settings(news_rag_enabled=True))
    pack = build_and_attach_news_evidence(db, company, {"trace": {}}, as_of=TODAY)["news_evidence"]
    assert pack["source"] == "db" and [i["title"] for i in pack["items"]] == ["Desde BD"]


def test_gancho_con_ajustes_rotos_devuelve_pack_unavailable(db, company, monkeypatch):
    import app.core.config as cfg

    monkeypatch.setattr(cfg, "get_settings", lambda: (_ for _ in ()).throw(RuntimeError("config rota")))
    out = build_and_attach_news_evidence(db, company, {"status": "ok", "trace": {}}, as_of=TODAY)
    pack = out["news_evidence"]
    assert pack["status"] == "unavailable" and pack["source"] == "unavailable"
    assert pack["company_ticker"] == "HONCONTR" and pack["as_of"] == TODAY.isoformat()
    assert pack["review_required"] is False and "news_review_required" not in out["trace"]
