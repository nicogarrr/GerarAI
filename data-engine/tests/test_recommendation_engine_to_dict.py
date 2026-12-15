"""to_dict() expone el desglose de puntos y la cobertura de confianza (UX-5).

La vista de ranking (/recomendaciones) explica la confianza como «N de 10
bloques de datos» con su tope visible, y pinta la barra de puntos por bloque:
sin estos campos en el payload no hay nada que pintar. El tope es un techo
aplicable (0,6 valor justo desactualizado; 0,5 no publicable), no un recorte:
la confianza puede estar por debajo sin que el techo «muerda».
"""

from app.services import recommendation_engine as engine


def _inputs(**over):
    base = {
        "ticker": "AAPL",
        "fair_value": {
            "value": 115.0,
            "currency": "USD",
            "source": "motor",
            "rule": "dcf",
            "stale": False,
            "publishable": True,
        },
        "price": 100.0,
        "price_currency": "USD",
        "thesis_version": 3,
        "thesis_status": "published",
    }
    base.update(over)
    return engine.RecommendationInputs(**base)


def test_to_dict_expone_desglose_y_cobertura():
    out = engine.build_recommendation(_inputs()).to_dict()
    assert out["score"] == sum(out["score_components"].values())
    assert set(out["score_components"]) == {
        "valoracion",
        "tesis",
        "analistas",
        "screener",
        "catalizadores",
        "noticias",
        "insider",
        "institucional",
        "dca",
        "cartera",
    }
    assert out["confidence_blocks_total"] == 10
    # Solo valor justo, precio y tesis publicada.
    assert out["confidence_blocks_present"] == ["fair_value", "price", "thesis"]
    assert out["confidence"] == 0.3
    assert out["confidence_cap"] is None
    assert out["confidence_cap_reason"] is None


def test_to_dict_expone_tope_por_valor_justo_desactualizado():
    out = engine.build_recommendation(
        _inputs(
            ticker="MSFT",
            fair_value={
                "value": 130.0,
                "currency": "USD",
                "source": "tesis",
                "rule": "dcf",
                "stale": True,
                "publishable": True,
            },
            analyst_target_mean=140.0,
            screener_matches=["A", "B"],
            catalysts=[{"title": "X"}],
            news=[{"title": "N", "impact_direction": "positive"}],
            insider_buys=2,
            dca_level=2,
            held=True,
        )
    ).to_dict()
    assert len(out["confidence_blocks_present"]) == 10
    assert out["confidence"] == 0.6
    assert out["confidence_cap"] == 0.6
    assert out["confidence_cap_reason"] == "stale_fair_value"
    # Puntuación alta pero veredicto capado a vigilar por el valor desactualizado.
    assert out["score"] == 88
    assert out["verdict"] == "vigilar"


def test_to_dict_tope_no_publicable_manda_sobre_desactualizado():
    out = engine.build_recommendation(
        _inputs(
            ticker="TSLA",
            fair_value={
                "value": 200.0,
                "currency": "USD",
                "source": "motor",
                "rule": "dcf",
                "stale": True,
                "publishable": False,
            },
        )
    ).to_dict()
    assert out["confidence"] == 0.3  # el techo no sube la confianza, solo la limita
    assert out["confidence_cap"] == 0.5
    assert out["confidence_cap_reason"] == "not_publishable"


def test_to_dict_sin_base_tambien_lleva_desglose():
    out = engine.build_recommendation(
        engine.RecommendationInputs(ticker="ZZZ", price=10.0)
    ).to_dict()
    assert out["verdict"] == "sin_base"
    assert out["score"] is None
    assert out["confidence"] == 0.0
    assert isinstance(out["score_components"], dict)
    assert out["confidence_blocks_present"] == ["price"]
    assert out["confidence_cap"] is None


def test_to_dict_serializa_fechas_de_precio_y_tesis():
    # La vista pinta «precio a {date}»: sin serializar, siempre salía
    # «precio sin fecha de sesión declarada» aunque el motor la guardaba.
    out = engine.build_recommendation(
        _inputs(price_as_of="2026-12-12", thesis_as_of="2026-11-30")
    ).to_dict()
    assert out["price_as_of"] == "2026-12-12"
    assert out["thesis_as_of"] == "2026-11-30"


def test_to_dict_fechas_ausentes_son_null_explicito():
    out = engine.build_recommendation(
        engine.RecommendationInputs(ticker="ZZZ", price=10.0, price_as_of="")
    ).to_dict()
    assert out["price_as_of"] is None
    assert out["thesis_as_of"] is None
