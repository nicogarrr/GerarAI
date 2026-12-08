"""Herramienta de régimen del Cerebro: lectura determinista del snapshot.

La pregunta es la real del probing en prod: «¿en qué régimen de mercado
estamos?» caía al LLM y se quedaba en un timeout. Con esta herramienta la
respuesta es el snapshot guardado (FRED + HMM + concentración), con fecha y
cobertura declaradas; sin snapshot, el hueco se declara y no se inventa.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, MarketRegimeSnapshot
from app.services import brain_regime_tools
from app.services.brain_regime_tools import answer_regime_question


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _metric(value, day, unit="porcentaje", key="DGS10"):
    return {
        "value": value,
        "date": day.isoformat(),
        "unit": unit,
        "source": "FRED",
        "source_url": f"https://fred.stlouisfed.org/series/{key}",
        "fetched_at": datetime(2026, 12, 8, 6, 0, tzinfo=UTC).isoformat(),
        "evidence_id": 42,
    }


def _snapshot(db, *, days_old=0, coverage="ok", metrics=None, probabilities=None):
    today = datetime.now(UTC).date()
    metrics = (
        metrics
        if metrics is not None
        else {
            "treasury_10y_us": _metric(4.25, today, key="DGS10"),
            "treasury_2y_us": _metric(3.85, today, key="DGS2"),
            "yield_curve_10y_2y_us": {
                "value": 0.4,
                "date": today.isoformat(),
                "unit": "puntos porcentuales",
                "input_evidence_ids": [42, 43],
                "method": "DGS10 menos DGS2 en la misma fecha",
            },
            "vix_us": _metric(16.5, today, unit="índice", key="VIXCLS"),
            "high_yield_spread_us": _metric(3.1, today, unit="puntos porcentuales", key="BAMLH0A0HYM2"),
            "hmm": {
                "status": "disponible",
                "date": today.isoformat(),
                "trained_through": (today - timedelta(days=1)).isoformat(),
                "training_sessions": 400,
                "method": "HMM gaussiano de 2 estados",
            },
            "top_ten_sp500": {
                "status": "disponible",
                "weight_top_ten_pct": 34.7,
                "date": today.isoformat(),
                "source_url": "https://www.spglobal.com/spdji/factsheet.pdf",
            },
        }
    )
    snap = MarketRegimeSnapshot(
        snapshot_date=today - timedelta(days=days_old),
        model_version="macro-context-hmm-v2",
        input_hash="abc123",
        metrics=metrics,
        probabilities=probabilities if probabilities is not None else {"state_0": 0.833, "state_1": 0.167},
        evidence_ids=[42],
        coverage=coverage,
        generated_at=datetime.now(UTC),
    )
    db.add(snap)
    db.commit()
    return snap


def test_pregunta_regimen_responde_con_el_snapshot(db):
    _snapshot(db)
    response = answer_regime_question(db, "¿En qué régimen de mercado estamos?")
    assert response is not None
    assert response.model == "deterministic"
    assert response.prompt_version == "brain-regime-v1"
    assert response.llm_trace == {"path": "regime", "provider_calls": 0, "generated": False}
    assert "Régimen de mercado" in response.answer
    assert "cobertura completa" in response.answer
    assert "Bono EE. UU. 10 años: 4,25%" in response.answer
    assert "Curva 10 años − 2 años: 0,40 pp" in response.answer
    assert "VIX: 16,50" in response.answer
    assert "Diferencial high yield: 3,10 pp" in response.answer
    assert "estado 0 83,3%, estado 1 16,7%" in response.answer
    assert "34,7%" in response.answer
    assert "no es una recomendación de inversión" in response.answer
    assert len(response.sources) == 6  # 5 métricas FRED con URL + factsheet
    assert all(source["type"] in {"market_observation", "sp500_factsheet"} for source in response.sources)


def test_risk_on_off_enruta_aqui(db):
    _snapshot(db)
    response = answer_regime_question(db, "¿Estamos risk-on o risk-off?")
    assert response is not None
    assert response.llm_trace["path"] == "regime"


def test_mercado_en_general_enruta_aqui(db):
    _snapshot(db)
    response = answer_regime_question(db, "¿Cómo está el mercado en general?")
    assert response is not None
    assert response.llm_trace["path"] == "regime"


def test_pregunta_ajena_devuelve_none(db):
    assert answer_regime_question(db, "¿qué dividendos paga en diciembre?") is None
    assert answer_regime_question(db, "¿a cuánto está el VIX?") is None


def test_concepto_no_lo_coge(db):
    assert answer_regime_question(db, "¿Qué es un régimen de mercado?") is None


def test_otro_mercado_no_lo_coge(db):
    assert answer_regime_question(db, "¿Cómo está el mercado inmobiliario en Madrid?") is None
    assert answer_regime_question(db, "¿Cuál es la situación del mercado laboral?") is None


def test_con_compania_nombrada_no_lo_coge(db):
    from app.models import Company

    db.add(
        Company(
            ticker="ASTS",
            name="AST SpaceMobile",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    assert answer_regime_question(db, "¿Cómo está el mercado para ASTS?") is None


def test_sin_snapshot_declara_el_hueco(db):
    response = answer_regime_question(db, "¿En qué régimen de mercado estamos?")
    assert response is not None
    assert response.insufficient_data is True
    assert "todavía no hay ningún snapshot de régimen guardado" in response.answer
    assert "No voy a inventar el régimen" in response.answer
    assert response.sources == []


def test_snapshot_obsoleto_declara_cobertura(db):
    _snapshot(db, days_old=10)
    response = answer_regime_question(db, "¿en qué régimen de mercado estamos?")
    assert response is not None
    assert "obsoleta" in response.answer


def test_cobertura_parcial_declara_las_metricas_que_faltan(db):
    today = datetime.now(UTC).date()
    _snapshot(
        db,
        coverage="partial",
        metrics={
            "vix_us": _metric(16.5, today, unit="índice", key="VIXCLS"),
            "hmm": {"status": "sin datos", "reason": "observaciones recientes ausentes"},
            "top_ten_sp500": {"status": "sin datos", "reason": "no_snapshot_in_disk"},
        },
        probabilities={},
    )
    response = answer_regime_question(db, "¿en qué régimen de mercado estamos?")
    assert response is not None
    assert "cobertura parcial" in response.answer
    assert response.answer.count("sin datos recientes en el snapshot") == 6
    assert "Modelo de estados (HMM)**: sin datos (observaciones recientes ausentes)" in response.answer
    assert "Concentración top 10 del S&P 500**: sin datos (no_snapshot_in_disk)" in response.answer


def test_respuesta_en_ingles(db, monkeypatch):
    monkeypatch.setattr(brain_regime_tools, "_english", lambda: True)
    _snapshot(db)
    response = answer_regime_question(db, "Are we risk-on or risk-off right now?")
    assert response is not None
    assert "Market regime" in response.answer
    assert "coverage: complete" in response.answer
    assert "US 10-year Treasury: 4.25%" in response.answer
    assert "state 0 83.3%, state 1 16.7%" in response.answer
    assert "not investment advice" in response.answer


def test_sin_snapshot_en_ingles(db, monkeypatch):
    monkeypatch.setattr(brain_regime_tools, "_english", lambda: True)
    response = answer_regime_question(db, "what market regime are we in?")
    assert response is not None
    assert response.insufficient_data is True
    assert "no regime snapshot stored yet" in response.answer
    assert "won't invent a regime" in response.answer


def test_pregunta_vacia_devuelve_none(db):
    assert answer_regime_question(db, "") is None
    assert answer_regime_question(db, None) is None


def test_como_esta_el_mercado_enruta_aqui(db):
    _snapshot(db)
    response = answer_regime_question(db, "¿Cómo está el mercado?")
    assert response is not None
    assert response.llm_trace["path"] == "regime"


# --- Correcciones del auditor (NO-FAV #7254) -------------------------------


def test_regimen_a_secas_sin_contexto_no_enruta(db):
    assert answer_regime_question(db, "¿En qué régimen estamos?") is None


def test_frases_fiscales_no_las_coge(db):
    for frase in (
        "mi régimen fiscal",
        "régimen fiscal de los dividendos",
        "régimen de dividendos de KO",
        "régimen de retenciones",
        "régimen de IRPF en España",
        "régimen de ahorro",
        "tax regime for dividends",
        "régimen fiscal del mercado de valores",
    ):
        assert answer_regime_question(db, frase) is None, frase


def test_otros_mercados_no_los_coge(db):
    for frase in (
        "¿Cómo está el mercado de criptomonedas?",
        "¿Cómo está el mercado de bonos?",
        "¿Cómo está el mercado europeo?",
        "¿Cuál es la situación del mercado inmobiliario?",
        "¿Cómo está el mercado laboral?",
    ):
        assert answer_regime_question(db, frase) is None, frase


def test_token_ticker_desconocido_en_ruta_ambigua_no_enruta(db):
    # Sin ASTS en el catálogo la guardia de compañías no resuelve; el token
    # tipo ticker basta para no quedarse la pregunta.
    assert answer_regime_question(db, "mercado de ASTS cómo va") is None


def test_estado_sin_mercado_no_enruta(db):
    assert answer_regime_question(db, "¿en qué estado está mi cartera?") is None


def test_cabecera_declara_la_fecha_del_snapshot(db):
    _snapshot(db)
    response = answer_regime_question(db, "¿En qué régimen de mercado estamos?")
    assert response is not None
    assert f"snapshot del {_fecha_hoy_es()}" in response.answer


def _fecha_hoy_es():
    from datetime import UTC, datetime

    from app.services.display_es import fecha_es

    return fecha_es(datetime.now(UTC).date())


def test_hmm_sin_datos_manda_sobre_probabilidades_huerfanas(db):
    today = datetime.now(UTC).date()
    _snapshot(
        db,
        metrics={
            "hmm": {"status": "sin datos", "reason": "observaciones recientes ausentes"},
        },
        probabilities={"state_0": 0.9, "state_1": 0.1},
    )
    response = answer_regime_question(db, "¿en qué régimen de mercado estamos?")
    assert response is not None
    assert "Modelo de estados (HMM)**: sin datos (observaciones recientes ausentes)" in response.answer
    assert "90,0%" not in response.answer


def test_top10_sin_datos_manda_sobre_peso_huerfano(db):
    today = datetime.now(UTC).date()
    _snapshot(
        db,
        metrics={
            "top_ten_sp500": {
                "status": "sin datos",
                "reason": "no_snapshot_in_disk",
                "weight_top_ten_pct": 34.7,
            },
        },
        probabilities={},
    )
    response = answer_regime_question(db, "¿en qué régimen de mercado estamos?")
    assert response is not None
    assert "Concentración top 10 del S&P 500**: sin datos (no_snapshot_in_disk)" in response.answer
    assert "34,7%" not in response.answer


def test_ticker_en_minuscula_no_lo_coge(db):
    from app.models import Company

    db.add(
        Company(
            ticker="ASTS",
            name="AST SpaceMobile",
            exchange="NASDAQ",
            currency="USD",
            company_type="operating",
            valuation_model="unassigned",
        )
    )
    db.commit()
    assert answer_regime_question(db, "¿cómo está el mercado para asts?") is None


def test_palabra_fiscal_hacienda_no_la_coge(db):
    for frase in (
        "mi régimen de cara a hacienda",
        "¿cómo tributa el mercado en hacienda?",
        "régimen de retenciones de hacienda",
        # «hacienda» es la única guardia: mercado + palabra de estado.
        "¿cómo está el mercado de cara a hacienda?",
    ):
        assert answer_regime_question(db, frase) is None, frase


def test_otros_mercados_oro_petroleo_sectores_no_los_coge(db):
    for frase in (
        "¿Cómo está el mercado del oro?",
        "¿Cómo está el mercado del petróleo?",
        "¿Cómo está el mercado del crudo?",
        "¿Cómo está el mercado por sectores?",
        "how is the gold market doing?",
        "how is the oil market doing?",
    ):
        assert answer_regime_question(db, frase) is None, frase


def test_otros_mercados_wti_brent_sectorial_no_los_coge(db):
    for frase in (
        "¿Cómo está el mercado del WTI?",
        "¿Cómo está el mercado del Brent?",
        "¿Cómo está el mercado sectorial?",
        "how is the brent market doing?",
    ):
        assert answer_regime_question(db, frase) is None, frase


def test_palabras_fiscales_dividendos_ahorro_no_las_coge(db):
    for frase in (
        "régimen fiscal de los dividendos",
        "régimen de dividendos de KO",
        "régimen de ahorro",
        "¿cómo está el mercado del ahorro?",
        "tax regime for dividends",
        # «dividendos» es la única guardia: mercado + palabra de estado.
        "¿cómo está el mercado de cara a los dividendos?",
        "¿cómo va el mercado de dividendos?",
    ):
        assert answer_regime_question(db, frase) is None, frase


def test_siglas_de_zona_no_son_tickers_en_ruta_ambigua(db):
    # US/EU/UK son stopwords de zona, no tickers: la ruta ambigua enruta.
    assert answer_regime_question(db, "¿cómo está el mercado US en general?") is not None
    assert answer_regime_question(db, "¿cómo va el mercado EU?") is not None


def test_riesgo_a_secas_no_enruta(db):
    # «Riesgo» sin apetito/aversión ni risk-on/off no es pregunta de régimen.
    assert answer_regime_question(db, "¿cuánto riesgo tiene el mercado?") is None


def test_apetito_aversion_riesgo_enruta(db):
    assert answer_regime_question(db, "¿hay apetito por el riesgo o aversión al riesgo?") is not None
