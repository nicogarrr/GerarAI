"""Regresión 2026-12-18: dedupe cross-ticker/fuente y materialidad.

Síntomas del re-test (4,2/10): la historia FirstNet/AT&T salía en
múltiples tarjetas de ASTS y la materialidad salía inflada sin
discriminar (titular genérico en 7/10 «alto»). Causas: la firma solo
casaba dentro del ámbito de la empresa atribuida (la misma historia de
dos empresas se ingiere una vez por ticker, con URL/titular distintos
por fuente) y el score sumaba +2 por cada tipo de keyword mencionado
en el texto más hasta +4 de contexto.
"""

from datetime import UTC, datetime, timedelta

from app.models.entities import Company, NewsEvent
from app.services.materiality_service import MaterialityService
from app.services.news_headline_translation import original_headline
from app.services.news_story_cluster import (
    StoryClusterIndex,
    StoryGroup,
    content_key,
    event_signature,
    exact_key,
)

NOW = datetime(2026, 12, 18, 12, tzinfo=UTC)
BODY = (
    "The agreement expands satellite coverage for first responders using "
    "direct to cell technology across rural areas during emergencies and "
    "natural disasters nationwide this year."
)


def _company(ticker, name):
    return Company(
        ticker=ticker, name=name, exchange="NASDAQ", currency="USD",
        company_type="holding", valuation_model="unassigned",
    )


def _event(title, url, *, date=NOW, source="Reuters", summary=None):
    return NewsEvent(
        tenant_id=1, company_id=None, title=title, summary=summary,
        source=source, url=url, date=date,
        metadata_={"connector": "rss", "date_source": "source"},
    )


def _scan(pairs):
    """Barrido como la ruta: representante = copia más reciente primero."""
    index = StoryClusterIndex()
    for event, company in pairs:
        sig = event_signature(event, company)
        group = index.find(event, company, sig)
        if group is not None:
            index.absorb(group, event, sig)
        else:
            index.add(StoryGroup(
                event=event, company=company, signature=sig,
                text_key=exact_key(original_headline(event)),
            ))
    return index.groups


def test_misma_historia_cross_ticker_y_fuente_una_sola_tarjeta():
    asts = _company("ASTS", "AST SpaceMobile Inc")
    att = _company("T", "AT&T Inc")
    groups = _scan([
        (_event(
            "AST SpaceMobile expands FirstNet satellite connectivity for emergency responders nationwide",
            "https://a.example/firstnet", date=NOW, source="Reuters",
        ), asts),
        (_event(
            "AT&T FirstNet satellite connectivity expands emergency responders coverage nationwide",
            "https://b.example/att-firstnet", date=NOW - timedelta(days=1), source="Yahoo Finance",
            summary=BODY,
        ), att),
        # Tercera copia días después, titular lejos pero mismo cuerpo
        # sindicado: identidad por contenido, transitiva vía la absorbida.
        (_event(
            "First responders gain new backup network option",
            "https://c.example/backup", date=NOW - timedelta(days=5), source="Moomoo",
            summary=BODY,
        ), asts),
        (_event(
            "Satellite backup arrives for public safety agencies",
            "https://d.example/safety", date=NOW - timedelta(days=6), source="MarketScreener",
            summary=BODY,
        ), att),
    ])
    assert len(groups) == 1
    assert len(groups[0].coverage) == 3


def test_plantilla_generica_cross_ticker_no_se_funde():
    groups = _scan([
        (_event("Acme shares rise after earnings beat expectations",
                "https://a.example/1", date=NOW), _company("ACME", "Acme Corp")),
        (_event("Globex shares rise after earnings beat expectations",
                "https://b.example/2", date=NOW - timedelta(hours=2)),
         _company("GLBX", "Globex Corp")),
    ])
    assert len(groups) == 2


def test_content_key_exige_sustancia():
    assert content_key(_event("Titular", "https://a.example", summary="Resumen corto.")) == ""
    assert content_key(_event("Titular", "https://a.example", summary=BODY))


def _assess(text, *, weight=0.0, tags=None):
    service = MaterialityService()
    service.portfolio_weight = lambda db, company: weight  # type: ignore[method-assign]
    company = Company(ticker="MATX", name="Materiality Example", factor_tags=tags or [])
    return service.assess_news(
        None, company, text, "Reuters", "https://reuters.example/n", use_jev=False,
    )


def test_materialidad_discrimina_por_jerarquia_no_por_vocabulario():
    generic = _assess(
        "Materiality Example (MATX) shares edge higher on Tuesday.",
        weight=0.2, tags=["speculative"],
    )
    operativo = _assess("MATX signs a new contract with a defense customer.")
    tesis = _assess("MATX reports earnings and cuts guidance for the year.")
    # Antes el genérico salía 7/10 con contexto; ahora el contexto modula
    # +-1 y no crea materialidad sin hecho.
    assert generic.materiality_score < 7
    assert generic.requires_update is False
    assert operativo.materiality_score < tesis.materiality_score
    assert tesis.materiality_score >= 7
    assert tesis.event_type == "earnings"


def test_mencionar_muchos_tipos_no_llega_a_diez():
    # Un resumen que toca earnings+contract+dividend+regulatory no es un
    # hecho crítico: tipos adicionales suman +1 en total, no +2 por tipo.
    result = _assess(
        "MATX earnings call covers revenue, a new contract and partnership, "
        "the dividend and buyback, plus an SEC regulatory approval update.",
        weight=0.2, tags=["speculative"],
    )
    assert result.materiality_score <= 9
    assert any("jerarquia=A" in reason for reason in result.reasons)


def test_dilucion_no_se_cuenta_dos_veces():
    result = _assess("MATX announces a public offering of new shares.")
    assert result.event_type == "dilution"
    assert result.materiality_score == 7


def test_titular_literal_republicado_dias_despues_no_duplica():
    ibe = _company("IBE.MC", "Iberdrola SA")
    groups = _scan([
        (_event(
            "Iberdrola firma un acuerdo solar de largo plazo en España",
            "https://a.example/ibe", date=NOW, source="Reuters", summary=BODY,
        ), ibe),
        # Republicación literal 3 días después con otro resumen/URL:
        # fuera de las 48 h de la firma, dentro de la identidad de 7 días.
        (_event(
            "Iberdrola firma un acuerdo solar de largo plazo en España",
            "https://b.example/ibe", date=NOW - timedelta(days=3),
            source="EFE", summary="Resumen distinto de la republicación.",
        ), ibe),
    ])
    assert len(groups) == 1
    assert len(groups[0].coverage) == 1


def test_cuerpo_truncado_con_titular_reescrito_no_duplica():
    body = (
        "Iberdrola has signed a long term power purchase agreement to supply "
        "renewable electricity to industrial customers in Spain from new solar "
        "plants under construction with delivery starting next year and "
        "investment approved by the board this week after months of negotiation "
        "with regional authorities and grid operators across the country."
    )
    truncated = " ".join(body.split()[:34])
    groups = _scan([
        (_event("Iberdrola signs solar power deal in Spain",
                "https://a.example/ibe", date=NOW, summary=body),
         _company("IBE.MC", "Iberdrola SA")),
        # Copia truncada por el agregador, titular reescrito y otro
        # ticker atribuido: el hash exacto no casa, la contención sí.
        (_event("New renewable supply contract announced for factories",
                "https://b.example/factories", date=NOW - timedelta(days=4),
                source="Yahoo Finance", summary=truncated),
         _company("NVDA", "NVIDIA")),
    ])
    assert len(groups) == 1
    assert len(groups[0].coverage) == 1


def _assess_headline(headline, text, *, weight=0.2):
    service = MaterialityService()
    service.portfolio_weight = lambda db, company: weight  # type: ignore[method-assign]
    company = Company(ticker="NVDA", name="NVIDIA", factor_tags=["speculative"])
    return service.assess_news(
        None, company, text, "Reuters", "https://reuters.example/n",
        use_jev=False, headline=headline,
    )


def test_nota_analista_no_supera_al_hecho():
    analyst = _assess_headline(
        "NVDA analyst raises price target ahead of earnings",
        "NVDA analyst raises price target ahead of earnings. The note cites "
        "revenue, margin, guidance, a new contract, dividend and SEC "
        "regulatory approval.",
    )
    fact = _assess_headline(
        "NVDA reports earnings and cuts guidance",
        "NVDA reports earnings and cuts guidance for the year.",
    )
    # Antes: analista 9/10 con revisión, hecho 8/10. Jerarquía invertida.
    assert analyst.materiality_score <= 6
    assert analyst.requires_update is False
    assert fact.materiality_score > analyst.materiality_score
    assert fact.requires_update is True


def test_vocabulario_solo_en_resumen_no_es_hecho():
    result = _assess_headline(
        "Iberdrola shares edge higher",
        "Iberdrola shares edge higher. Analysts mention revenue, margin, "
        "regulatory approval, a contract and dividend in a sector note.",
    )
    assert result.materiality_score <= 6
    assert result.requires_update is False
    assert any("solo_cuerpo" in reason for reason in result.reasons)


def test_materialidad_guardada_inflada_discrimina_en_lectura():
    from app.services.news_relevance import effective_materiality

    headline = "NVDA analyst raises price target ahead of earnings"
    assert effective_materiality(
        9, headline=headline, summary="revenue margin guidance",
        source="Reuters", source_tier="tier_4_reputable_media",
    ) == 6
    # Fuente primaria exenta: un filing no es nota de analista.
    assert effective_materiality(
        9, headline=headline, source="SEC", source_tier="tier_1_regulatory",
    ) == 9
