"""Reglas puras de la comunidad de tesis: visibilidad, pago preparado,
adopción (quién lee el texto completo) y corrección de PER con tolerancia."""

import pytest

from app.services.community_thesis_rules import (
    can_read_full,
    can_see_in_feed,
    correction_fingerprint,
    extract_per_claims,
    looks_like_ticker,
    per_correction_needed,
    validate_community_ticker,
    validate_visibility_price,
)


def test_paid_requires_price_and_caps_it():
    assert validate_visibility_price("paid", 900) == ("paid", 900)
    with pytest.raises(ValueError):
        validate_visibility_price("paid", None)
    with pytest.raises(ValueError):
        validate_visibility_price("paid", 0)
    with pytest.raises(ValueError):
        validate_visibility_price("paid", 100_001)


def test_private_and_public_drop_price():
    assert validate_visibility_price("private", 900) == ("private", None)
    assert validate_visibility_price("public", None) == ("public", None)
    with pytest.raises(ValueError):
        validate_visibility_price("friends", None)


def test_who_reads_full_text():
    assert can_read_full("private", is_owner=True, has_entitlement=False)
    assert not can_read_full("private", is_owner=False, has_entitlement=True)
    assert can_read_full("public", is_owner=False, has_entitlement=False)
    # De pago sin derecho no se lee: el checkout preparado no concede nada.
    assert not can_read_full("paid", is_owner=False, has_entitlement=False)
    assert can_read_full("paid", is_owner=False, has_entitlement=True)


def test_feed_visibility():
    assert can_see_in_feed("public", is_owner=False)
    assert can_see_in_feed("paid", is_owner=False)
    assert not can_see_in_feed("private", is_owner=False)
    assert can_see_in_feed("private", is_owner=True)


def test_extract_per_claims_spanish_and_english():
    assert extract_per_claims("Cotiza a un PER de 12,5x, barato.") == [12.5]
    assert extract_per_claims("P/E 18 and price-to-earnings of 9") == [18.0, 9.0]
    assert extract_per_claims("Sin múltiplos aquí.") == []
    # Un año no es un múltiplo: «PER en 2024» no afirma un PER de 202.
    assert extract_per_claims("El PER en 2024 era alto.") == []
    assert extract_per_claims("PER de 2024,5 en el titular.") == []


def test_per_correction_tolerance_and_missing_actual():
    assert per_correction_needed(12.5, 20.0)
    assert not per_correction_needed(19.0, 20.0)
    # Sin PER calculado nunca se inventa la corrección.
    assert not per_correction_needed(12.5, None)


def test_correction_fingerprint_is_idempotent_and_scoped():
    assert correction_fingerprint(1, "per_mismatch", "v1:12.5") == \
        correction_fingerprint(1, "per_mismatch", "v1:12.5")
    assert correction_fingerprint(1, "per_mismatch", "v1:12.5") != \
        correction_fingerprint(2, "per_mismatch", "v1:12.5")


def test_extract_per_claims_con_ano_de_referencia():
    # El año califica el múltiplo; no es el múltiplo ni lo tapa.
    assert extract_per_claims("Cotiza a un PER 2025E de 18x.") == [18.0]
    assert extract_per_claims("El PER en 2024 era de 30 veces.") == [30.0]
    assert extract_per_claims("El PER en 2024 era alto.") == []


def test_extract_per_claim_excerpts_cita_la_frase():
    from app.services.community_thesis_rules import extract_per_claim_excerpts

    text = ("La historia del banco es larga y aburrida. "
            "Hoy cotiza a un PER de 8x, barato para su foso. "
            "El dividendo también ayuda.")
    claims = extract_per_claim_excerpts(text)
    assert claims == [(8.0, "Hoy cotiza a un PER de 8x, barato para su foso.")]


def test_ticker_inventado_o_nombre_no_se_guarda_como_empresa():
    # «ZZZZNOPE» y el nombre de la empresa no son símbolos: antes se
    # guardaban tal cual y la tesis quedaba ligada a una empresa falsa.
    for raw in ("ZZZZNOPE", "Apple Inc", "AAPL US", "¡AAPL!"):
        assert not looks_like_ticker(raw)
        with pytest.raises(ValueError, match="no parece un símbolo"):
            validate_community_ticker(raw)
    for raw, expected in ((" san.mc ", "SAN.MC"), ("BRK.B", "BRK.B"),
                          ("NOVO-B.CO", "NOVO-B.CO"), ("^IBEX", "^IBEX"),
                          ("BTC-USD", "BTC-USD"), ("EURUSD=X", "EURUSD=X")):
        assert validate_community_ticker(raw) == expected
    assert validate_community_ticker("") is None
    assert validate_community_ticker(None) is None
