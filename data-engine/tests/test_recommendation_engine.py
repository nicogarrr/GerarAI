"""Motor de recomendaciones: puntuación determinista y honestidad fail-closed.

Los datos se construyen a mano (nada de red ni de mercado real): cada test
fija las entradas y comprueba la salida. El motor no persiste nada ni
ejecuta órdenes: ``build_recommendation`` es una función pura.
"""

import pytest

from app.services.recommendation_engine import (
    DISCLAIMER_ES,
    RecommendationInputs,
    SourceCitation,
    build_recommendation,
)


def _full_inputs(**overrides):
    kwargs = {
        "ticker": "ACME",
        "fair_value": {
            "value": 130.0,
            "currency": "EUR",
            "source": "tesis",
            "rule": "tesis_vigente",
            "stale": False,
            "publishable": True,
            "as_of": "2026-11-01",
            "thesis_version": 3,
        },
        "price": 100.0,
        "price_currency": "EUR",
        "price_as_of": "2026-12-01",
        "price_source": "cached_market_data",
        "thesis_version": 3,
        "thesis_status": "published",
        "thesis_as_of": "2026-11-01",
        "analyst_target_mean": 125.0,
        "analyst_recommendation": "comprar",
        "analyst_count": 4,
        "screener_matches": ["Calidad barata"],
        "catalysts": [{"title": "Resultados", "date": "2027-01-15", "type": "earnings"}],
        "news": [{"title": "ACME supera previsiones", "source": "prensa", "impact_direction": "positive"}],
        "insider_buys": 3,
        "insider_sells": 0,
        "institutional_buying": True,
        "institutional_note": "Dos gestores 13F aumentaron posición (brain_13f_tools).",
        "dca_level": 3,
        "dca_status": "confirmed",
        "dca_source": "dca_signal_engine (persistido)",
        "held": False,
        "rag_sources": [
            SourceCitation(kind="rag", label="tesis.pdf", detail="Tesis ACME, pág. 2: margen del 20%.")
        ],
        "invalidation_rules": [{"metric": "revenue_growth", "threshold": 0.05}],
    }
    kwargs.update(overrides)
    return RecommendationInputs(**kwargs)


def test_full_data_recommends_study_with_explanation_and_sources():
    rec = build_recommendation(_full_inputs())
    assert rec.verdict == "estudiar"
    assert rec.score is not None and 65 <= rec.score <= 100
    assert 0.0 <= rec.confidence <= 1.0
    assert rec.upside_pct == pytest.approx(0.30)
    assert rec.disclaimer == DISCLAIMER_ES
    assert "Not financial advice" in rec.disclaimer
    # Cada afirmación dice de dónde sale.
    assert any("Valor justo 130.0" in w for w in rec.why)
    assert any("Potencial" in w and "30.0%" in w for w in rec.why)
    assert any("Calidad barata" in w for w in rec.why)
    kinds = {s.kind for s in rec.sources}
    assert {"valor_justo", "precio", "tesis", "rag", "screener", "catalizador"} <= kinds
    # La cita RAG es la aportada, no una inventada.
    rag = [s for s in rec.sources if s.kind == "rag"]
    assert len(rag) == 1 and rag[0].label == "tesis.pdf"
    assert rec.invalidators  # qué invalidaría la tesis, siempre presente
    assert rec.risks
    d = rec.to_dict()
    assert d["verdict"] == "estudiar" and d["score"] == rec.score


def test_no_fair_value_is_sin_datos_not_an_invented_recommendation():
    rec = build_recommendation(_full_inputs(fair_value=None, thesis_version=None, thesis_status=None))
    assert rec.verdict == "sin_base"
    assert rec.score is None
    assert rec.confidence == 0.0
    assert rec.upside_pct is None
    assert any("SIN_DATOS: valor justo" in m for m in rec.missing_data)
    assert "Sin valor justo" in rec.what
    assert "Not financial advice" in rec.disclaimer


def test_no_rag_sources_means_no_citations():
    rec = build_recommendation(_full_inputs(rag_sources=[]))
    assert rec.verdict == "estudiar"
    assert not [s for s in rec.sources if s.kind == "rag"]
    assert not any("Fuente documental" in w for w in rec.why)


def test_confidence_is_bounded_and_capped_when_fair_value_is_stale():
    rec = build_recommendation(_full_inputs())
    assert 0.0 <= rec.confidence <= 1.0
    stale_fv = dict(_full_inputs().fair_value or {}, stale=True)
    rec_stale = build_recommendation(_full_inputs(fair_value=stale_fv))
    assert rec_stale.confidence <= 0.6
    assert any("desactualizada" in r for r in rec_stale.risks)
    non_pub = dict(_full_inputs().fair_value or {}, publishable=False)
    rec_np = build_recommendation(_full_inputs(fair_value=non_pub))
    assert rec_np.confidence <= 0.5
    assert any("no es publicable" in r for r in rec_np.risks)
    # No publicable: ni potencial publicado ni 35/35 de valoración.
    assert rec_np.upside_pct is None
    assert rec_np.score_components["valoracion"] == 0
    assert not any("Potencial frente al valor justo" in w for w in rec_np.why)


def test_price_above_fair_value_is_not_a_priority_and_names_the_risk():
    rec = build_recommendation(_full_inputs(price=150.0))
    assert rec.upside_pct == pytest.approx(-0.1333, abs=1e-3)
    assert rec.verdict in ("vigilar", "no_prioritaria")
    assert any("por encima del valor justo" in r for r in rec.risks)


def test_missing_blocks_are_listed_as_sin_datos():
    rec = build_recommendation(
        RecommendationInputs(
            ticker="ACME",
            fair_value={"value": 120.0, "source": "motor", "rule": "motor_publicable",
                        "stale": False, "publishable": True},
            price=100.0,
        )
    )
    assert rec.verdict in ("vigilar", "no_prioritaria", "estudiar")
    assert "SIN_DATOS: consenso de analistas" in rec.missing_data
    assert "SIN_DATOS: screener" in rec.missing_data
    assert "SIN_DATOS: catalizadores" in rec.missing_data
    assert "SIN_DATOS: nivel DCA" in rec.missing_data


def test_invalidation_rules_are_described_not_invented():
    rec = build_recommendation(_full_inputs(invalidation_rules=[]))
    assert any("Sin reglas de invalidación" in inv for inv in rec.invalidators)


def test_english_copy_keeps_the_disclaimer():
    rec = build_recommendation(_full_inputs(language="en"))
    assert "Not financial advice" in rec.disclaimer
    assert rec.to_dict()["verdict_label"] == "Study in depth"


def test_disabled_sources_travel_with_the_recommendation():
    rec = build_recommendation(
        _full_inputs(disabled_sources=["RAG de conocimiento (knowledge_rag_v1) apagado: KNOWLEDGE_RAG_ENABLED=false"])
    )
    assert rec.disabled_sources == [
        "RAG de conocimiento (knowledge_rag_v1) apagado: KNOWLEDGE_RAG_ENABLED=false"
    ]
    assert rec.to_dict()["disabled_sources"] == rec.disabled_sources


def test_vector_chat_gate_is_off_by_default(monkeypatch):
    from app.services import recommendation_engine as engine

    monkeypatch.delenv("CAVAAI_ENABLE_VECTOR_CHAT", raising=False)
    assert engine._vector_chat_enabled() is False
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_CHAT", "1")
    assert engine._vector_chat_enabled() is True
    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_CHAT", "0")
    assert engine._vector_chat_enabled() is False


def test_build_never_persists_or_orders_anything():
    # El motor es puro: no recibe sesión ni cliente, así que no puede
    # escribir en BD ni lanzar órdenes. La prueba es estructural: la
    # firma solo acepta RecommendationInputs y devuelve un dataclass.
    import inspect

    from app.services import recommendation_engine as engine

    params = inspect.signature(engine.build_recommendation).parameters
    assert list(params) == ["inp"]
    assert "db" not in params and "session" not in params
    assert not hasattr(engine.build_recommendation, "commit")
    # Y el adaptador declara solo lectura en su docstring.
    assert "Solo lectura" in (engine.build_inputs.__doc__ or "")
    assert "persiste recomendaciones" in (engine.build_inputs.__doc__ or "")


# ------------------------------------------- adaptador (sqlite en memoria)


@pytest.fixture()
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    yield session
    session.close()


def _company(db, ticker):
    from app.models.entities import Company

    company = Company(ticker=ticker, name=ticker, exchange="NYSE", currency="USD",
                      company_type="listed", valuation_model="dcf")
    db.add(company)
    db.flush()
    return company


def test_adapter_feeds_catalysts_from_persisted_earnings_dates(db):
    """Regresión: build_catalysts con listas vacías salía siempre vacío.

    Con EarningsDate persistida en rango, el catalizador aparece.
    """
    from datetime import date, timedelta

    from app.models.entities import EarningsDate
    from app.services.recommendation_engine import build_inputs

    company = _company(db, "ACME")
    db.add(EarningsDate(
        ticker="ACME",
        event_date=date.today() + timedelta(days=10),
        session="before-market",
        source="yahoo",
        source_label="Yahoo",
    ))
    db.commit()

    inp = build_inputs(db, company)
    assert any(
        c.get("type") == "earnings" and c.get("ticker") == "ACME" for c in inp.catalysts
    ), inp.catalysts
    # Sin valor justo no hay recomendación, pero el catalizador sí se leyó.
    rec = build_recommendation(inp)
    assert rec.verdict == "sin_base"
    assert any("Resultados trimestrales" in w for w in rec.why)


def test_adapter_declares_disabled_sources(db, monkeypatch):
    """Con el RAG legacy apagado (defecto), el adaptador lo declara."""
    from app.services.recommendation_engine import build_inputs

    monkeypatch.delenv("CAVAAI_ENABLE_VECTOR_CHAT", raising=False)
    company = _company(db, "ACME")
    inp = build_inputs(db, company)
    assert any("knowledge_rag" in note or "KNOWLEDGE_RAG_ENABLED" in note for note in inp.disabled_sources)
    assert any("RAG legacy" in note for note in inp.disabled_sources)
    assert any("Equipo de expertos" in note for note in inp.disabled_sources)
    assert not inp.rag_sources  # apagado: sin citas inventadas


def test_expert_verdict_is_explained_without_scoring():
    """A22: el veredicto persistido entra como evidencia, no como puntos."""
    base = build_recommendation(_full_inputs())
    rec = build_recommendation(
        _full_inputs(
            expert_verdict={
                "label": "Mantener",
                "rationale": "La valoración sostiene la tesis",
                "finished_at": "2026-12-10T09:00:00+00:00",
                "answered": ["fundamental", "risk"],
                "stances": {"fundamental": "positive", "risk": "negative"},
                "conflicts": ["fundamental y riesgo discrepan"],
                "judge_timed_out": False,
            }
        )
    )
    assert rec.score == base.score  # sin doble conteo
    assert any("Veredicto del equipo de expertos: Mantener (2026-12-10)" in w for w in rec.why)
    assert any("La valoración sostiene la tesis." in w for w in rec.why)
    assert any(s.kind == "expertos" for s in rec.sources)
    assert any("Expertos en contra" in r and "risk" in r for r in rec.risks)
    assert any("Choque entre expertos" in r for r in rec.risks)


def test_expert_judge_timeout_is_declared_not_invented():
    rec = build_recommendation(
        _full_inputs(
            expert_verdict={
                "label": None,
                "rationale": "",
                "finished_at": "2026-12-10T09:00:00+00:00",
                "answered": ["fundamental"],
                "stances": {"fundamental": "positive"},
                "conflicts": [],
                "judge_timed_out": True,
            }
        )
    )
    assert not any(s.kind == "expertos" for s in rec.sources)
    assert any("juez no llegó a tiempo" in r for r in rec.risks)
