"""Entidad y severidad (re-test 2026-12-19, móvil+escritorio).

BN mostraba baloncesto/topónimo Brookfield, vendedores, policía y
noticias de Danone/Mars, y marcaba material la filial cotizada
(BEP) y las preferentes de la filial (BPY). Una opinión RKLB del
10-dic salía «crítica» por encima del cierre confirmado de una
adquisición del 18-dic («alta»). Reglas generales, sin mapa por
ticker: el token compartido con el lugar o con otro valor del grupo
no cita a la matriz sin mención de matriz/ticker propio; el resumen
protagonista exige mención corporativa; opinión (veredicto o
plataforma de opinión sin hecho duro) nunca crítica/alta; crítica
solo con hecho material confirmado en el titular o filing.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.services.alert_triage import TriageRow, effective_severity
from app.services.news_relevance import (
    company_is_central,
    company_is_relevant,
    effective_materiality,
    headline_cites_company,
    headline_other_listed_entity_only,
    headline_place_only,
    opinion_list_rumor_reason,
)
from app.services.ticker_news_lane import company_mentioned

BN = ("BN", "Brookfield Corporation")
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def _row(headline: str, **kw) -> TriageRow:
    base = dict(
        id=1, severity="critical", status="open",
        alert_type="news_potential_invalidation",
        title="Revisión necesaria: cambio de tesis",
        company_id=100, ticker="RKLB", headline=headline,
        source_url="https://example.com/noticia",
        event_date=NOW - timedelta(hours=3),
        triggered_at=NOW - timedelta(hours=2),
        created_at=NOW - timedelta(hours=2),
        impact_direction="negative",
    )
    base.update(kw)
    return TriageRow(**base)


def test_toponimo_deporte_vendedores_policia_no_citan_a_la_matriz():
    for headline in (
        "Brookfield boys basketball beats rival in overtime",
        "Brookfield girls varsity basketball wins regional title",
        "Brookfield men's basketball team opens season with a win",
        "Vendors sought for Brookfield festival this summer",
        "Brookfield vendors line up for the farmers market",
        "Police seek suspect in Brookfield robbery",
        "Brookfield robbery suspect arrested after chase",
        "Brookfield craft fair draws crowds downtown",
    ):
        assert headline_place_only(*BN, headline), headline
        assert not headline_cites_company(*BN, headline), headline
        assert not company_is_relevant(
            *BN, headline=headline,
            summary=f"{headline}. Brookfield. Brookfield. Brookfield.",
        ), headline
        assert not company_mentioned(
            SimpleNamespace(ticker=BN[0], name=BN[1]),
            headline, lambda *_args: 0,
        ), headline
    # La matriz y su marca con hecho siguen citando.
    for headline in (
        "Brookfield Corporation raises dividend",
        "Brookfield earnings beat estimates as guidance raised",
        "Brookfield Asset Management closes $5B fund",
        "BN shares rise after Brookfield earnings",
    ):
        assert headline_cites_company(*BN, headline), headline


def test_filial_cotizada_y_preferentes_sin_matriz_no_son_de_esta_ficha():
    for headline in (
        "Brookfield Renewable Partners (NYSE: BEP) declares distribution",
        "Brookfield Renewable Partners L.P. declares quarterly distribution",
        "Brookfield Property Partners Preferred Shares declare dividend",
        "Brookfield Infrastructure Partners (NYSE: BIP) to acquire pipeline",
        "$BEP Brookfield Renewable Partners reports earnings",
    ):
        assert headline_other_listed_entity_only(*BN, headline), headline
        assert not headline_cites_company(*BN, headline), headline
        assert not company_is_central(
            *BN, headline=headline, text=f"{headline}. Brookfield. Brookfield.",
        ), headline
        assert not company_is_relevant(
            *BN, headline=headline,
            summary="Brookfield Renewable Partners. Brookfield. Brookfield.",
        ), headline
    # Con mención de matriz o ticker propio sí entra; el resumen que
    # nombra a la matriz también rescata.
    assert headline_cites_company(
        *BN, "Brookfield Corporation unit Brookfield Renewable Partners "
        "(NYSE: BEP) declares distribution")
    assert company_is_relevant(
        *BN,
        headline="Brookfield Renewable Partners (NYSE: BEP) declares distribution",
        summary="Brookfield Corporation said the distribution follows "
        "its capital plan. Brookfield Corporation shares rose.",
    )
    # Objetivo de adquisición con otro ticker: la matriz es el sujeto.
    assert headline_cites_company(
        "RKLB", "Rocket Lab USA Inc.",
        "Rocket Lab completes acquisition of Geost (NASDAQ: GEOST)")
    # Hecho material de filial sin forma de valor ni otra cotización:
    # conserva el rescate anterior.
    assert not headline_other_listed_entity_only(
        *BN, "Brookfield Asset Management closes $5B fund")


def test_resumen_protagonista_exige_mencion_corporativa():
    # Otra empresa en el titular y el token desnudo repetido en el
    # resumen (Danone/Mars en la ficha de BN): no es protagonista.
    for headline, summary in (
        ("Danone sells yogurt business in deal",
         "Brookfield was mentioned as a possible buyer. Brookfield "
         "declined to comment. Brookfield owns food assets."),
        ("Mars expands pet food plant",
         "The Brookfield site will hire workers. Brookfield officials "
         "welcomed the plant. Brookfield residents attended."),
        ("Summer festival seeks vendors",
         "Brookfield vendors can apply now. Brookfield hosts the "
         "festival. Brookfield expects large crowds."),
    ):
        assert not company_is_relevant(
            *BN, headline=headline, summary=summary), headline
    # Resumen con mención corporativa inequívoca: protagonista real.
    assert company_is_relevant(
        *BN, headline="Shares rise after results beat estimates",
        summary="Brookfield Corporation reported earnings above "
        "estimates. Brookfield raised guidance. Brookfield shares rose.")
    assert company_is_relevant(
        "TSLA", "Tesla Inc.", headline="Deliveries top estimates",
        summary="Tesla deliveries rose in the quarter. Tesla production "
        "expanded. Tesla said demand improved.")


def test_opinion_de_valoracion_nunca_critica_ni_material():
    for headline in (
        "Rocket Lab stock is priced for perfection",
        "Rocket Lab shares are overpriced after the run",
        "Rocket Lab valuation is stretched, upside is limited",
        "The case against owning Rocket Lab stock",
        "Rocket Lab risk/reward is unattractive here",
    ):
        assert opinion_list_rumor_reason(headline)[0] == "opinion", headline
        assert effective_materiality(10, headline=headline) <= 2, headline
        assert effective_severity(_row(headline), NOW) == "low", headline


def test_plataforma_de_opinion_sin_hecho_no_es_critica_y_con_hecho_si():
    opinion = "Rocket Lab momentum faces valuation questions"
    assert opinion_list_rumor_reason(
        opinion, "Seeking Alpha")[0] == "opinion"
    assert effective_materiality(
        10, headline=opinion, source="Seeking Alpha") <= 2
    assert effective_severity(
        _row(opinion, source_name="Seeking Alpha"), NOW) == "low"
    # La misma fuente declarando el hecho duro: no es opinión. El
    # cierre confirmado de adquisición es alta (positivo), por encima
    # de la opinión baja: hecho material > veredicto.
    hecho = "Rocket Lab completes acquisition of Geost"
    assert opinion_list_rumor_reason(hecho, "Seeking Alpha") is None
    assert effective_severity(
        _row(hecho, source_name="Seeking Alpha",
             alert_type="news_material_positive",
             severity="high", impact_direction="positive"),
        NOW) == "high"


def test_critica_solo_con_hecho_material_confirmado():
    # Sin hecho declarado en el titular ni filing: como mucho alta,
    # aunque el productor guardara crítica con dirección negativa.
    assert effective_severity(
        _row("Rocket Lab faces questions over its valuation"), NOW) == "high"
    assert effective_severity(
        _row("Analysts warn Rocket Lab momentum is fading"), NOW) == "high"
    # Hecho material adverso confirmado: crítica.
    for headline in (
        "Rocket Lab cuts guidance and warns on profit",
        "Rocket Lab files for bankruptcy protection",
        "SEC charges Rocket Lab with fraud",
    ):
        assert effective_severity(_row(headline), NOW) == "critical", headline
    # Filing enlazado corrobora aunque el titular sea genérico.
    assert effective_severity(
        _row("Rocket Lab update", event_form="8-K"), NOW) == "critical"
