"""Tests for promotional/clickbait news noise filtering."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.entities import Base, Company, NewsEvent, Tenant
from app.services.news_relevance import (
    GENERIC_MARKET_MAX_MATERIALITY,
    PROMOTIONAL_NOISE_MAX_MATERIALITY,
    company_is_central,
    company_is_relevant,
    effective_materiality,
    headline_cites_company,
    headline_place_only,
    is_generic_market_headline,
    is_promotional_noise,
    news_display_rank_key,
    nonfinancial_noise_reason,
)
from app.services.news_service import NewsService


def test_is_promotional_noise_detects_listicles_and_advertorials():
    assert is_promotional_noise(headline="Top 5 AI Stocks to Buy Right Now", text="...") == "listicle_stocks_to_buy"
    assert is_promotional_noise(headline="Better Buy: Apple vs. Microsoft?", text="...") == "better_buy_clickbait"
    assert is_promotional_noise(headline="Forget AAPL: Buy This Stock Instead", text="...") == "forget_ticker_clickbait"
    assert is_promotional_noise(headline="Is Apple Stock a Buy in 2026?", text="...") == "is_stock_a_buy_now"
    assert is_promotional_noise(headline="If You Invested $1,000 in Apple 10 Years Ago", text="...") == "backtest_clickbait"
    assert is_promotional_noise(headline="1 Millionaire-Maker Tech Stock", text="...") == "millionaire_hype"
    assert (
        is_promotional_noise(headline="Apple announcement", text="...", source="Sponsored Content")
        == "advertorial_or_sponsored"
    )
    assert is_promotional_noise(headline="Mejores acciones para comprar en diciembre", text="...") == "advertorial_or_sponsored"


def test_is_promotional_noise_detects_spanish_clickbait():
    assert is_promotional_noise(headline="Las 5 mejores acciones para 2027", text="...") == "listicle_acciones_es"
    assert is_promotional_noise(headline="Los 3 peores valores del IBEX de la semana", text="...") == "listicle_acciones_es"
    assert is_promotional_noise(headline="¿Es momento de comprar Telefónica?", text="...") == "es_momento_de_comprar"
    assert is_promotional_noise(headline="Sigue siendo un buen momento para vender bonos", text="...") == "es_momento_de_comprar"
    assert is_promotional_noise(headline="Si hubieras invertido 1.000 € en Inditex hace diez años", text="...") == "si_hubieras_invertido"
    assert is_promotional_noise(headline="Esta acción te hará millonario", text="...") == "hazte_rico_hype"
    assert is_promotional_noise(headline="Multiplica por 10 tu inversión con esta acción", text="...") == "multiplicar_dinero_es"
    assert is_promotional_noise(headline="5 acciones baratas para comprar ya", text="...") == "acciones_baratas_oferta_es"
    assert is_promotional_noise(headline="Las acciones que están de oferta este mes", text="...") == "acciones_baratas_oferta_es"
    assert is_promotional_noise(headline="Cómo ganar dinero con acciones sin riesgo", text="...") == "ganar_dinero_sin_riesgo_es"
    assert is_promotional_noise(headline="Puedes ganar dinero sin riesgo con esta estrategia", text="...") == "ganar_dinero_sin_riesgo_es"
    assert is_promotional_noise(headline="Sin riesgo: así puedes ganar dinero en bolsa", text="...") == "ganar_dinero_sin_riesgo_es"


def test_is_promotional_noise_ignores_spanish_fundamental_reporting():
    assert is_promotional_noise(
        headline="Telefónica eleva el dividendo un 3 % tras mejorar el beneficio",
        text="La operadora ha presentado resultados del tercer trimestre.",
        source="Expansión",
    ) is None
    assert is_promotional_noise(
        headline="Las mejores cotizadas del año lideran la subida del IBEX",
        text="Resumen de mercado de la sesión.",
        source="Reuters",
    ) is None
    # Barrido de borde: «barata» en lenguaje analítico y «riesgo» informativo no son clickbait.
    for headline in (
        "El BCE mantiene los tipos y avisa del riesgo inflacionista",
        "Las acciones europeas caen un 1,2 % tras el dato de PMI",
        "Repsol compra el 25 % restante de su joint venture eólica",
        "Iberdrola cierra la venta de su filial en México por 4.200 millones",
    ):
        assert is_promotional_noise(headline=headline, text="Crónica de mercado.", source="Expansión") is None


def test_clickbait_es_sin_falsos_positivos_en_cronica_normal():
    # Pines de los 4 FP del auditor (v1): regulador, analisis, educativo, 3a persona.
    for headline in (
        "La inversión sin riesgo no existe, advierte la CNMV",
        "Acciones baratas tras la corrección, según el consenso",
        "Ganar dinero con acciones exige disciplina, dice el manual",
        "El fondo multiplica la inversión del plan",
        "El Tesoro coloca 5.000 millones en letras a 12 meses",
        # Negaciones/avisos informativos (FP de v2): negar la promesa no es clickbait.
        "No se puede ganar dinero sin riesgo, recuerda el supervisor",
        "Ganar dinero sin riesgo es imposible, según los expertos",
        "Quien promete ganar dinero sin riesgo miente, advierte la CNMV",
        # Modal negado: «no puedes»/«nunca podrás» es aviso, no promesa.
        "No puedes ganar dinero sin riesgo, avisa el regulador",
        "Nunca podrás ganar dinero sin riesgo en bolsa",
        "Sin riesgo no puedes ganar dinero, avisa el regulador",
        "Sin riesgo, nunca podrás ganar dinero en bolsa",
    ):
        assert is_promotional_noise(headline=headline, text="Crónica de mercado.", source="Reuters") is None


def test_is_promotional_noise_ignores_fundamental_reporting():
    assert is_promotional_noise(
        headline="Apple reports Q4 FY2025 revenue of $94.9B, up 6% YoY",
        text="Services revenue reached a record.",
        source="Reuters",
    ) is None


def _db():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(engine)()
    db.add(Tenant(id=1, external_id="t"))
    db.add(
        Company(
            ticker="AAPL",
            name="Apple Inc.",
            exchange="NASDAQ",
            currency="USD",
            sector="Technology",
            industry="Consumer Electronics",
            company_type="mature",
            valuation_model="standard_dcf",
            special_sources=[],
            special_risks=[],
            factor_tags=[],
        )
    )
    db.commit()
    return engine, db


def test_news_service_caps_promotional_noise_for_rss_but_not_sec(monkeypatch):
    engine, db = _db()
    svc = NewsService()
    monkeypatch.setattr(
        svc.materiality,
        "assess_news",
        lambda *_args, **_kwargs: SimpleNamespace(
            event_type="earnings_guidance",
            materiality_score=8,
            impact_direction="positive",
            affected_assumptions=[],
            requires_update=True,
            source_policy="secondary",
            source_tier="tier_2",
            source_trust_score=0.7,
            portfolio_weight=0.0,
            model_route="default",
            reasons=[],
        ),
    )
    monkeypatch.setattr(svc.thesis_graph, "assess_impact", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(svc.reviews, "create_from_news", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(svc.claim_intelligence, "scan_text", lambda *_args, **_kwargs: None)

    now = datetime.now(UTC)
    rss_res = svc._analyze_news(
        db,
        text="Apple Inc. Apple Inc. Apple Inc. shares surge as analysts name Top 3 Tech Stocks to Buy Now.",
        source="Motley Fool",
        url="https://fool.example/top-3-stocks",
        ticker="AAPL",
        published_at=now,
        connector="rss",
        source_headline="Top 3 Stocks to Buy Now: Apple Leads the List",
    )
    assert rss_res.materiality_score <= PROMOTIONAL_NOISE_MAX_MATERIALITY
    assert rss_res.requires_update is False

    sec_res = svc._analyze_news(
        db,
        text="Form 8-K mentions Better Buy program",
        source="SEC",
        url="https://www.sec.gov/Archives/edgar/data/320193/8k.htm",
        ticker="AAPL",
        published_at=now,
        connector="sec",
        source_headline="AAPL Form 8-K",
    )
    assert sec_res.materiality_score == 8
    assert sec_res.requires_update is True
    assert db.query(NewsEvent).count() == 2

    db.close()
    engine.dispose()


def test_es_momento_de_comprar_con_tildes():
    # Observacion del auditor (#7333): la forma con tilde escapaba.
    assert is_promotional_noise(headline="Será un buen momento para comprar", text="...") == "es_momento_de_comprar"
    assert is_promotional_noise(headline="Sería un buen momento de vender", text="...") == "es_momento_de_comprar"
    # Sin clickbait: una frase informativa no se marca.
    assert is_promotional_noise(headline="Será la primera empresa en publicar resultados", text="...") is None


@pytest.mark.parametrize("headline,reason", [
    ("Compra estas 3 acciones antes de que sea tarde", "compra_estas_acciones_es"),
    ("Por qué deberías comprar Inditex ahora", "por_que_deberias_es"),
    ("¿Debería comprar acciones de Repsol?", "por_que_deberias_es"),
    ("La acción que podría multiplicar por 10 tu dinero", "multiplicar_dinero_es"),
    ("Esta acción de dividendos te dará una renta de por vida", "multiplicar_dinero_es"),
    ("El secreto de los millonarios para invertir", "multiplicar_dinero_es"),
    ("Why You Should Buy Nvidia Stock Now", "buy_stock_question_en"),
    ("Should You Buy Tesla Stock?", "buy_stock_question_en"),
    ("1 Dividend Stock to Buy and Hold Forever", "buy_stock_question_en"),
])
def test_clickbait_es_en_ampliado(headline, reason):
    assert is_promotional_noise(headline=headline, text="...") == reason


@pytest.mark.parametrize("headline", [
    "Repsol eleva su dividendo un 5 % tras presentar resultados",
    "Inditex gana 5.000 millones en el ejercicio",
    "Nvidia supera previsiones del tercer trimestre",
    "El BCE mantiene los tipos de interés",
    "Telefónica vende su filial en Chile por 1.000 millones",
    "BlackRock compra estas acciones del Ibex por mandato",
    "El fondo compra estos valores de Repsol tras la opa",
    "El fondo vende estas acciones de Repsol tras la opa",  # noticia real de operacion: no es clickbait
])
def test_titulares_informativos_no_se_marcan(headline):
    assert is_promotional_noise(headline=headline, text="...") is None


def test_company_is_central_bordes():
    # Sin ticker ni nombre no hay terminos: nunca central.
    assert company_is_central(None, None, headline="Mercados al alza", text="...") is False
    assert company_is_central("", "", headline="Mercados al alza", text="...") is False
    # En el titular basta una mencion.
    assert company_is_central("AAPL", "Apple Inc.", headline="Apple sube un 3 %", text="...") is True
    # El prefijo «AAPL:» que anade el feed no cuenta como evidencia.
    assert company_is_central("AAPL", "Apple Inc.", headline="AAPL: el sector tecnológico repunta", text="...") is False
    # En el cuerpo hace falta el minimo de menciones.
    assert company_is_central("AAPL", "Apple Inc.", headline="Resultados del trimestre", text="Apple presentó hoy sus cifras.") is False
    assert company_is_central("AAPL", "Apple Inc.", headline="Resultados del trimestre", text="Apple presentó sus cifras, Apple batió estimaciones y Apple guió al alza.") is True


def test_is_promotional_noise_sin_contenido_devuelve_none():
    assert is_promotional_noise(headline=None, text="", source=None) is None
    assert is_promotional_noise(headline="  ", text="") is None



def test_nonfinancial_noise_asociado_a_empresa_no_entra():
    # Reseña de videojuego en ficha MSFT / lifestyle y suceso en «Para ti».
    assert nonfinancial_noise_reason(headline="Microsoft Xbox game review: a stunning adventure") == "game_entertainment_review"
    assert nonfinancial_noise_reason(headline="Reseña del nuevo videojuego de Microsoft") == "game_entertainment_review"
    assert nonfinancial_noise_reason(headline="Parenting coach who worked at Apple shares tips") == "lifestyle_noise"
    assert nonfinancial_noise_reason(headline="Man killed in crash near Apple store") == "tragedy_incident_noise"
    assert nonfinancial_noise_reason(headline="Tragedia en la carretera: dos víctimas") == "tragedy_incident_noise"


def test_nonfinancial_noise_con_senal_financiera_o_directivo_entra():
    assert nonfinancial_noise_reason(headline="Microsoft game sales surge as revenue beats forecasts") is None
    assert nonfinancial_noise_reason(headline="Fire at TSMC plant halts production", summary="Shares fall") is None
    assert nonfinancial_noise_reason(headline="Microsoft CEO dies at 70") is None
    assert nonfinancial_noise_reason(headline="Microsoft earnings beat, guidance raised") is None
    assert nonfinancial_noise_reason(headline=None, summary=None) is None


def test_clickbait_y_ruido_nunca_criticos_y_orden_temporal():
    assert effective_materiality(9, headline="Top 5 AI Stocks to Buy Right Now") == PROMOTIONAL_NOISE_MAX_MATERIALITY
    assert effective_materiality(9, headline="Microsoft Xbox game review") == PROMOTIONAL_NOISE_MAX_MATERIALITY
    assert effective_materiality(9, headline="Microsoft earnings beat") == 9.0
    assert effective_materiality(None, headline="Microsoft earnings beat") is None
    # Genérica de mercado: contexto, nunca crítica de una empresa.
    assert is_generic_market_headline("Stock market today: Dow closes higher")
    assert is_generic_market_headline("Stocks to watch this week")
    assert not is_generic_market_headline("Brookfield earnings beat, guidance raised")
    assert effective_materiality(
        9, headline="Stock market today: Dow closes higher",
    ) == GENERIC_MARKET_MAX_MATERIALITY
    # Orden por hora estricto: lo de hoy, aunque sea materialidad baja,
    # va antes que el crítico de ayer; a igual hora, id mayor primero.
    critico_ayer = news_display_rank_key(8, datetime(2026, 12, 14, 9, tzinfo=UTC), 1)
    bajo_hoy = news_display_rank_key(2, datetime(2026, 12, 15, 9, tzinfo=UTC), 2)
    medio_hoy_temprano = news_display_rank_key(5, datetime(2026, 12, 15, 8, tzinfo=UTC), 3)
    assert bajo_hoy > medio_hoy_temprano > critico_ayer
    assert news_display_rank_key(2, datetime(2026, 12, 15, 9, tzinfo=UTC), 9) > bajo_hoy


def test_toponimo_homonimo_no_cita_a_la_empresa_bn():
    # Auditoría 2026-12-15: noticia de Brookfield (Wisconsin) etiquetada BN.
    bn = ("BN", "Brookfield Corporation")
    assert not headline_cites_company(*bn, "Brookfield, Wisconsin approves new library")
    assert not headline_cites_company(*bn, "Brookfield, WI school district hires superintendent")
    assert not headline_cites_company(*bn, "City of Brookfield announces road work")
    assert not headline_cites_company(*bn, "Brookfield city council votes on zoning")
    assert not company_is_relevant(
        *bn, headline="Road work in Brookfield, Wisconsin",
        summary="Brookfield, Wisconsin. Brookfield, WI. Brookfield Wisconsin crews.",
    )
    # La empresa de verdad sigue citando, también junto al topónimo.
    assert headline_cites_company(*bn, "Brookfield Corporation raises dividend")
    assert headline_cites_company(*bn, "Brookfield Asset Management closes fund")
    assert headline_cites_company(
        *bn, "Brookfield, Wisconsin plant sold by Brookfield Corporation")
    assert company_is_relevant(
        *bn, headline="Brookfield Corporation reports earnings",
        summary="Brookfield Corporation. Brookfield. Brookfield.")


def test_ruido_no_rescatado_por_boilerplate_del_resumen():
    # La coletilla genérica del agregador no convierte una reseña/suceso
    # asociado a la empresa en noticia financiera.
    assert nonfinancial_noise_reason(
        headline="Microsoft Xbox game review: a stunning adventure",
        summary="Microsoft shares rose this quarter, analysts said.",
    ) == "game_entertainment_review"
    assert nonfinancial_noise_reason(
        headline="Man killed in crash near Apple store",
        summary="Apple stock was little changed in the market.",
    ) == "tragedy_incident_noise"
    # Hecho material específico en el resumen sí rescata.
    assert nonfinancial_noise_reason(
        headline="Fire at TSMC plant", summary="Production halted after the fire.",
    ) is None
    assert nonfinancial_noise_reason(
        headline="Career expert shares tips for graduates",
    ) == "lifestyle_noise"


def test_toponimo_formas_locales_bn():
    bn = ("BN", "Brookfield Corporation")
    for headline in (
        "Brookfield, Wis. approves new library",
        "Brookfield (Wisconsin) road work starts Monday",
        "Brookfield, Waukesha County zoning vote",
        "Brookfield residents oppose new development",
        "Downtown Brookfield hosts summer festival",
        "Brookfield-area students win science prize",
    ):
        assert not headline_cites_company(*bn, headline), headline
    assert headline_cites_company(*bn, "Brookfield Corporation raises dividend")


def test_fuente_baja_calidad_no_pinta_materialidad_alta():
    assert effective_materiality(
        9, headline="Apple earnings beat", source_tier="tier_8_social",
    ) == 2.0
    assert effective_materiality(
        9, headline="Apple earnings beat", source_tier="tier_unknown",
    ) == 4.0
    assert effective_materiality(
        9, headline="Apple earnings beat", source_trust_score=0.25,
    ) == 2.0
    assert effective_materiality(
        9, headline="Apple earnings beat",
        source_tier="tier_4_reputable_media", source_trust_score=0.72,
    ) == 9.0
    # Sin tier/trust conocidos no se inventa cap (legacy).
    assert effective_materiality(9, headline="Apple earnings beat") == 9.0


def test_orden_cronologico_estricto_sin_materialidad():
    # Criterio único (auditoría 2026-12-17): fecha descendente y, a igual
    # fecha, id descendente. La materialidad se pinta, no ordena: dentro
    # de la misma hora lo más reciente va primero aunque sea menor.
    critico_ayer = news_display_rank_key(8, datetime(2026, 12, 14, 23, 59, tzinfo=UTC), 1)
    bajo_hoy = news_display_rank_key(2, datetime(2026, 12, 15, 0, 1, tzinfo=UTC), 2)
    assert bajo_hoy > critico_ayer
    material_antes = news_display_rank_key(8, datetime(2026, 12, 15, 9, 5, tzinfo=UTC), 3)
    menor_despues = news_display_rank_key(2, datetime(2026, 12, 15, 9, 55, tzinfo=UTC), 4)
    assert menor_despues > material_antes
    # A igual fecha desempata el id mayor (fila ingerida después).
    assert news_display_rank_key(2, datetime(2026, 12, 15, 9, 55, tzinfo=UTC), 9) > menor_despues


def test_toponimo_bn_formas_que_escapaban_a05b9d3f():
    bn = ("BN", "Brookfield Corporation")
    for headline in (
        "Brookfield Zoo welcomes baby giraffe",
        "Brookfield man charged with theft",
        "Brookfield woman wins lottery",
        "Brookfield, Conn. approves new school budget",
        "Brookfield, Mass. officials announce road work",
        "Brookfield, Nova Scotia residents protest wind farm",
        "Brookfield's mayor announces road repairs",
        "New restaurant opens in Brookfield",
    ):
        assert not headline_cites_company(*bn, headline), headline
        assert headline_place_only(*bn, headline), headline
        assert not company_is_relevant(*bn, headline=headline, summary=""), headline
    # La empresa sigue citando, también con «in» financiero y junto al lugar.
    for headline in (
        "Brookfield Corporation raises dividend",
        "Brookfield Asset Management closes $5B fund",
        "Shares in Brookfield rose after earnings",
        "Brookfield, Wisconsin plant sold by Brookfield Corporation",
    ):
        assert headline_cites_company(*bn, headline), headline
        assert not headline_place_only(*bn, headline), headline


def test_clickbait_y_generico_que_escapaban_a05b9d3f():
    for headline in (
        "5 stocks analysts love right now",
        "This under-the-radar stock could be the next Nvidia",
        "Why this stock is a screaming buy",
        "Brookfield stock price prediction for 2027",
        "Should investors buy Brookfield before earnings?",
    ):
        assert is_promotional_noise(headline=headline, text=""), headline
        assert effective_materiality(9, headline=headline) == PROMOTIONAL_NOISE_MAX_MATERIALITY, headline
    for headline in (
        "S&P 500 futures edge higher in premarket trading",
        "Dow futures fall ahead of the open",
        "European stocks open higher as earnings season begins",
        "Ibex 35 abre con subidas",
        "La bolsa española cierra en verde",
    ):
        assert is_generic_market_headline(headline), headline
        assert effective_materiality(9, headline=headline) == GENERIC_MARKET_MAX_MATERIALITY, headline
    # Hecho material de empresa/macro no se capa como genérico.
    assert not is_generic_market_headline("Brookfield earnings beat, guidance raised")
    assert effective_materiality(9, headline="Brookfield earnings beat") == 9.0


def test_ruido_consumo_deporte_tiempo_y_clickbait_ronda_1215b():
    for headline in (
        "How to get rich quick with AI stocks",
        "Stocks to watch: Apple, Nvidia and Tesla this week",
        "Dividend stocks to buy now for retirees",
        "Will Nvidia stock reach $300 by 2027?",
        "Analysts' top picks for December",
        "Ingresos pasivos: acciones para cobrar cada mes",
    ):
        assert is_promotional_noise(headline=headline, text=""), headline
        assert effective_materiality(9, headline=headline) == PROMOTIONAL_NOISE_MAX_MATERIALITY, headline
    for headline in (
        "Disney wins the championship game in overtime",
        "Nike athlete scores a hat-trick in the final",
        "El Real Madrid gana el partido con dos goles",
        "Weather forecast: rain expected this weekend in Madrid",
        "Pronóstico del tiempo para el fin de semana",
        "Powerball jackpot: winning lottery numbers announced",
        "Números ganadores de la lotería de Navidad",
        "Best Black Friday deals on Apple Watch and AirPods",
        "Cheap flights to Europe: flight deals under $300",
        "Vuelos baratos a Londres este verano",
        "Inside the $5 million house for sale near Apple HQ",
        "Piso en venta junto a la sede de Inditex",
    ):
        assert nonfinancial_noise_reason(headline=headline) == "consumer_sports_weather_noise", headline
        assert effective_materiality(9, headline=headline) == PROMOTIONAL_NOISE_MAX_MATERIALITY, headline
    for headline in (
        "Amazon Prime Day revenue jumps as guidance raised",
        "Brookfield wins $2B infrastructure contract",
        "Apple wins patent lawsuit against rival",
        "Nike shares rise after earnings beat",
    ):
        assert not is_promotional_noise(headline=headline, text=""), headline
        assert nonfinancial_noise_reason(headline=headline) is None, headline


def test_ruido_deporte_tiempo_clickbait_que_escapaba_1215():
    # Sin marcador ni resultado: previa/alineaciones/fichajes y tiempo de
    # la sede pasaban como noticia de la empresa patrocinadora.
    for headline in (
        "Real Madrid - Barcelona: alineaciones, horario y dónde ver el partido",
        "El fichaje estrella llega al club patrocinado por la marca",
        "Match preview: starting lineups and how to watch the game",
        "Alerta naranja por lluvias y viento este fin de semana, según la AEMET",
        "Ola de calor: temperaturas de 40 grados en la capital",
        "Heat wave warning issued for the region this weekend",
    ):
        assert nonfinancial_noise_reason(headline=headline) == "consumer_sports_weather_noise", headline
        assert effective_materiality(9, headline=headline) == PROMOTIONAL_NOISE_MAX_MATERIALITY, headline
    for headline in (
        "Esto es lo que pasará con las acciones de la compañía",
        "Nadie esperaba este movimiento en bolsa",
        "Lo que nadie te cuenta sobre este valor",
    ):
        assert is_promotional_noise(headline=headline, text=""), headline
        assert effective_materiality(9, headline=headline) == PROMOTIONAL_NOISE_MAX_MATERIALITY, headline
    # Hecho operativo duro rescata: la tormenta que para la producción sí
    # es noticia de la empresa, no parte meteorológico.
    assert nonfinancial_noise_reason(
        headline="Alerta roja por tormenta: producción parada en la planta",
    ) is None
    assert nonfinancial_noise_reason(
        headline="Brookfield earnings beat as revenue guidance raised",
    ) is None


def test_toponimo_bn_institucion_y_tema_local_2cf76501():
    # Re-test 2cf76501 (6,9): la ciudad como adjetivo institucional o
    # tema local seguía etiquetada BN; la cotizada sigue citando.
    bn = ("BN", "Brookfield Corporation")
    for headline in (
        "Brookfield Central High School announces new principal",
        "Brookfield East students protest",
        "Brookfield Academy opens new campus",
        "Brookfield Library hosts author talk",
        "Brookfield Public Schools close for snow",
        "Brookfield Township approves budget",
        "Brookfield Village Board votes on development",
        "Brookfield Square mall announces new stores",
        "Brookfield, a Milwaukee suburb, approves library",
        "Man from Brookfield charged with theft",
        "Woman killed in Brookfield crash",
        "Crash on I-94 near Brookfield injures two",
        "Brookfield weather: snow expected this weekend",
        "Brookfield elections: candidates for mayor",
        "Brookfield property taxes to rise next year",
        "Brookfield home prices climb as inventory falls",
    ):
        assert not headline_cites_company(*bn, headline), headline
        assert headline_place_only(*bn, headline), headline
        assert not company_is_relevant(*bn, headline=headline, summary=""), headline
    for headline in (
        "Brookfield Corporation raises dividend",
        "Brookfield Asset Management closes $5B fund",
        "Shares in Brookfield rose after earnings",
        "Executive from Brookfield resigns after earnings",
        "Brookfield earnings beat, guidance raised",
    ):
        assert headline_cites_company(*bn, headline), headline
    # General, sin hardcode a BN: otro topónimo homónimo igual.
    assert not headline_cites_company(
        "SAN", "Banco Santander",
        "Santander elecciones municipales: candidatos a la alcaldía")
    assert headline_cites_company(
        "SAN", "Banco Santander", "Santander gana un 10% más y sube el dividendo")


def test_toponimo_bn_dateline_institucion_y_resumen_local_304d5179():
    # Re-test 304d5179 (7,8): dateline/estado sin coma, institución y
    # tema local nuevos, y el resumen local que repetía el nombre
    # desnudo de la ciudad pasaba como protagonista de BN.
    bn = ("BN", "Brookfield Corporation")
    for headline in (
        "Brookfield Memorial Hospital opens new wing",
        "Brookfield officials approve road repairs",
        "Brookfield roads closed after storm",
        "Brookfield traffic delays expected on I-94",
        "Brookfield real estate market heats up",
        "Brookfield family loses home in fire",
        "Brookfield native wins national title",
        "Brookfield East football wins regional final",
        "BROOKFIELD — City council approves new library",
        "Brookfield WI approves new library",
        "Festival in Brookfield this weekend draws crowds",
        "New restaurant opens in Brookfield on Friday",
        "Brookfield's roads to be repaved this summer",
    ):
        assert not headline_cites_company(*bn, headline), headline
        assert headline_place_only(*bn, headline), headline
    for headline in (
        "Brookfield Corporation raises dividend",
        "Shares in Brookfield rose after earnings",
        "Brookfield in talks to acquire insurer",
        "Brookfield earnings beat, guidance raised",
    ):
        assert headline_cites_company(*bn, headline), headline
    # General, sin hardcode a BN.
    assert not headline_cites_company(
        "SAN", "Banco Santander", "Festival en Santander este sábado")
    assert headline_cites_company(
        "SAN", "Banco Santander", "Santander gana un 10% más")

    local = "Brookfield, Wisconsin approves new library"
    local_summary = (
        "Brookfield officials said Brookfield crews will start work "
        "in Brookfield next month. Brookfield residents welcomed it.")
    assert not company_is_relevant(*bn, headline=local, summary=local_summary)
    assert not company_is_central(*bn, headline=local, text=local_summary)
    # Los ingresos del presupuesto local no rescatan.
    assert not company_is_relevant(
        *bn, headline=local,
        summary="Brookfield officials said revenue from property taxes "
        "rose in Brookfield. Brookfield crews will repave Brookfield roads.")
    # La mención corporativa inequívoca sí rescata el mismo titular.
    assert company_is_relevant(
        *bn, headline=local,
        summary="Brookfield Corporation said its Brookfield plant will "
        "hire more staff. Brookfield Corporation shares rose.")
    assert company_is_relevant(
        *bn, headline=local,
        summary="Brookfield shares rose after earnings. Brookfield "
        "guidance was raised and Brookfield dividend increased.")
