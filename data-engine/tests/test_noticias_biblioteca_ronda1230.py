"""Ronda 2026-12-15 12:30: noticias sindicadas, vínculo ONDS, idioma y
backfill de Biblioteca con criterio. Sin red ni BD de producción."""

from datetime import UTC, datetime

from app.services.news_headline_translation import translation_still_english
from app.services.news_relevance import (
    company_is_relevant,
    headline_cites_alias_term,
    vinculo_alias_term,
)
from app.services.news_story_cluster import exact_key, same_story, signature
from app.services.public_headline_translation import needs_translation
from app.services.rag import order_backfill_candidates

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)
BABA_TOKENS = {"baba", "alibaba"}


def test_baba_sindicada_misma_historia_entre_medios():
    a = "Alibaba shares jump after cloud revenue beats estimates - Reuters"
    b = "BABA Stock Jumps as Alibaba Cloud Revenue Tops Estimates (NYSE: BABA) - Yahoo Finance"
    sig_a, sig_b = signature(a, BABA_TOKENS), signature(b, BABA_TOKENS)
    assert same_story(sig_a, sig_b, NOW, NOW)


def test_baba_titular_literal_con_coletilla_dedupea():
    a = "UPDATE 2-Alibaba unveils new AI model for enterprise clients - Reuters"
    b = "Alibaba unveils new AI model for enterprise clients | Yahoo Finance"
    assert exact_key(a) == exact_key(b)


def test_subtitulo_real_tras_guion_no_se_retira():
    a = "Alibaba unveils new AI model - cloud unit leads growth"
    b = "Alibaba unveils new AI model - chip unit faces export ban"
    assert exact_key(a) != exact_key(b)


def test_historias_distintas_baba_no_se_agrupan():
    a = signature("Alibaba cloud revenue beats estimates - Reuters", BABA_TOKENS)
    b = signature("Alibaba founder sells shares in Hong Kong listing", BABA_TOKENS)
    assert not same_story(a, b, NOW, NOW)


def test_vinculo_sobre_exige_termino_en_titular():
    meta = {"vinculo": {"tipo": "sobre", "via": "alias:Ondas", "ticker": "ONDS"}}
    term = vinculo_alias_term(meta)
    assert term == "Ondas"
    # Aston Martin etiquetada ONDS: el término no está en el titular.
    assert not headline_cites_alias_term(
        "Aston Martin F1 team signs new title sponsor", term
    )
    assert headline_cites_alias_term("Ondas wins drone contract", term)
    # Y sin cita ni protagonismo en el resumen, no es noticia de ONDS.
    assert not company_is_relevant(
        "ONDS", "Ondas Holdings Inc",
        headline="Aston Martin F1 team signs new title sponsor",
        summary="The team announced the deal on Tuesday.",
        aliases=(term,),
    )


def test_traduccion_parcial_con_marcas_nuevas_se_rechaza():
    assert translation_still_english("Alibaba presenta new AI model para empresas")
    assert translation_still_english("Aston Martin signs un nuevo patrocinador")
    assert not translation_still_english("Alibaba presenta un nuevo modelo de IA")
    # Topónimo con New no es traducción parcial.
    assert not translation_still_english("La empresa abre oficina en New York")


def test_titular_ingles_sin_marcas_clasicas_es_traducible():
    assert needs_translation("Aston Martin Signs New Title Sponsor")
    assert not needs_translation("Inditex bate previsiones y sube en bolsa")


def test_backfill_ordena_por_criterio_no_por_id():
    candidates = [
        ("knowledge", 1, 998, 998),
        ("knowledge", 2, 120, 40),
        ("document", 3, 80, 5),
        ("knowledge", 4, 50, 50),
    ]
    # Biblioteca antes que filings y cero-indexados primero: el libro
    # 0/998 no queda al final de la cola (antes lo adelantaba todo).
    assert order_backfill_candidates(candidates) == [
        ("knowledge", 1, 998),
        ("knowledge", 4, 50),
        ("knowledge", 2, 40),  # presupuesto = faltantes, no total
        ("document", 3, 5),
    ]
