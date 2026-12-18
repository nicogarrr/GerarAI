"""Severidad sin ruido y materialidad coherente bandeja/noticias.

Regresión 2026-12-18 (alertas 7,75/10): la clasificación editorial
vivía duplicada (news_relevance capaba la materialidad servida y
alert_triage repetía los regex para la severidad). Las copias se
desincronizaron: genéricas de futuros/apertura europea/premarket y
promocionales/listicles capaban a 4/2 en Noticias pero salían
críticas en la bandeja si el llamador no marcaba ``promotional``, y
formas de opinión («must-own», «case for owning», buen momento para
entrar, predicción a años vista, «analysts see upside») no capaban
en ninguna superficie. General, sin ticker concreto: opinión/
promocional nunca crítica ni alta; genérica nunca crítica ni alta;
rumor/analista como mucho alta; hecho duro adverso sigue crítico.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import TriageRow, effective_severity, is_stale_noise
from app.services.news_relevance import effective_materiality

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def _row(headline: str, **kw) -> TriageRow:
    base = dict(
        id=1, severity="critical", status="open",
        alert_type="news_potential_invalidation",
        title="Revisión necesaria: cambio de tesis",
        company_id=100, ticker="AAA", headline=headline,
        source_url="https://example.com/noticia",
        event_date=NOW - timedelta(hours=3),
        triggered_at=NOW - timedelta(hours=2),
        created_at=NOW - timedelta(hours=2),
        impact_direction="negative",
    )
    base.update(kw)
    return TriageRow(**base)


def test_generica_de_mercado_nunca_critica_ni_alta_como_en_noticias():
    for headline in [
        "Dow futures fall ahead of the open",
        "European stocks open higher as banks gain",
        "Ibex 35 abre al alza con la banca en verde",
        "La bolsa española cierra en rojo",
        "Premarket movers: Nvidia, Tesla and Apple",
        "Market snapshot: stocks mixed at midday",
        # «Earnings season» es calendario: no rescata la genérica.
        "Earnings season kicks off as Dow futures fall",
    ]:
        assert effective_materiality(9, headline=headline) <= 4, headline
        assert effective_severity(_row(headline), NOW) == "medium", headline


def test_promocional_y_listicle_baja_como_su_materialidad_2():
    for headline in [
        "Dividend stocks to buy and hold forever",
        "Top analyst picks for December",
        "Sponsored content: a small-cap with big upside",
        "This millionaire-maker stock could retire you early",
        "Stocks to buy and watch this week",
        "¿Comprar, vender o mantener Telefónica?",
        "Nvidia stock price prediction for 2027",
    ]:
        assert effective_materiality(9, headline=headline) <= 2, headline
        # Sin flag promotional del llamador: el triaje clasifica solo.
        row = _row(headline)
        assert effective_severity(row, NOW) == "low", headline
        # Y es ruido editorial: fuera del conteo abierto.
        row.effective_severity = "low"
        assert is_stale_noise(row, NOW), headline


def test_opinion_sin_hecho_nunca_critica_ni_alta_en_ninguna_superficie():
    for headline in [
        "Why Nvidia is a must-own stock",
        "The case for owning Nvidia",
        "Telefónica: ¿es buen momento para entrar?",
        "Forecast: where will Nvidia stock be in 5 years?",
    ]:
        assert effective_materiality(9, headline=headline) <= 2, headline
        assert effective_severity(_row(headline), NOW) == "low", headline


def test_veredicto_de_analista_como_mucho_alta_y_materialidad_6():
    headline = "Analysts see 40% upside in Nvidia stock"
    assert effective_materiality(9, headline=headline) <= 6
    assert effective_severity(_row(headline), NOW) == "high"


def test_hecho_duro_adverso_sigue_critico_y_filing_corroborara():
    for headline in [
        "Nvidia cuts guidance and warns on profit",
        "Santander presenta resultados y recorta previsiones",
        "Bank of America files 8-K disclosing CFO resignation",
    ]:
        assert effective_materiality(9, headline=headline) == 9, headline
        assert effective_severity(_row(headline), NOW) == "critical", headline
    # Filing enlazado exime del género, como en Noticias (fuente primaria).
    assert effective_severity(
        _row("Opinion: Nvidia is overvalued", event_form="8-K"), NOW,
    ) == "critical"
