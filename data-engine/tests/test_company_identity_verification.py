"""Doble coincidencia SEC + proveedor para abrir ficha de un ticker desconocido."""

from app.services.company_identity_verification import (
    compare_identities,
    is_us_exchange,
    names_compatible,
    sec_identity_mismatch,
)

BWMX_SEC = {"cik_str": 1823744, "ticker": "BWMX", "title": "Betterware de Mexico, S.A.P.I. de C.V."}
BWMX_PROVIDER = {
    "ticker": "BWMX",
    "name": "Betterware de Mexico SAPI de CV",
    "exchange": "NASDAQ NMS - GLOBAL MARKET",
    "country": "MX",
    "currency": "USD",
}


def test_double_match_verifies_bwmx():
    verdict = compare_identities("BWMX", BWMX_SEC, BWMX_PROVIDER)
    assert verdict.verified is True
    assert verdict.reasons == []
    assert verdict.sec["cik"] == "1823744"
    assert verdict.provider["exchange"] == "NASDAQ NMS - GLOBAL MARKET"


def test_negative_sec_has_no_record():
    verdict = compare_identities("BWMX", None, BWMX_PROVIDER)
    assert verdict.verified is False
    assert any(r.startswith("sec_sin_registro") for r in verdict.reasons)


def test_negative_provider_has_no_profile():
    verdict = compare_identities("BWMX", BWMX_SEC, {})
    assert verdict.verified is False
    assert any(r.startswith("proveedor_sin_perfil") for r in verdict.reasons)


def test_negative_name_mismatch():
    # El proveedor conoce el símbolo como otro emisor: jamás se adopta.
    provider = {**BWMX_PROVIDER, "name": "Almonty Industries Inc"}
    verdict = compare_identities("BWMX", BWMX_SEC, provider)
    assert verdict.verified is False
    assert any(r.startswith("nombre_no_coincide") for r in verdict.reasons)


def test_negative_non_us_market():
    # Cotiza en bolsa no estadounidense: la SEC no puede contrastarla.
    provider = {**BWMX_PROVIDER, "exchange": "BOLSA MEXICANA DE VALORES"}
    verdict = compare_identities("BWMX", BWMX_SEC, provider)
    assert verdict.verified is False
    assert any(r.startswith("mercado_no_sec") for r in verdict.reasons)


def test_negative_currency_missing_is_never_assumed():
    # Sin divisa declarada no se crea la ficha: la moneda nunca se inventa (N/D).
    provider = {**BWMX_PROVIDER, "currency": ""}
    verdict = compare_identities("BWMX", BWMX_SEC, provider)
    assert verdict.verified is False
    assert any(r.startswith("moneda_desconocida") for r in verdict.reasons)


def test_negative_ticker_mismatch():
    sec = {**BWMX_SEC, "ticker": "BWMX2"}
    verdict = compare_identities("BWMX", sec, BWMX_PROVIDER)
    assert verdict.verified is False
    assert any(r.startswith("ticker_no_coincide") for r in verdict.reasons)


def test_name_compatibility_rules():
    assert names_compatible("Betterware de Mexico, S.A.P.I. de C.V.", "Betterware de Mexico SAPI de CV")
    assert names_compatible("Apple Inc.", "APPLE INC")
    # La clase de acción no rompe la compatibilidad: "class" no es distintivo de emisor aquí,
    # el lado corto («alphabet») está contenido en el largo.
    assert names_compatible("Alphabet Inc.", "Alphabet Inc Class A")
    assert not names_compatible("Almirall SA", "Almonty Industries Inc")
    assert not names_compatible("", "Anything Inc")
    assert not names_compatible("AB SA", "AC SA")


def test_us_exchange_detection():
    assert is_us_exchange("NASDAQ NMS - GLOBAL MARKET")
    assert is_us_exchange("NEW YORK STOCK EXCHANGE, INC.")
    assert not is_us_exchange("BOLSA MEXICANA DE VALORES")
    assert not is_us_exchange("LONDON STOCK EXCHANGE")
    assert not is_us_exchange(None)


def test_single_token_legit_names_never_fail_identity():
    # Regresión medida por el auditor en #6415 v2: rechazar «1 token vs nombre
    # largo» aquí llegaba a TODOS los consumidores (compare_identities,
    # reparación de CIK, sec_ticker, ticker_ambiguo y el camino de retiro) y
    # marcaba como incompatibles fichas legítimas de un token. Estos casos NO
    # deben fallar la identidad jamás.
    assert names_compatible("BERKSHIRE HATHAWAY INC", "Berkshire")
    assert names_compatible("AMAZON COM INC", "Amazon")
    assert names_compatible("Meta Platforms, Inc.", "Meta")
    assert names_compatible("JPMorgan Chase & Co", "JPMorgan")
    assert names_compatible("ROGERS COMMUNICATIONS INC", "Rogers")
    assert names_compatible("Toyota Motor Corp", "Toyota")
    assert names_compatible("Spotify Technology S.A.", "Spotify")
    assert names_compatible("KONINKLIJKE PHILIPS NV", "Philips")
    assert names_compatible("Waste Connections, Inc.", "Waste Connections")
    # Sigla única exacta: las coletillas no cuentan como tokens distintivos.
    assert names_compatible("ASML HOLDING NV", "ASML")
    # Clase de acción tampoco: «class» no es token distintivo de emisor.
    assert names_compatible("Alphabet Inc.", "Alphabet Inc Class A")
    # Riesgo conocido aceptado (documentado en company_identity_verification):
    # un token subconjunto del nombre de un homónimo sigue pasando la guarda.
    assert names_compatible("Santander Consumer USA Holdings Inc", "Santander")


def test_class_suffix_pins_same_issuer_share_classes():
    # Reserva auditor 3 (#6415 v3): sin «class» como coletilla estos pares
    # pasan a incompatibles y una clase de acción del MISMO emisor se
    # rechazaría en refrescos legítimos.
    assert names_compatible("Liberty Media Corp", "Liberty Class A")
    assert names_compatible("Zeta Global Holdings", "Zeta Class A Holdings")


def test_short_token_no_principal_solo_hasta_4_letras_q5():
    """Borde del límite, fijado (gap Q5 del auditor): 5+ letras ya no es
    sigla ambigua aunque sea un token no principal; pasa por subconjunto."""
    from app.services.company_identity_verification import sec_identity_mismatch
    assert sec_identity_mismatch(
        company_name="Zenit", exchange="BME", sec_entity_name="Acme Zenit Corp"
    ) is None
    # y con 4 letras no principal sigue rechazando
    assert sec_identity_mismatch(
        company_name="AI", exchange="BME", sec_entity_name="C3.ai, Inc."
    ) is not None


def test_short_token_lado_inverso_no_rechaza_q6():
    """Lado inverso pineado (gap Q6 del auditor): la razón social SEC corta
    dentro del nombre largo de la ficha no es objeción («IBM Corp» casa con
    la ficha «IBM International Holdings»); y «IBM»/«IBM Corp» relacionados."""
    from app.services.company_identity_verification import (
        sec_identity_mismatch,
        sec_name_related_to_card,
    )
    assert sec_identity_mismatch(
        company_name="IBM International Holdings", exchange="BME", sec_entity_name="IBM Corp"
    ) is None
    assert sec_name_related_to_card("IBM Corp", "IBM") is True


def test_q6_pin_related_token_ambiguo_en_ambas_direcciones():
    """Pin fino del mutante Q6 (auditor 2, backlog #6662): la sigla-token
    ambigua queda rechazada en AMBAS direcciones del helper, no solo como
    ficha corta dentro de la razón social SEC."""
    from app.services.company_identity_verification import sec_name_related_to_card
    assert sec_name_related_to_card("AI", "C3.ai, Inc.") is False
    assert sec_name_related_to_card("C3.ai, Inc.", "AI") is False
    assert sec_name_related_to_card("IT", "Illinois Tool Works Inc.") is False
    assert sec_name_related_to_card("Illinois Tool Works Inc.", "IT") is False
    # Y el legítimo sigue pasando en ambas direcciones
    assert sec_name_related_to_card("Banco Bilbao Vizcaya Argentaria, S.A.", "BBVA") is True
    assert sec_name_related_to_card("BBVA", "Banco Bilbao Vizcaya Argentaria, S.A.") is True


def test_generic_sector_tokens_do_not_prove_identity():
    # Homonimo real de prod (piloto, simulacion #6415): «real estate» llevo a
    # LRE (Lar Espana, BME) los hechos SEC de LEAD REAL ESTATE CO LTD.
    assert not names_compatible("LEAD REAL ESTATE CO LTD", "Lar España Real Estate SOCIMI, S.A.")
    # Los descriptores genericos solos nunca casan, aunque sean identicos.
    assert not names_compatible("REAL ESTATE CO LTD", "Real Estate Company")
    # «Group»/«holdings» (sufijos legales) tampoco prueban identidad.
    assert not names_compatible("Alfa Group Holdings", "Omega Group Holdings")
    # La identidad la prueban los tokens propios, que siguen mandando.
    assert names_compatible("Blackstone Real Estate Income Trust", "Blackstone Real Estate Income Trust Inc")
    assert names_compatible("Home Real Estate Co", "Home Real Estate")
    assert names_compatible("Lar España Real Estate SOCIMI, S.A.", "LAR ESPANA REAL ESTATE SOCIMI SA")


def test_sec_identity_mismatch_detects_lead_real_estate_case():
    problem = sec_identity_mismatch(
        company_name="Lar España Real Estate SOCIMI, S.A.",
        exchange="BME",
        sec_entity_name="Lead Real Estate Co Ltd",
    )
    assert problem is not None and "Lead Real Estate" in problem


def test_quitar_genericos_no_hace_mas_permisivo_el_subconjunto():
    """Auditor #6924: un nombre con «real estate» + UN token propio no casa
    con un homonimo que solo comparte ese token (falso aceptado)."""
    assert not names_compatible("Alpha Real Estate", "Alpha Mining Corp")
    assert not names_compatible("Zeta Estate Holdings", "Zeta Foods")
    assert not names_compatible("Real Estate Alpha SA", "Alpha Therapeutics Inc")
    assert not names_compatible("Prime Real Estate", "Prime Bank")
    # Simetria y mismo conjunto de genericos en ambos lados: casa.
    assert not names_compatible("Alpha Mining Corp", "Alpha Real Estate")
    assert names_compatible("Alpha Real Estate", "Alpha Real Estate Inc")
    assert names_compatible("Alpha Real Estate", "Alpha Real Estate Trust")


def test_lista_de_descriptores_genericos_esta_pineada():
    from app.services.company_identity_verification import _GENERIC_DESCRIPTORS

    assert {"real", "estate"} == _GENERIC_DESCRIPTORS
