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


# ------------------------- calidad/completitud, catalizadores, dedup, citas


def test_quality_and_completeness_are_separate_scores():
    rec = build_recommendation(_full_inputs(reference_date="2026-12-15"))
    d = rec.to_dict()
    assert d["quality_score"] == rec.quality_score
    assert d["completeness_score"] == 100  # los 10 bloques presentes
    assert d["score_groups"]["calidad"]["max"] == 65
    assert d["score_groups"]["contexto"]["max"] == 35
    assert (d["score_groups"]["calidad"]["points"]
            + d["score_groups"]["contexto"]["points"]) == rec.score
    # Datos completos pero señal floja: completitud alta, calidad baja.
    floja = build_recommendation(_full_inputs(
        reference_date="2026-12-15",
        fair_value=dict(_full_inputs().fair_value or {}, value=101.0),
        analyst_target_mean=100.0, analyst_recommendation="vender",
        news=[{"title": "n", "impact_direction": "negative", "date": "2026-12-01"}],
        insider_buys=0, insider_sells=3, institutional_buying=False, dca_level=0,
    ))
    assert floja.completeness_score == 100
    assert floja.quality_score is not None and floja.quality_score < 40
    assert floja.verdict != "estudiar"


def test_past_or_undated_catalysts_do_not_score_or_complete_the_block():
    rec = build_recommendation(_full_inputs(
        reference_date="2026-12-15",
        catalysts=[
            {"title": "Launch", "type": "launch", "date": "2026-07-01"},   # pasado (ASTS)
            {"title": "Filing", "type": "filing_deadline", "date": "2026-04-01"},
            {"title": "Sin fecha", "type": "earnings"},
        ],
    ))
    assert rec.score_components["catalizadores"] == 0
    assert "catalysts" not in rec.confidence_blocks_present
    assert "SIN_DATOS: catalizadores" in rec.missing_data
    assert not any("Catalizador próximo" in w for w in rec.why)
    assert any("no cuentan como próximos" in r for r in rec.risks)


def test_future_catalysts_are_deduped_sorted_and_labelled_in_spanish():
    rec = build_recommendation(_full_inputs(
        reference_date="2026-12-15",
        catalysts=[
            {"id": 2, "title": "Quarterly earnings NASDAW", "type": "earnings", "date": "2027-02-01"},
            {"id": 1, "title": "earnings", "type": "earnings", "date": "2027-02-01"},  # duplicado
            {"title": "dividend", "type": "dividend", "date": "2027-01-10"},
        ],
    ))
    cats = [w for w in rec.why if w.startswith("Catalizador próximo")]
    assert len(cats) == 2
    assert "2027-01-10" in cats[0] and "Dividendo" in cats[0]  # cronológico
    assert "NASDAW" not in " ".join(rec.why)
    assert rec.score_components["catalizadores"] == 7  # 2 únicos, no 3


def test_not_publishable_names_the_plain_reason_and_blocks_study():
    fv = dict(_full_inputs().fair_value or {}, publishable=False, value=297.0,
              reason="la tesis sigue en borrador: faltan citas en el bloque de foso")
    rec = build_recommendation(_full_inputs(fair_value=fv, reference_date="2026-12-15"))
    assert rec.verdict != "estudiar"
    assert rec.upside_pct is None  # el +197 % orientativo no se publica
    assert rec.study_blockers[0] == "not_publishable"
    assert rec.study_blocker_reason and "borrador" in rec.study_blocker_reason
    assert "orientativo" in rec.what and "borrador" in rec.what
    assert rec.to_dict()["study_blockers"] == rec.study_blockers


def test_citations_carry_declared_date_or_period():
    rec = build_recommendation(_full_inputs(
        reference_date="2026-12-15",
        analyst_as_of="2026-12-10",
        insider_period="últimos 90 días",
        news=[{"title": "ACME supera previsiones", "source": "prensa",
               "impact_direction": "positive", "date": "2026-12-12"}],
    ))
    by_kind = {s.kind: s for s in rec.sources}
    assert by_kind["valor_justo"].as_of == "2026-11-01"
    assert by_kind["precio"].as_of == "2026-12-01"
    assert by_kind["tesis"].as_of == "2026-11-01"
    assert by_kind["analistas"].as_of == "2026-12-10"
    assert by_kind["insider"].period == "últimos 90 días"
    assert by_kind["noticia"].as_of == "2026-12-12"
    assert by_kind["catalizador"].as_of == "2027-01-15"
    assert by_kind["noticia"].to_dict()["as_of"] == "2026-12-12"
    # Sin fecha declarada se dice, no se inventa.
    sin = build_recommendation(_full_inputs(reference_date="2026-12-15", analyst_as_of=None))
    analistas = [s for s in sin.sources if s.kind == "analistas"][0]
    assert analistas.as_of is None and "sin fecha declarada" in analistas.detail


def test_repeated_claims_news_and_screens_are_deduped():
    rec = build_recommendation(_full_inputs(
        reference_date="2026-12-15",
        screener_matches=["Calidad barata", "calidad  barata", "CALIDAD BARATA"],
        news=[
            {"title": "ACME supera previsiones", "source": "a", "impact_direction": "positive", "date": "2026-12-12"},
            {"title": "ACME supera previsiones", "source": "b", "impact_direction": "positive", "date": "2026-12-12"},
        ],
        rag_sources=[
            SourceCitation(kind="rag", label="tesis.pdf", detail="Margen del 20%."),
            SourceCitation(kind="rag", label="tesis.pdf", detail="Margen del 20%."),
        ],
        entry_alerts=["Nivel 90", "nivel 90"],
    ))
    assert sum("Calidad barata" in w for w in rec.why) == 1
    assert sum(w.startswith("Noticia") for w in rec.why) == 1
    assert sum("Fuente documental" in w for w in rec.why) == 1
    assert len([s for s in rec.sources if s.kind == "rag"]) == 1
    assert len(rec.why) == len({w.lower() for w in rec.why})


def test_screener_dca_and_alert_citations_carry_their_real_dates():
    """Citas exactas: screener/DCA/alerta traían nombre sin fecha aunque
    la fuente la guarda (last_matched_at, signal_date, last_triggered_at)."""
    rec = build_recommendation(
        _full_inputs(
            screener_match_dates={"Calidad barata": "2026-12-10"},
            dca_as_of="2026-12-09",
            dca_period="semanal",
            entry_alerts=["Nivel 90"],
            entry_alert_dates={"Nivel 90": "2026-12-11"},
        )
    )
    by_kind = {s.kind: s for s in rec.sources}
    assert by_kind["screener"].as_of == "2026-12-10"
    assert "2026-12-10" in by_kind["screener"].detail
    assert by_kind["dca"].as_of == "2026-12-09"
    assert by_kind["dca"].period == "semanal"
    assert by_kind["alerta"].as_of == "2026-12-11"
    # Sin fecha en la fuente, la cita lo declara en vez de omitirlo.
    bare = build_recommendation(_full_inputs())
    bare_screener = [s for s in bare.sources if s.kind == "screener"][0]
    assert bare_screener.as_of is None
    assert "sin fecha de match declarada" in bare_screener.detail
