"""La estructura de mercado se declara; nunca se infiere de margenes, sector o tipo."""

from types import SimpleNamespace

from app.services.moat_profile import MARKET_STRUCTURE_LABELS, market_structure


def company(**overrides):
    fields = dict(
        company_type="standard", valuation_model="standard_dcf", sector="Technology", factor_tags=[]
    )
    return SimpleNamespace(**(fields | overrides))


def test_declared_tags_map_to_structures():
    assert market_structure(company(factor_tags=["monopoly"]))[0] == "monopoly"
    assert market_structure(company(factor_tags=["quasi_monopoly"]))[0] == "monopoly"
    assert market_structure(company(factor_tags=["oligopoly"]))[0] == "oligopoly"
    assert market_structure(company(factor_tags=["competitive"]))[0] == "competitive"
    assert market_structure(company(factor_tags=["fragmented"]))[0] == "competitive"


def test_no_declared_tag_is_unknown_never_inferred():
    # Mutante: aceptar sector, company_type o valuation_model como fuente
    # (inferir desde metadatos financieros) tumba este test.
    assert market_structure(company())[0] == "unknown"
    assert market_structure(company(sector="Financials"))[0] == "unknown"
    assert market_structure(company(company_type="bank"))[0] == "unknown"
    assert market_structure(company(valuation_model="standard_dcf", factor_tags=["growth"]))[0] == "unknown"
    assert market_structure(company(factor_tags=[]))[0] == "unknown"
    assert market_structure(company(factor_tags=None))[0] == "unknown"


def test_unknown_declares_what_is_missing():
    structure, basis = market_structure(company())
    assert structure == "unknown"
    assert "no consta" in basis.lower()
    assert MARKET_STRUCTURE_LABELS["unknown"]


def test_basis_names_the_declared_tag():
    structure, basis = market_structure(company(factor_tags=["oligopoly"]))
    assert structure == "oligopoly"
    assert "oligopoly" in basis
    assert MARKET_STRUCTURE_LABELS[structure]


def test_multiple_declared_tags_resolve_deterministically():
    # Orden alfabetico del tag, no orden de llegada: mismo input, mismo resultado.
    a = market_structure(company(factor_tags=["oligopoly", "monopoly"]))[0]
    b = market_structure(company(factor_tags=["monopoly", "oligopoly"]))[0]
    assert a == b == "monopoly"


def test_tag_matching_is_case_insensitive_and_ignores_unknown_tokens():
    assert market_structure(company(factor_tags=["MONOPOLY"]))[0] == "monopoly"
    assert market_structure(company(factor_tags=["monopolio", "competitive"]))[0] == "competitive"


def test_moat_service_result_carries_market_structure_block():
    # Cableado: el resultado del servicio expone la estructura declarada con
    # su etiqueta y su base. Mutante: quitar el bloque en moat_service -> rojo.
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "app" / "services" / "moat_service.py").read_text()
    assert 'result["market_structure"]' in src
    assert "MARKET_STRUCTURE_LABELS[structure]" in src
    assert "market_structure(company)" in src
