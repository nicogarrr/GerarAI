"""Falsos positivos de relevancia: clase hermana y homónimos.

BRK.A salía en la ficha de BRK.B y GOOG/Class C en la de GOOGL porque el
token del emisor citaba igual para todas sus clases; el río Ebro citaba
a Ebro Foods por el token «Ebro» (y «Whole Foods» por «Foods»). La regla
es general —forma del ticker/nombre y forma geográfica—, sin mapa por
ticker: vale igual para BF.A/BF.B o FOX/FOXA.
"""

from app.services.news_relevance import (
    company_is_central,
    company_is_relevant,
    headline_cites_company,
    headline_place_only,
    headline_sibling_class_only,
)

BRK_B = ("BRK.B", "Berkshire Hathaway Inc.")
GOOGL = ("GOOGL", "Alphabet Inc. Class A")
GOOG = ("GOOG", "Alphabet Inc. Class C")
EBRO = ("EBRO", "Ebro Foods, S.A.")


def test_brk_a_no_cita_en_la_ficha_de_brk_b():
    for headline in (
        "BRK.A shares top $700,000 for the first time",
        "Berkshire Hathaway Class A shares hit a record",
        "Berkshire Hathaway clase A supera los 700.000 dólares",
        # Etiqueta de feed de BRK.B pegada delante de la noticia de BRK.A.
        "BRK.B: BRK.A shares top $700,000",
    ):
        assert headline_sibling_class_only(*BRK_B, headline), headline
        assert not headline_cites_company(*BRK_B, headline), headline
        assert not company_is_relevant(*BRK_B, headline=headline, summary=""), headline


def test_brk_b_y_el_emisor_sin_clase_siguen_citando():
    for headline in (
        "BRK.B shares rise after Berkshire earnings",
        "Berkshire Hathaway Class B shares rise",
        # Ambas clases nombradas: vale para las dos fichas.
        "Berkshire Hathaway Class A and B shares rise after earnings",
        # Hecho del emisor sin especificar clase: vale para todas.
        "Berkshire Hathaway earnings beat estimates",
        # Raíz desnuda ambigua entre clases: no excluye.
        "BRK shares rise on Berkshire earnings",
    ):
        assert not headline_sibling_class_only(*BRK_B, headline), headline
        assert headline_cites_company(*BRK_B, headline), headline


def test_goog_y_googl_no_se_cruzan():
    for company, headline in (
        (GOOGL, "Alphabet Class C shares rise after earnings"),
        (GOOGL, "GOOG shares rise as Alphabet unveils Gemini"),
        (GOOG, "Alphabet Class A shares rise after earnings"),
        (GOOG, "GOOGL shares rise as Alphabet unveils Gemini"),
    ):
        assert headline_sibling_class_only(*company, headline), headline
        assert not headline_cites_company(*company, headline), headline


def test_alphabet_sin_clase_o_con_ambas_cita_en_las_dos():
    for company in (GOOGL, GOOG):
        assert headline_cites_company(
            *company, "Alphabet earnings beat, guidance raised")
        assert headline_cites_company(
            *company, "GOOGL and GOOG shares rise after Alphabet earnings")
    assert headline_cites_company(*GOOGL, "Alphabet Class A shares rise")
    assert headline_cites_company(*GOOG, "Alphabet Class C shares rise")


def test_sin_clase_en_el_nombre_hace_falta_cita_fuerte_de_la_cotizacion():
    # Nombre sin clase declarada: «NASDAQ: GOOG» especifica la otra
    # cotización y excluye; «GOOG shares» a secas podría ser otro emisor
    # y no basta para excluir la noticia del emisor.
    sin_clase = ("GOOGL", "Alphabet Inc.")
    assert headline_sibling_class_only(
        *sin_clase, "Alphabet (NASDAQ: GOOG) shares rise after earnings")
    assert not headline_cites_company(
        *sin_clase, "Alphabet (NASDAQ: GOOG) shares rise after earnings")
    assert not headline_sibling_class_only(
        *sin_clase, "GOOG shares rise as Alphabet unveils Gemini")


def test_otras_clases_por_forma_no_por_mapa():
    # Sufijo de clase y raíz con letra de clase, sin casos especiales.
    assert headline_sibling_class_only(
        "BF.B", "Brown-Forman Corporation Class B", "BF.A shares hit a record")
    assert headline_sibling_class_only(
        "FOXA", "Fox Corporation Class A", "FOX shares rise after Fox earnings")
    assert headline_sibling_class_only(
        "HEI", "Heico Corporation", "HEI.A shares rise after Heico earnings")


def test_resumen_protagonista_de_la_clase_hermana_no_es_relevante():
    headline = "Gemini model unveiled at developer event"
    hermana = (
        "Alphabet Class C shares rose after the event. Alphabet said the "
        "model ships this year and Alphabet raised guidance."
    )
    propia = hermana.replace("Class C", "Class A")
    assert not company_is_relevant(*GOOGL, headline=headline, summary=hermana)
    assert company_is_relevant(*GOOGL, headline=headline, summary=propia)


def test_clase_hermana_no_es_central_para_abrir_revision():
    assert not company_is_central(
        *BRK_B,
        headline="BRK.A shares top $700,000",
        text="Berkshire Hathaway. Berkshire. Berkshire Hathaway Class A.",
    )
    assert company_is_central(
        *BRK_B,
        headline="Berkshire Hathaway earnings beat estimates",
        text="Berkshire Hathaway reported results.",
    )


def test_rio_ebro_no_cita_a_ebro_foods():
    for headline in (
        "El río Ebro se desborda a su paso por Zaragoza",
        "La crecida del Ebro obliga a evacuar varios pueblos",
        "El Ebro baja con fuerza tras las lluvias",
        "El Ebro, a su paso por Zaragoza, supera el nivel de alerta",
        "Ebro River floods force evacuations in Spain",
        "La cuenca del Ebro registra el mayor caudal en una década",
    ):
        assert not headline_cites_company(*EBRO, headline), headline
        assert headline_place_only(*EBRO, headline), headline
        assert not company_is_relevant(*EBRO, headline=headline, summary=""), headline


def test_ebro_foods_y_su_ticker_siguen_citando():
    for headline in (
        "Ebro Foods presenta resultados y eleva el dividendo",
        "Las acciones de EBRO suben en bolsa tras presentar resultados",
    ):
        assert headline_cites_company(*EBRO, headline), headline
        assert not headline_place_only(*EBRO, headline), headline


def test_palabra_generica_del_nombre_no_cita_suelta():
    # «Foods»/«Property»/«Trust» solos citan a cualquiera; la frase
    # completa y el token distintivo siguen citando.
    assert not headline_cites_company(*EBRO, "Whole Foods Market shares rise")
    assert not headline_cites_company(
        "CPT", "Camden Property Trust", "Property prices rise in the US")
    assert headline_cites_company(
        "CPT", "Camden Property Trust", "Camden Property Trust raises guidance")


def test_toponimo_en_espanol_no_cita_al_banco():
    san = ("SAN", "Banco Santander")
    for headline in (
        "La ciudad de Santander aprueba el presupuesto municipal",
        "Nuevo restaurante en Santander",
        "Santander, Cantabria, acoge un festival de música",
    ):
        assert not headline_cites_company(*san, headline), headline
        assert headline_place_only(*san, headline), headline
    assert headline_cites_company(*san, "Banco Santander gana un 10% más")
    assert headline_cites_company(*san, "Santander eleva el dividendo")


def test_hidronimo_en_ingles_no_cita_a_amazon():
    amzn = ("AMZN", "Amazon.com Inc.")
    assert not headline_cites_company(
        *amzn, "Amazon River floods force evacuations")
    assert headline_cites_company(*amzn, "Amazon earnings beat estimates")
