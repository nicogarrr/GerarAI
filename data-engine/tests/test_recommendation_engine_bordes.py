"""Motor de recomendaciones: bordes de cada umbral y honestidad.

Cada caso fija las entradas a mano y prueba justo en el umbral y a un paso de él, para
que un cambio de ``>=`` a ``>``, de 0,15 a 0,16 o de 50 a 51 rompa un test. No hay red
ni base de datos: ``build_recommendation`` es una función pura.
"""

import pytest

from app.services import recommendation_engine as engine
from app.services.recommendation_engine import (
    RecommendationInputs,
    build_recommendation,
)


def _fv(value, **kw):
    base = {"value": value, "currency": "EUR", "source": "tesis", "rule": "tesis_vigente",
            "stale": False, "publishable": True}
    base.update(kw)
    return base


def _score(**kw):
    """Puntuación con fair_value=100 y precio=100 (upside 0 -> 9 puntos de valoración)."""
    kw.setdefault("fair_value", _fv(100.0))
    kw.setdefault("price", 100.0)
    kw.setdefault("price_currency", "EUR")
    return build_recommendation(RecommendationInputs(ticker="ACME", **kw))


BASE = 9  # valoración con upside 0 (curva continua rec-v2)


# ------------------------------------------------------------- valoración


@pytest.mark.parametrize(
    ("fair", "points"),
    [
        (200.0, 35),  # upside +100 %: único máximo
        (266.0, 0),  # +166 % extremo: no se publica ni puntúa valoración
        (200.01, 0),  # justo por encima de +100 %: extremo
        (150.0, 30), (130.0, 26), (129.99, 26),  # sin salto al cruzar el 30 %
        (115.0, 20), (114.99, 20),  # 0,15
        (105.0, 13), (104.99, 13),  # 0,05: sin salto de 8 a 18
        (100.0, 9),
        (95.0, 6), (85.0, 2), (70.0, 0),  # -0,05 / -0,15 / -0,30
    ],
)
def test_valuation_points_at_each_edge(fair, points):
    assert _score(fair_value=_fv(fair)).score == points


@pytest.mark.parametrize("price", [0.0, -5.0])
def test_non_positive_price_gives_no_upside_and_no_points(price):
    rec = _score(price=price)
    assert rec.upside_pct is None
    assert rec.score == 0
    assert not any("Potencial" in w for w in rec.why)


@pytest.mark.parametrize("price", [0.0, -100.0])
def test_non_positive_price_never_scores_the_analyst_target(price):
    rec = _score(price=price, analyst_target_mean=200.0)
    assert rec.score == 0
    assert any("Objetivo medio" in w for w in rec.why)  # se cita, pero no puntúa


# ---------------------------------------------------------------- analistas


@pytest.mark.parametrize(
    ("target", "points"),
    [(130.0, 10), (115.0, 8), (114.99, 8), (105.0, 5), (104.99, 5), (100.0, 2), (99.99, 0), (50.0, 0)],
)
def test_analyst_target_points_at_each_edge(target, points):
    assert _score(analyst_target_mean=target).score == BASE + points


@pytest.mark.parametrize("text", ["sell", "Sell", "vender", "venta", "reduce", "reducir",
                                  "underperform", "underweight", "infraponderar", "Strong Sell"])
def test_negative_analyst_recommendation_does_not_score(text):
    rec = _score(analyst_recommendation=text)
    assert rec.score == BASE
    assert any("venta o reducción" in r for r in rec.risks)


@pytest.mark.parametrize("text", ["comprar", "buy", "hold", "mantener"])
def test_other_analyst_recommendations_score_five(text):
    rec = _score(analyst_recommendation=text)
    assert rec.score == BASE + 5
    assert not any("venta o reducción" in r for r in rec.risks)


def test_a_target_below_the_price_scores_zero_even_with_a_buy_label():
    assert _score(analyst_target_mean=90.0, analyst_recommendation="buy").score == BASE


# ----------------------------------------------------------------- noticias


def _n(direction):
    return {"title": "x", "source": "prensa", "impact_direction": direction}


@pytest.mark.parametrize("direction", ["negative", "negativa", "negativo", "NEGATIVE"])
def test_only_negative_news_does_not_score_and_is_a_risk(direction):
    rec = _score(news=[_n(direction), _n(direction)])
    assert rec.score == BASE
    assert any("1 noticia(s) de impacto negativo" in r for r in rec.risks)  # duplicada: cuenta una


@pytest.mark.parametrize("direction", ["positive", "positiva", "positivo"])
def test_positive_news_scores_five_even_with_negative_ones(direction):
    assert _score(news=[_n("negative"), _n(direction)]).score == BASE + 5


@pytest.mark.parametrize("direction", ["neutral", "", "mixed"])
def test_neutral_or_unsigned_news_scores_two(direction):
    assert _score(news=[_n(direction)]).score == BASE + 2
    assert _score(news=[_n("negative"), _n(direction)]).score == BASE + 2


def test_no_news_scores_zero():
    assert _score(news=[]).score == BASE


# ------------------------------------------------------------------ insider


@pytest.mark.parametrize(
    ("buys", "sells", "points"),
    [(1, 0, 5), (3, 2, 5), (2, 2, 0), (0, 0, 0), (1, 3, 0), (None, 2, 0), (2, None, 5), (None, None, 0), (0, None, 0), (None, 0, 0)],
)
def test_insider_points(buys, sells, points):
    assert _score(insider_buys=buys, insider_sells=sells).score == BASE + points


def test_insider_sells_over_buys_is_a_risk_but_equal_is_not():
    assert any("ventas de insiders superan" in r for r in _score(insider_buys=1, insider_sells=2).risks)
    assert not any("ventas de insiders superan" in r for r in _score(insider_buys=2, insider_sells=2).risks)


# ------------------------------------------- screener, catalizadores y resto


@pytest.mark.parametrize(("n", "points"), [(0, 0), (1, 4), (2, 7), (3, 9), (4, 10), (6, 10)])
def test_screener_and_catalyst_points_desaturate(n, points):
    assert _score(screener_matches=[f"s{i}" for i in range(n)]).score == BASE + points
    cats = [{"title": f"c{i}", "date": "2027-01-01"} for i in range(n)]
    assert _score(catalysts=cats).score == BASE + points


@pytest.mark.parametrize(("level", "points"), [(None, 0), (4, 5), (3, 5), (2, 3), (1, 1), (0, 0), (-1, 0)])
def test_dca_points(level, points):
    rec = _score(dca_level=level)
    assert rec.score == BASE + points
    assert any("zona de recorte" in r for r in rec.risks) is (level is not None and level < 1)


@pytest.mark.parametrize(("buying", "points"), [(True, 5), (False, 0), (None, 0)])
def test_institutional_points(buying, points):
    assert _score(institutional_buying=buying).score == BASE + points


@pytest.mark.parametrize(
    ("held", "weight", "points", "risk"),
    [(True, None, 5, False), (True, 10.0, 5, False), (True, 10.01, 2, True), (True, 25.0, 2, True),
     (False, 50.0, 0, False), (None, 50.0, 0, False)],
)
def test_portfolio_weight_edge_at_ten_percent(held, weight, points, risk):
    rec = _score(held=held, portfolio_weight_pct=weight)
    assert rec.score == BASE + points
    assert any("supera el 10%" in r for r in rec.risks) is risk


# ----------------------------------------------------------- tesis y estado


def test_published_thesis_scores_ten_and_is_called_published():
    rec = _score(thesis_version=3, thesis_status="published", thesis_as_of="2026-11-01")
    assert rec.score == BASE + 10
    assert "Tesis publicada v3, actualizada 2026-11-01" in rec.why
    assert "SIN_DATOS: tesis publicada" not in rec.missing_data


@pytest.mark.parametrize(
    ("status", "label"),
    [("draft", "borrador"), ("archived", "archivada"), ("en_revision", "en_revision"), (None, "SIN_DATOS")],
)
def test_a_non_published_thesis_is_never_called_published(status, label):
    rec = _score(thesis_version=2, thesis_status=status)
    assert rec.score == BASE  # no suma
    assert f"Tesis (estado: {label}) v2" in rec.why
    assert not any("Tesis publicada" in w for w in rec.why)
    assert "SIN_DATOS: tesis publicada" in rec.missing_data  # no cuenta como bloque presente
    assert any(s.kind == "tesis" for s in rec.sources)  # el dato existe y se cita con su estado


def test_thesis_label_in_english():
    pub = _score(thesis_version=3, thesis_status="published", language="en")
    assert "Published thesis v3" in pub.why
    draft = _score(thesis_version=3, thesis_status="draft", language="en")
    assert "Thesis (status: draft) v3" in draft.why
    assert not any("Published" in w for w in draft.why)


# ---------------------------------------------------------------- confianza


def _blocks(n):
    """Entradas con exactamente n bloques presentes (fair_value y price siempre)."""
    extra = {
        3: {"screener_matches": ["s"]},
        4: {"catalysts": [{"title": "c", "date": "2027-01-15"}]},  # sin fecha no completa el bloque
        5: {"news": [_n("neutral")]},
        6: {"dca_level": 3},
        7: {"held": False},
        8: {"insider_buys": 1},
        9: {"analyst_recommendation": "buy"},
        10: {"thesis_version": 1, "thesis_status": "published"},
    }
    kw = {}
    for k in range(3, n + 1):
        kw.update(extra[k])
    return kw


@pytest.mark.parametrize("n", range(2, 11))
def test_confidence_is_the_fraction_of_blocks(n):
    assert _score(**_blocks(n)).confidence == round(n / 10, 2)


def test_stale_caps_confidence_at_exactly_point_six():
    stale = _fv(100.0, stale=True)
    assert _score(fair_value=stale, **_blocks(10)).confidence == 0.6
    assert _score(fair_value=stale, **_blocks(7)).confidence == 0.6
    assert _score(fair_value=stale, **_blocks(6)).confidence == 0.6
    assert _score(fair_value=stale, **_blocks(5)).confidence == 0.5  # ya por debajo: no sube


def test_not_publishable_caps_confidence_at_exactly_point_five():
    np_ = _fv(100.0, publishable=False)
    assert _score(fair_value=np_, **_blocks(10)).confidence == 0.5
    assert _score(fair_value=np_, **_blocks(6)).confidence == 0.5
    assert _score(fair_value=np_, **_blocks(4)).confidence == 0.4
    both = _fv(100.0, stale=True, publishable=False)
    assert _score(fair_value=both, **_blocks(10)).confidence == 0.5


# ----------------------------------------------------------------- veredicto


def _with_score(monkeypatch, score):
    monkeypatch.setattr(engine, "_score_components", lambda inp: {"x": score})


def _study_inputs(blocks=5, fair=115.0, **fv):
    return dict(fair_value=_fv(fair, **fv), **_blocks(blocks))


@pytest.mark.parametrize(
    ("score", "verdict"),
    [(100, "estudiar"), (50, "estudiar"), (49, "vigilar"), (40, "vigilar"), (39, "no_prioritaria"), (0, "no_prioritaria")],
)
def test_verdict_thresholds_on_score(monkeypatch, score, verdict):
    _with_score(monkeypatch, score)
    assert _score(**_study_inputs()).verdict == verdict


def test_score_is_clamped_to_zero_and_one_hundred(monkeypatch):
    _with_score(monkeypatch, 150)
    assert _score(**_study_inputs()).score == 100
    _with_score(monkeypatch, -5)
    assert _score(**_study_inputs()).score == 0


def test_study_needs_confidence_of_half(monkeypatch):
    _with_score(monkeypatch, 90)
    assert _score(**_study_inputs(blocks=5)).confidence == 0.5
    assert _score(**_study_inputs(blocks=5)).verdict == "estudiar"
    assert _score(**_study_inputs(blocks=4)).confidence == 0.4
    assert _score(**_study_inputs(blocks=4)).verdict == "vigilar"


def test_study_needs_upside_of_fifteen_percent(monkeypatch):
    _with_score(monkeypatch, 90)
    assert _score(**_study_inputs(fair=115.0)).verdict == "estudiar"
    assert _score(**_study_inputs(fair=114.99)).verdict == "vigilar"


def test_no_upside_means_no_study(monkeypatch):
    _with_score(monkeypatch, 90)
    rec = _score(**_study_inputs(), price=0.0)
    assert rec.upside_pct is None
    assert rec.verdict == "vigilar"


@pytest.mark.parametrize("flags", [{"stale": True}, {"publishable": False}, {"stale": True, "publishable": False}])
def test_stale_or_unpublishable_fair_value_caps_at_watch_with_notice(monkeypatch, flags):
    _with_score(monkeypatch, 95)
    capped = _score(**_study_inputs(blocks=10, **flags))
    assert capped.verdict == "vigilar"
    assert capped.score == 95
    # Motivo llano del primer bloqueo, no un aviso genérico con tres causas.
    assert "no llega a «estudiar» porque" in capped.what
    assert capped.study_blockers[0] in ("not_publishable", "stale")
    ok = _score(**_study_inputs(blocks=10))
    assert ok.verdict == "estudiar"
    assert ok.study_blockers == [] and ok.study_blocker_reason is None


def test_the_blocker_reason_is_in_english_and_always_plain(monkeypatch):
    _with_score(monkeypatch, 95)
    rec = _score(**_study_inputs(blocks=10, stale=True), language="en")
    assert rec.verdict == "vigilar" and "does not reach 'study' because its valuation is stale" in rec.what
    _with_score(monkeypatch, 49)
    rec = _score(**_study_inputs(blocks=10, stale=True))
    # Aunque la puntuación ya no diera «estudiar», el primer bloqueo se nombra.
    assert rec.verdict == "vigilar" and "desactualizada" in rec.what


def test_a_real_full_case_with_stale_fair_value_is_watch_not_study():
    full = {
        "fair_value": _fv(130.0, stale=True, thesis_version=3),
        "price": 100.0, "price_currency": "EUR",
        "thesis_version": 3, "thesis_status": "published",
        "analyst_target_mean": 125.0, "analyst_recommendation": "comprar",
        "screener_matches": ["a", "b"], "catalysts": [{"title": "r", "date": "2027-01-15"}, {"title": "s", "date": "2027-02-15"}],
        "news": [_n("positive")], "insider_buys": 3, "insider_sells": 0,
        "institutional_buying": True, "dca_level": 3, "held": False,
    }
    rec = build_recommendation(RecommendationInputs(ticker="ACME", **full))
    assert rec.score is not None and rec.score_components["valoracion"] == 0  # stale: puerta cerrada
    assert rec.verdict == "vigilar"


# --------------------------------------------- guard de honestidad (conducta)


def test_every_verdict_carries_the_disclaimer_in_the_serialised_payload():
    cases = [
        RecommendationInputs(ticker="A"),  # sin_base
        RecommendationInputs(ticker="B", fair_value=_fv(100.0), price=100.0),
        RecommendationInputs(ticker="C", fair_value=_fv(100.0), price=100.0, language="en"),
    ]
    verdicts = set()
    for inp in cases:
        d = build_recommendation(inp).to_dict()
        verdicts.add(d["verdict"])
        assert "Not financial advice" in d["disclaimer"]
    assert "sin_base" in verdicts and len(verdicts) >= 2


def test_the_recommendations_api_only_reads():
    """Conducta, no texto: ninguna ruta admite métodos de escritura (aunque el código
    diga «border», «reorder» o «order» en un comentario)."""
    from app.api.routes.recommendations import router

    assert router.routes
    for route in router.routes:
        assert set(route.methods) <= {"GET", "HEAD"}, (route.path, route.methods)
        assert not {"POST", "PUT", "PATCH", "DELETE"} & set(route.methods)


# ---------------------- la puntuación de valoración no se esconde tras el tope


def test_missing_or_very_negative_upside_adds_nothing_to_other_points():
    # Con otro bloque que suma 4 (1 screen, curva desaturada), el total es
    # exactamente 4: la valoración aporta 0, no -1. (Esperaba 5, resto de
    # la curva anterior: test roto en main, corregido en rec-v3.)
    assert _score(price=0.0, screener_matches=["s"]).score == 4
    # -30 % o peor: la curva continua llega a 0 puntos de valoración.
    assert _score(fair_value=_fv(70.0), screener_matches=["s"]).score == 4
    assert _score(fair_value=_fv(50.0), screener_matches=["s"]).score == 4
    assert _score(fair_value=_fv(80.0), screener_matches=["s"]).score == 5
    assert _score(fair_value=_fv(84.99), screener_matches=["s"]).score == 6  # curva: -15 % ≈ 2 + screen 4


def test_a_tiny_positive_price_still_scores_the_analyst_target():
    rec = _score(price=0.5, fair_value=_fv(0.5), analyst_target_mean=1.0)
    assert rec.score == BASE + 10


# ------------------------------------------- bloques presentes y textos de fuente


@pytest.mark.parametrize(
    "kw",
    [{"insider_buys": 1}, {"insider_sells": 1}, {"institutional_buying": False},
     {"institutional_buying": True}],
)
def test_the_insider_13f_block_is_present_with_any_one_of_its_three_data(kw):
    rec = _score(**kw)
    assert rec.confidence == 0.3
    assert "SIN_DATOS: insider / 13F" not in rec.missing_data
    assert "SIN_DATOS: insider / 13F" in _score().missing_data


def test_a_fair_value_without_the_publishable_key_is_not_publishable():
    # Regla única fail-closed: sin clave (lectura antigua/cacheada) no hay
    # potencial ni puntos, igual que en ranking y en el margen de la ficha.
    fv = {"value": 266.0, "currency": "EUR", "stale": False}
    rec = _score(fair_value=fv)
    assert rec.fair_value["publishable"] is False
    assert rec.upside_pct is None
    assert rec.score_components["valoracion"] == 0
    assert any("no es publicable" in r for r in rec.risks)
    assert not any("Potencial frente al valor justo" in w for w in rec.why)


@pytest.mark.parametrize("flag", [None, "true", 1, 0, False])
def test_only_the_boolean_true_is_publishable(flag):
    rec = _score(fair_value=_fv(266.0, publishable=flag))
    assert rec.fair_value["publishable"] is False
    assert rec.upside_pct is None
    assert rec.score_components["valoracion"] == 0


def test_stale_publishable_value_scores_no_valuation_either():
    # La misma puerta que oculta el margen en la ficha (publishable+stale):
    # ni potencial ni puntos de una cifra desactualizada.
    rec = _score(fair_value=_fv(266.0, stale=True))
    assert rec.upside_pct is None
    assert rec.score_components["valoracion"] == 0
    assert rec.confidence_cap_reason == "stale_fair_value"


def test_source_labels_name_what_is_missing_instead_of_inventing_it():
    rec = _score(fair_value={"value": 100.0}, price_source=None)
    assert "Valor justo 100.0  (fuente: SIN_DATOS, regla: SIN_DATOS, sin fecha declarada)" in rec.why
    assert "Precio 100.0 EUR (fuente: SIN_DATOS, sin fecha de sesión declarada)" in rec.why
    en = _score(fair_value={"value": 100.0}, price_source=None, language="en")
    assert "Fair value 100.0  (source: NO_DATA, rule: NO_DATA, no declared date)" in en.why
    assert "Price 100.0 EUR (source: NO_DATA, no declared session date)" in en.why
    full = _score(price_source="cache", price_as_of="2026-12-01")
    assert "Valor justo 100.0 EUR (fuente: tesis, regla: tesis_vigente, sin fecha declarada)" in full.why
    assert "Precio 100.0 EUR (fuente: cache, a 2026-12-01)" in full.why


def test_the_price_above_fair_value_risk_needs_a_strictly_negative_upside():
    msg = "El precio está por encima del valor justo"
    assert not any(msg in r for r in _score(fair_value=_fv(100.0)).risks)  # upside 0
    assert not any(msg in r for r in _score(fair_value=_fv(130.0)).risks)
    assert any(msg in r for r in _score(fair_value=_fv(99.99)).risks)
    en = _score(fair_value=_fv(99.99), language="en")
    assert any("The price is above fair value" in r for r in en.risks)


def test_screener_and_catalyst_texts_in_both_languages():
    es = _score(screener_matches=["Calidad"], catalysts=[{"title": "Resultados", "date": "2027-01-15"}])
    assert "Casa el screen guardado «Calidad»." in es.why
    assert "Catalizador próximo: Resultados (2027-01-15)." in es.why
    assert any(s.detail == "El ticker casa el screen guardado «Calidad»." for s in es.sources)
    en = _score(screener_matches=["Calidad"], catalysts=[{"title": "Earnings", "date": "2027-01-15"}],
                language="en")
    assert "Matches the saved screen “Calidad”." in en.why
    assert "Upcoming catalyst: Earnings (2027-01-15)." in en.why
    assert any(s.detail == "The ticker matches the saved screen “Calidad”." for s in en.sources)


def test_catalyst_label_falls_back_from_title_to_type_to_a_generic_word():
    # Sin fecha no es «próximo»: no se cita como catalizador futuro.
    only_type = _score(catalysts=[{"type": "earnings", "date": "2027-01-15"}])
    assert "Catalizador próximo: Resultados (2027-01-15)." in only_type.why
    nothing = _score(catalysts=[{}])
    assert not any("Catalizador próximo" in w for w in nothing.why)
    assert any("no cuentan como próximos" in r for r in nothing.risks)
    both = _score(catalysts=[{"title": "T", "type": "earnings", "date": "2027-02-01"}])
    assert "Catalizador próximo: T (2027-02-01)." in both.why


# ------------------------------------------------ textos de cada bloque (es/en)


def test_news_alert_insider_and_13f_texts_es():
    rec = _score(
        news=[
            {"title": "Sube", "source": "prensa", "url": "https://x.example/n", "impact_direction": "positive"},
            {"summary": "Solo resumen"},
            {"source": "sin título"},
        ],
        entry_alerts=["Precio bajo el nivel 1"],
        insider_buys=None, insider_sells=2,
        institutional_note="Dos gestores 13F aumentaron posición.",
    )
    assert "Noticia (sin fecha declarada): Sube." in rec.why
    assert "Noticia (sin fecha declarada): Solo resumen." in rec.why
    assert sum(w.startswith("Noticia") for w in rec.why) == 2  # sin título no se cita
    n = [s for s in rec.sources if s.kind == "noticia"]
    assert (n[0].label, n[0].url) == ("prensa", "https://x.example/n")
    assert (n[1].label, n[1].url) == ("NewsEvent", None)
    assert "Alerta: Precio bajo el nivel 1." in rec.why
    assert "Insiders (Form 4): 0 compras, 2 ventas (sin periodo declarado)." in rec.why
    assert "Las ventas de insiders superan a las compras (sin periodo declarado)." in rec.risks
    assert "Dos gestores 13F aumentaron posición." in rec.why


def test_news_alert_insider_and_13f_texts_en():
    rec = _score(
        news=[{"title": "Up", "impact_direction": "negative"}],
        entry_alerts=["Below level 1"],
        insider_buys=1, insider_sells=None,
        language="en",
    )
    assert "News (no declared date): Up." in rec.why and "Alert: Below level 1." in rec.why
    assert "Insiders (Form 4): 1 buys, 0 sells (no declared period)." in rec.why
    assert "There are 1 negative-impact news item(s) in the consulted data." in rec.risks
    sell = _score(insider_buys=0, insider_sells=1, language="en")
    assert "Insider sells outweigh buys (no declared period)." in sell.risks
    rec_en = _score(analyst_recommendation="sell", language="en")
    assert "The analyst recommendation is to sell or reduce." in rec_en.risks


def test_dca_texts_in_both_languages():
    es = _score(dca_level=0, dca_status="confirmed", dca_source="persistido")
    assert "Nivel DCA 0 (confirmed), fuente: persistido" in es.why
    assert "El motor DCA está en zona de recorte para este ticker." in es.risks
    en = _score(dca_level=2, dca_status="confirmed", dca_source="stored", language="en")
    assert "DCA level 2 (confirmed), source: stored" in en.why
    assert not any("trim zone" in r for r in en.risks)
    bare = _score(dca_level=3)
    assert "Nivel DCA 3" in bare.why
    trim = _score(dca_level=0, language="en")
    assert "The DCA engine is in trim zone for this ticker." in trim.risks


def test_portfolio_texts_in_both_languages():
    assert "En cartera con un peso del 12.5% sobre la renta variable, sin caja." in _score(held=True, portfolio_weight_pct=12.5).why
    assert "En cartera." in _score(held=True).why
    assert "No está en cartera." in _score(held=False).why
    assert not any("cartera" in w.lower() for w in _score(held=None).why)
    en = _score(held=True, portfolio_weight_pct=12.5, language="en")
    assert "In portfolio with a 12.5% weight of equities, excluding cash." in en.why
    assert "The portfolio weight already exceeds 10%: adding more would concentrate risk." in en.risks
    assert "Not in the portfolio." in _score(held=False, language="en").why
    assert "En cartera con un peso del 12.5% sobre la renta variable, sin caja" in [s.detail for s in _score(held=True, portfolio_weight_pct=12.5).sources if s.kind == "cartera"]


def test_rag_citations_are_listed_only_with_their_detail():
    from app.services.recommendation_engine import SourceCitation

    cites = [SourceCitation(kind="rag", label="a.pdf", detail="pág. 2"),
             SourceCitation(kind="rag", label="b.pdf")]
    es = _score(rag_sources=cites)
    assert "Fuente documental: pág. 2." in es.why
    assert sum(w.startswith("Fuente documental") for w in es.why) == 1
    assert [s.label for s in es.sources if s.kind == "rag"] == ["a.pdf", "b.pdf"]
    assert "Document source: pág. 2." in _score(rag_sources=cites, language="en").why


def test_invalidators_come_from_the_rules_or_say_there_are_none():
    from app.services.thesis_invalidation_rules import describe_rule

    rule = {"metric": "revenue_growth", "threshold": 0.05}
    assert _score(invalidation_rules=[rule]).invalidators == [describe_rule(rule)]
    assert _score(invalidation_rules=["no-dict"]).invalidators[0].startswith("Sin reglas de invalidación")
    none_es = _score(invalidation_rules=[])
    assert none_es.invalidators[1] == "Que el precio supere el valor justo de forma sostenida."
    none_en = _score(invalidation_rules=[], language="en")
    assert none_en.invalidators[0].startswith("No invalidation rules registered")
    assert none_en.invalidators[1] == "The price sustainably exceeding fair value."
    # sin valor justo, no se añade la segunda línea
    nofv = build_recommendation(RecommendationInputs(ticker="A"))
    assert len(nofv.invalidators) == 1


def test_invalidators_fall_back_to_raw_rules_when_the_service_fails(monkeypatch):
    from app.services import thesis_invalidation_rules as svc

    def boom(rule):
        raise RuntimeError("fuera")

    monkeypatch.setattr(svc, "describe_rule", boom)
    rec = _score(invalidation_rules=[{"description": "Caída de márgenes"}, {"x": 1}, "texto"])
    assert rec.invalidators == ["Caída de márgenes", str({"x": 1})]


def test_no_specific_risk_says_so_and_english_too():
    es = _score(fair_value=_fv(130.0))
    assert es.risks == ["Sin riesgos específicos registrados en los datos consultados: la ausencia de riesgo visible no es ausencia de riesgo."]
    en = _score(fair_value=_fv(130.0), language="en")
    assert en.risks == ["No specific risks recorded in the consulted data: no visible risk is not the absence of risk."]


def test_stale_and_unpublishable_risks_in_english():
    en = _score(fair_value=_fv(100.0, stale=True, publishable=False), language="en")
    assert "The fair value comes from a stale thesis: it may not reflect current data." in en.risks
    assert any(r.startswith("The fair value is not publishable (indicative): do not read it as a price target. Reason:")
               or "No reason declared" in r for r in en.risks)


def test_insider_none_counts_as_zero_in_text_and_risk():
    assert "Insiders (Form 4): 3 compras, 0 ventas (sin periodo declarado)." in _score(insider_buys=3, insider_sells=None).why
    assert "Insiders (Form 4): 0 compras, 3 ventas (sin periodo declarado)." in _score(insider_buys=None, insider_sells=3).why
    assert "Insiders (Form 4): 3 buys, 0 sells (no declared period)." in _score(insider_buys=3, insider_sells=None, language="en").why
    assert "Insiders (Form 4): 0 buys, 3 sells (no declared period)." in _score(insider_buys=None, insider_sells=3, language="en").why
    risk = "Las ventas de insiders superan a las compras (sin periodo declarado)."
    assert risk in _score(insider_buys=None, insider_sells=1).risks
    assert risk not in _score(insider_buys=1, insider_sells=None).risks
    assert risk not in _score(insider_buys=None, insider_sells=None, institutional_note="x").risks
    assert risk not in _score(insider_buys=2, insider_sells=2).risks


def test_insider_risk_with_zero_and_missing_counts():
    risk = "Las ventas de insiders superan a las compras (sin periodo declarado)."
    assert risk not in _score(insider_buys=0, insider_sells=None).risks
    assert risk not in _score(insider_buys=None, insider_sells=0).risks
    assert risk in _score(insider_buys=0, insider_sells=1).risks


def test_what_texts_for_each_verdict_in_both_languages(monkeypatch):
    # Calidad y completitud separadas y primer bloqueo en llano, sin
    # «confianza» a secas (era cobertura, no probabilidad).
    es = _score(**_study_inputs(), language="es")
    assert es.score == 30 and es.verdict == "no_prioritaria"
    assert "calidad de señal" in es.what and "completitud 50/100" in es.what
    assert "no llega a «estudiar» porque su puntuación es 30/100" in es.what
    en = _score(**_study_inputs(), language="en")
    assert "signal quality" in en.what and "completeness 50/100" in en.what
    assert "does not reach 'study' because its score is 30/100" in en.what
    assert "completitud 20/100" in _score().what
    assert "completeness 20/100" in _score(language="en").what
    _with_score(monkeypatch, 95)
    assert _score(**_study_inputs(blocks=10)).what.startswith(
        "Estudiar ACME en profundidad: potencial del 15.0% frente al valor justo, puntuación 95/100"
    )
    assert _score(**_study_inputs(blocks=10), language="en").what.startswith(
        "Study ACME in depth: 15.0% upside vs fair value, score 95/100"
    )


# ------------------------------------------------- banda de plausibilidad

def test_out_of_band_fair_value_scores_no_valuation_points():
    # A21/A22: PRM valor 322,04 frente a cierre 12 (26,8x) daba upside
    # 2.583 % y los 35 puntos de valoracion; #8180 corto los niveles pero
    # no la recomendacion. Fuera de banda 0,2x-5x: 0 puntos y aviso.
    rec = _score(fair_value=_fv(322.04), price=12.0)
    assert rec.score_components["valoracion"] == 0
    assert rec.fair_value["plausible"] is False
    assert any("banda de plausibilidad" in r for r in rec.risks)
    assert rec.upside_pct is None
    assert not any("Potencial" in w for w in rec.why)


def test_out_of_band_fair_value_never_reaches_estudiar():
    rec = _score(
        fair_value=_fv(322.04), price=12.0,
        thesis_version=3, thesis_status="published",
        analyst_target_mean=15.0, analyst_count=4,
        screener_matches=["a", "b"], catalysts=[{"title": "x"}, {"title": "y"}],
        news=[{"title": "n", "impact_direction": "positive"}],
        insider_buys=3, insider_sells=0, institutional_buying=True,
        dca_level=4, held=True, portfolio_weight_pct=5.0,
    )
    assert rec.verdict != "estudiar"
    assert rec.confidence <= 0.5


def test_band_edges_still_score():
    # 5x y 0,2x exactos estan dentro de banda (bordes incluidos).
    assert _score(fair_value=_fv(500.0)).score_components["valoracion"] == 25  # +400 %: curva a la baja
    rec = _score(fair_value=_fv(20.0))
    assert rec.fair_value["plausible"] is True


def test_extreme_upside_is_not_published_scored_or_study():
    # +165 % con valor publicable/vigente: ni % exacto, ni puntos, ni
    # «estudiar», con el motivo en llano y la confianza topada.
    rec = _score(
        fair_value=_fv(265.0),
        thesis_version=3, thesis_status="published",
        screener_matches=["a", "b", "c", "d"],
        news=[_n("positive")], insider_buys=2, insider_sells=0,
        dca_level=3, held=True, portfolio_weight_pct=5.0,
    )
    assert rec.upside_pct is None
    assert rec.score_components["valoracion"] == 0
    assert rec.verdict != "estudiar"
    assert rec.study_blockers[0] == "extreme_upside"
    assert rec.confidence_cap == 0.5
    assert rec.confidence_cap_reason == "extreme_upside"
    assert "165" not in rec.what
    assert not any("165" in w for w in rec.why)
    assert any("más del +100 %" in r for r in rec.risks)
    assert rec.to_dict()["margin_of_safety"] is None


def test_upside_at_exactly_100_percent_is_still_publishable():
    rec = _score(fair_value=_fv(200.0))
    assert rec.upside_pct == 1.0
    assert rec.score_components["valoracion"] == 35
