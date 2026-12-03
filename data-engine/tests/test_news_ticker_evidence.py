"""Un ticker corto solo vincula una noticia con evidencia (cashtag, bolsa o nombre)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company
from app.services.english_frequent_words import FREQUENT_ENGLISH_WORDS
from app.services.news_service import NewsService, _ticker_evidence
from app.services.ticker_news_lane import company_mentioned


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session, ticker: str, name: str) -> Company:
    company = Company(
        ticker=ticker, name=name, exchange="NYSE", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_acronym_and_article_do_not_match_short_tickers():
    assert not _ticker_evidence("AAP", "Advance Auto Parts Inc", "AAP names four candidates for Bihar council polls")
    assert not _ticker_evidence("A", "Agilent Technologies Inc", "A Targeted News Service")
    assert not _ticker_evidence("A", "Agilent Technologies Inc", "Shares of a company rose")


def test_short_ticker_with_evidence_matches():
    assert _ticker_evidence("AAP", "Advance Auto Parts Inc", "Advance Auto Parts (AAP) cuts guidance")
    assert _ticker_evidence("ADI", "Analog Devices Inc", "ADI Analog Devices , Inc . $ADI Shares Sold")
    assert _ticker_evidence("JPM", "JPMorgan Chase & Co", "JPM JPMorgan Chase & Co . ( NYSE : JPM ) Stock Price Down")
    assert _ticker_evidence("AAP", "Advance Auto Parts Inc", "Stock $aap jumps")


def test_short_ticker_with_nearby_financial_context_matches():
    assert _ticker_evidence("AMD", "Advanced Micro Devices Inc", "AMD stock jumps after guidance")
    assert _ticker_evidence("IBM", "International Business Machines", "Shares of IBM rise on cloud demand")
    assert _ticker_evidence("IBM", "International Business Machines", "IBM beats earnings estimates")
    assert _ticker_evidence("KO", "Coca-Cola Co", "KO dividend hike announced")
    assert not _ticker_evidence("AAP", "Advance Auto Parts Inc", "AAP names four candidates for Bihar council polls")


def test_financial_word_far_from_ticker_does_not_count():
    far = "AMD was mentioned once in a long list of unrelated topics before anyone discussed the stock market"
    assert not _ticker_evidence("AMD", "Advanced Micro Devices Inc", far)


def test_ambiguous_symbols_need_cashtag_exchange_or_name():
    assert not _ticker_evidence("ALL", "Allstate Corp", "ALL shares of the fund were sold, stock fell")
    assert not _ticker_evidence("IT", "Gartner Inc", "IT spending rises while stock markets wobble")
    assert not _ticker_evidence("ON", "ON Semiconductor Corp", "ON Tuesday, shares of chipmakers rose")
    assert not _ticker_evidence("EU", "Some EU Fund", "EU bans trading in the product")
    assert _ticker_evidence("ALL", "Allstate Corp", "Allstate (NYSE: ALL) raises dividend")
    assert _ticker_evidence("IT", "Gartner Inc", "Gartner $IT stock slides")


def test_long_ticker_matches_with_case_sensitivity():
    assert _ticker_evidence("AAPL", "Apple Inc", "AAPL beats expectations")
    assert not _ticker_evidence("AAPL", "Apple Inc", "the snappiest pineapple")


def test_common_word_ticker_shouty_headline_does_not_link():
    """QA movil prod 3-dic-2026: «DISA URANIUM TO REPURPOSE LISBON VALLEY MILL
    SITE ...» vinculada a SITE (SiteOne) en 18 tenants por la palabra «site».
    Un titular en mayusculas convierte cualquier palabra comun en «ticker»;
    sin proximidad financiera ni nombre no hay evidencia."""
    assert not _ticker_evidence(
        "SITE", "SiteOne Landscape Supply, Inc.",
        "DISA URANIUM TO REPURPOSE LISBON VALLEY MILL SITE FOR FIRST NEW U.S. CONVENTIONAL URANIUM MILL")
    assert not _ticker_evidence(
        "SNOW", "Snowflake Inc.",
        "HEAVY SNOW EXPECTED ACROSS THE MIDWEST THIS WEEKEND")
    assert not _ticker_evidence(
        "PARA", "Paramount Global",
        "PARA QUE SIRVE LA NUEVA NORMATIVA EUROPEA")


def test_common_word_ticker_with_financial_proximity_still_links():
    """La sigla suelta de un ticker-palabra vincula con contexto financiero
    cercano, igual que un ticker corto."""
    assert _ticker_evidence("SITE", "SiteOne Landscape Supply, Inc.", "SITE stock rises after upgrade")
    assert _ticker_evidence("SNOW", "Snowflake Inc.", "SNOW beats earnings estimates")
    assert _ticker_evidence("SNOW", "Snowflake Inc.", "Shares of SNOW fell on guidance")


def test_common_word_ticker_with_strong_or_name_evidence_still_links():
    """Cashtag, bolsa y nombre de empresa siguen vinculando sin proximidad."""
    assert _ticker_evidence("SITE", "SiteOne Landscape Supply, Inc.", "$SITE rallies")
    assert _ticker_evidence("SITE", "SiteOne Landscape Supply, Inc.", "SITE (NYSE: SITE) declares dividend")
    assert _ticker_evidence(
        "SITE", "SiteOne Landscape Supply, Inc.",
        "SiteOne Landscape Supply (SITE) reports third quarter results")


def test_common_word_name_token_does_not_grant_name_evidence():
    """Un token de nombre que es palabra comun no basta como nombre: en un
    titular en mayusculas casa con la palabra corriente («ALTO DESEMPLEO»
    contra «Alto» Ingredients). Exige proximidad financiera."""
    assert not _ticker_evidence(
        "ALTO", "Alto Ingredients, Inc.",
        "ALTO DESEMPLEO EN LA REGION DURANTE EL TERCER TRIMESTRE")
    assert not _ticker_evidence(
        "BILL", "BILL Holdings, Inc.",
        "BILL CLINTON SPEAKS AT THE CONVENTION TONIGHT")
    assert not _ticker_evidence(
        "ECHO", "Echo Global Logistics, Inc.",
        "EL ECHO DE LAS PROTESTAS LLEGO A LA CAPITAL")


def test_common_word_name_token_with_financial_proximity_still_links():
    """La palabra comun del nombre vincula como contexto con proximidad
    financiera, y otro token no comun del nombre sigue dando EVIDENCE_NAME."""
    assert _ticker_evidence("ALTO", "Alto Ingredients, Inc.", "ALTO: Alto Ingredients stock rises")
    assert _ticker_evidence("BILL", "BILL Holdings, Inc.", "BILL Holdings reports earnings")
    assert _ticker_evidence("ECHO", "Echo Global Logistics, Inc.", "Echo Global Logistics (ECHO) shares fall")


def test_non_common_name_token_keeps_name_evidence():
    """Un token de nombre que NO es palabra comun sigue dando EVIDENCE_NAME
    sin proximidad (Apple es palabra, pero APPLE no es ticker del catalogo
    y no esta en el conjunto)."""
    assert _ticker_evidence("AAPL", "Apple Inc", "AAPL: Apple unveils a new laptop")
    assert _ticker_evidence("ASML", "ASML Holding NV", "ASML Holding guides higher")


def test_common_word_tickers_set_integrity():
    """Integridad del conjunto (mutantes supervivientes de #6784: quitar SHOP
    o COST pasaban desapercibidos). Cualquier alta/baja de un ticker-palabra
    es una decision explicita que debe reflejarse aqui."""
    from app.services.news_service import _COMMON_WORD_TICKERS
    assert {
        "ACRE", "ALEX", "ALTO", "APPS", "BALL", "BILL", "BLUE", "BOOM", "CAKE", "CALM",
        "CART", "CENT", "CHEF", "COIN", "COLD", "COST", "CUBE", "DASH", "DECK", "DOCS",
        "ECHO", "EXPO", "FARM", "FIVE", "FLEX", "FLUX", "FORM", "FOUR", "GOLF", "GRAB",
        "HALO", "HOME", "HOOD", "JACK", "JAZZ", "KEYS", "KIDS", "LINE", "LITE", "LOAN",
        "MIND", "NEON", "ONTO", "PARA", "PATH", "PAYS", "PENN", "PINS", "PLUG", "PLUS",
        "POOL", "POST", "QUAD", "RAIL", "RICK", "ROCK", "RYAN", "SAFE", "SAIL", "SHOP",
        "SITE", "SNOW", "TEAM", "TECH", "TILE", "TREE", "TRIP", "UNIT", "WASH", "WING",
    } == _COMMON_WORD_TICKERS


def test_market_headlines_recover_recall_with_widened_finance_words():
    """Deuda auditor #6784: titulares tipo mercado perdidos por la exencion
    4+ estrecha. results/profit/premarket valen sueltos; los verbos de
    movimiento exigen una cifra cerca. Diferencial medido (corpus de 20
    titulares tipo mercado): 6/20 -> 15/20 vinculados."""
    assert _ticker_evidence("SNOW", "Snowflake Inc.", "SNOW jumps after results")
    assert _ticker_evidence("SHOP", "Shopify Inc.", "SHOP up 8% premarket")
    assert _ticker_evidence("COST", "Costco Wholesale Corp", "COST JUMPS 5% AS COMP SALES BEAT")
    assert _ticker_evidence("POOL", "Pool Corp", "POOL falls as results disappoint")
    assert _ticker_evidence("POST", "Post Holdings", "POST gains in premarket")
    assert _ticker_evidence("BILL", "BILL Holdings, Inc.", "BILL Holdings reports earnings")
    assert _ticker_evidence("SHOP", "Shopify Inc.", "SHOP cae un 5% en bolsa")


def test_movement_verbs_without_figure_do_not_link_junk():
    """Los verbos de movimiento sin cifra de mercado (% o divisa) cercana NO
    vinculan: son palabras corrientes en titulares ajenos, incluso con
    numeros desnudos (NO-FAV auditor: «TREE FALLS ON 2 HOMES»).
    Diferencial completo: scripts/news_finance_words_differential.py."""
    assert not _ticker_evidence("HOME", "Home Group Inc", "HOME PRICES FALL IN OCTOBER AS SALES SLOW")
    assert not _ticker_evidence("TREE", "LendingTree", "TREE FALLS ON POWER LINE DURING STORM")
    assert not _ticker_evidence("ROCK", "Gibraltar Industries", "ROCK FALLS FROM CLIFF AND INJURES HIKER")
    assert not _ticker_evidence("COST", "Costco Wholesale Corp", "COST OF LIVING RISES AGAIN IN NOVEMBER")
    assert not _ticker_evidence("SHOP", "Shopify Inc.", "SHOP LOCAL CAMPAIGN GAINS MOMENTUM")
    assert not _ticker_evidence("SITE", "SiteOne Landscape Supply, Inc.", "THE SITE COSTS RISE AT THE MINE")
    # Numeros desnudos NO son cifra de mercado:
    assert not _ticker_evidence("TREE", "LendingTree", "TREE FALLS ON 2 HOMES")
    assert not _ticker_evidence("BALL", "Ball Corporation", "BALL DROPS AT 12:00 DURING CEREMONY")
    assert not _ticker_evidence("SNOW", "Snowflake Inc.", "SNOW FALLS ACROSS 12 STATES")


def test_whole_common_name_loses_link_without_proximity():
    """Trade-off ELEGIDO (pin, auditor #6788): cuando todo token del nombre
    es palabra comun o ruido («BILL Holdings») y no hay proximidad
    financiera, el titular no vincula. Se prefiere perder «BILL Holdings
    launches new product» a admitir la palabra comun como nombre."""
    assert not _ticker_evidence("BILL", "BILL Holdings, Inc.", "BILL Holdings launches new product")
    assert _ticker_evidence("BILL", "BILL Holdings, Inc.", "BILL Holdings reports earnings")


def test_non_word_long_ticker_keeps_context_exemption():
    """Los tickers de 4+ letras que NO son palabra comun conservan la
    exencion de contexto (AAPL no es una palabra del diccionario)."""
    assert _ticker_evidence("MSFT", "Microsoft Corporation", "MSFT beats expectations")
    assert _ticker_evidence("ASML", "ASML Holding NV", "ASML order book grows")


def test_detect_ticker_uses_evidence(db):
    _company(db, "AAP", "Advance Auto Parts Inc")
    service = NewsService()
    assert service.detect_ticker(db, "AAP names four candidates for Bihar council polls") is None
    assert service.detect_ticker(db, "Advance Auto Parts (NYSE: AAP) cuts guidance") is not None


def test_detect_ticker_picks_strongest_evidence_and_skips_ties(db):
    _company(db, "A", "Agilent Technologies Inc")
    _company(db, "AAPL", "Apple Inc")
    service = NewsService()
    # «A look at Apple earnings» no debe vincularse a Agilent (sigla de una letra).
    assert service.detect_ticker(db, "A look at Apple earnings this week") is None
    got = service.detect_ticker(db, "A look at Apple (NASDAQ: AAPL) earnings this week")
    assert got is not None and got.ticker == "AAPL"
    # Cashtag gana al contexto.
    _company(db, "IBM", "International Business Machines")
    got = service.detect_ticker(db, "IBM stock steady while $AAPL rallies")
    assert got is not None and got.ticker == "AAPL"
    # Empate en el nivel mas alto: ninguna.
    assert service.detect_ticker(db, "$AAPL and $IBM both up") is None


def test_cornerback_headline_does_not_link_to_chubb():
    """Caso real 19 oct 2026: «CB Target» (cornerback, fútbol americano) se
    vinculó a Chubb (CB) por la palabra «target» en proximidad."""
    assert not _ticker_evidence(
        "CB", "Chubb Limited",
        "Tennessee Football 2028 In-State CB Target Jermaine Cobbins Visits for Third Saturday in October")
    assert not _ticker_evidence("CB", "Chubb Limited", "CB target practice scheduled for Saturday")


def test_price_target_phrase_still_counts_as_context():
    assert _ticker_evidence("CB", "Chubb Limited", "CB price target raised at Wells")
    assert _ticker_evidence("CB", "Chubb Limited", "Elevan el precio objetivo de CB")
    # Locuciones de analista reales (objeción del auditor, 19 oct 2026):
    assert _ticker_evidence("CB", "Chubb Limited", "Wells Fargo raises CB target price to $300")
    assert _ticker_evidence("CB", "Chubb Limited", "CB target price raised")
    assert _ticker_evidence("CB", "Chubb Limited", "Jefferies sets CB target at $280")


def test_cpt_visa_headline_does_not_link_to_camden():
    """La sigla CPT de visado estudiantil no vincula con Camden (REIT)."""
    assert not _ticker_evidence("CPT", "Camden Property Trust", "New CPT rules for international students")
    assert _ticker_evidence("CPT", "Camden Property Trust", "Camden Property Trust reports Q3 results")
    assert _ticker_evidence("CPT", "Camden Property Trust", "CPT Camden Property apartments REIT raises dividend")
    # Titular que empieza por la sigla suelta: indistinguible de la etiqueta
    # pegada de ingesta (mismo criterio conservador que AENA); se pierde ese
    # titular y se conserva la cobertura que nombra a la empresa.
    assert not _ticker_evidence("CPT", "Camden Property Trust", "CPT apartments REIT raises dividend")


def test_cpt_shares_verb_is_not_reit_context():
    assert not _ticker_evidence("CPT", "Camden Property Trust", "She shares her CPT experience for F-1 students")


# ---------------------------------------------------------------------------
# PR-D (corregido): palabra-marca unica = SOLO el primer token distintivo del
# nombre legal y SOLO si no es palabra frecuente del ingles (o excepcion de
# marca sin otro significado). Sonda del auditor 3-dic-2026: 11 falsos/15.
# ---------------------------------------------------------------------------

_BRAND_PROBE_FALSE = [
    ("AAL", "American Airlines Group Inc.", "American voters head to polls on Tuesday"),
    ("GM", "General Motors Company", "General strike hits ports"),
    ("FSLR", "First Solar, Inc.", "First quarter growth slows in Europe"),
    ("UAL", "United Airlines Holdings, Inc.", "United Nations warns on climate"),
    ("GPN", "Global Payments Inc.", "Global markets mixed as traders await data"),
    ("NEE", "NextEra Energy, Inc.", "Energy prices rise in Europe"),
    ("ET", "Energy Transfer LP", "Energy prices rise in Europe"),
    ("TGT", "Target Corporation", "Target date funds gain popularity"),
    ("MS", "Morgan Stanley", "Morgan Freeman narrates new film"),
    ("JPM", "JPMorgan Chase & Co.", "Chase the dream: a travel guide"),
    ("ROST", "Ross Stores, Inc.", "Stores close across the high street"),
    ("COST", "Costco Wholesale Corporation", "Wholesale prices drop"),
    ("DIS", "The Walt Disney Company", "Walt Whitman reading tonight"),
    # Apellido que es marca pero tambien persona: no se exceptúa (igual que
    # morgan/walt); la frase «Ford Motor» o el ticker con evidencia siguen citando.
    ("F", "Ford Motor Company", "Ford unveils a new truck"),
]

_BRAND_PROBE_TRUE = [
    ("TSLA", "Tesla Inc", "Tesla deliveries fall short"),
    ("NVDA", "NVIDIA Corporation", "Nvidia unveils new chip"),
    ("AMZN", "Amazon.com Inc", "Amazon orders 120 more Blue Origin launches"),
    ("AAPL", "Apple Inc", "Apple unveils a new laptop"),
    ("MSFT", "Microsoft Corporation", "Microsoft unveils new Copilot features"),
    # Trade-off aceptado (main/auditor 3-dic-2026): «apple» y «snowflake».
    ("AAPL", "Apple Inc", "Apple pie recipe"),
    ("SNOW", "Snowflake Inc.", "Snowflake patterns on windows"),
    # Frontera len>=4: marcas de 4 letras tambien citan («Ikea»).
    ("IKEA", "IKEA Group AB", "Ikea launches new furniture line"),
    # «verizon» esta en el top-10k por la propia marca (sin otro significado
    # real): excepcion aprobada como follow-up del FAV de #6793.
    ("VZ", "Verizon Communications Inc.", "Verizon outage hits users"),
]


@pytest.mark.parametrize("ticker,name,title", _BRAND_PROBE_FALSE)
def test_dictionary_name_word_does_not_cite(ticker, name, title):
    company = Company(ticker=ticker, name=name)
    assert not company_mentioned(company, title, _ticker_evidence)


@pytest.mark.parametrize("ticker,name,title", _BRAND_PROBE_TRUE)
def test_brand_name_word_cites(ticker, name, title):
    company = Company(ticker=ticker, name=name)
    assert company_mentioned(company, title, _ticker_evidence)


def test_second_distinctive_token_does_not_cite_alone():
    """Solo el PRIMER token distintivo: «Zylophone» de «American Zylophone»
    no vale suelto (mata el mutante que acepta cualquier palabra del nombre)."""
    company = Company(ticker="AMZY", name="American Zylophone Corp")
    assert not company_mentioned(company, "Zylophone demand cools", _ticker_evidence)


def test_brand_exceptions_are_minimal_and_frequent():
    """Las excepciones de marca deben estar en la lista de frecuentes (si no,
    la excepcion sobra) y ser exactamente las documentadas."""
    from app.services.ticker_news_lane import _BRAND_NAME_WORDS

    assert {"amazon", "apple", "expedia", "microsoft", "nvidia", "paypal", "verizon"} == _BRAND_NAME_WORDS
    assert all(word in FREQUENT_ENGLISH_WORDS for word in _BRAND_NAME_WORDS)
