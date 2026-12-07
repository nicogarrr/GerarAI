"""La taxonomia fina es editorial: mapea solo a categorias existentes y declara lo ambiguo."""

from app.services.moat_classification import classify_result
from app.services.moat_subtype_taxonomy import (
    MOAT_SUBTYPES,
    SUBTYPE_DOMAINS,
    SUBTYPES_VERSION,
    UNMAPPED_SUBTYPES,
    subtypes_for_category,
)
from app.valuation.moat_framework import MOAT_CATEGORIES


def test_every_subtype_maps_to_an_existing_scorable_category():
    # Mutante: una categoria madre inventada (no esta en MOAT_CATEGORIES) tumba
    # este test; la capa editorial nunca amplia el enum puntuable.
    for subtype_id, (_, category, _) in MOAT_SUBTYPES.items():
        assert category in MOAT_CATEGORIES, subtype_id


def test_subtype_ids_are_unique_and_domains_belong_to_the_closed_set():
    ids = list(MOAT_SUBTYPES)
    assert len(ids) == len(set(ids))
    for _, _, domain in MOAT_SUBTYPES.values():
        assert domain in SUBTYPE_DOMAINS


def test_mapped_and_unmapped_are_disjoint_and_unmapped_carry_a_reason():
    assert not (set(MOAT_SUBTYPES) & set(UNMAPPED_SUBTYPES))
    for subtype_id, reason in UNMAPPED_SUBTYPES.items():
        assert reason.strip(), subtype_id


def test_subtypes_for_category_is_sorted_and_empty_is_explicit():
    switching = subtypes_for_category("switching_costs")
    assert len(switching) >= 5
    assert [item["id"] for item in switching] == sorted(item["id"] for item in switching)
    for item in switching:
        assert item["domain_label"] == SUBTYPE_DOMAINS[item["domain"]]
    # Categoria desconocida: lista vacia explicita, no error.
    assert subtypes_for_category("category_that_does_not_exist") == []


def test_classify_result_carries_editorial_layer_for_every_result_category():
    result = {
        "moats": [{"type": "switching_costs", "strength": 50}, {"type": "intangible_assets", "strength": 30}],
        "unevaluated_moats": [{"type": "network_effects", "strength": None}],
    }
    out = classify_result(result)
    layer = out["editorial_subtypes"]
    assert layer["version"] == SUBTYPES_VERSION
    assert layer["domains"] == SUBTYPE_DOMAINS
    # TODAS las categorias del resultado aparecen: evaluadas y no evaluadas.
    assert set(layer["by_category"]) == {"switching_costs", "intangible_assets", "network_effects"}
    assert len(layer["by_category"]["switching_costs"]) >= 5
    assert all(item["domain"] in SUBTYPE_DOMAINS for item in layer["by_category"]["switching_costs"])
    assert layer["unmapped"] == UNMAPPED_SUBTYPES
    assert layer["domains"] == SUBTYPE_DOMAINS
    # La capa no toca el score ni el contrato existente.
    assert out["moats"][0]["strength"] == 50
    assert "nico_mapping" in out and "nico_classification" in out["moats"][0]


def test_result_without_categories_gets_empty_layer_not_an_error():
    out = classify_result({"moats": [], "unevaluated_moats": []})
    assert out["editorial_subtypes"]["by_category"] == {}


# Tabla fijada: reasignar un subtipo a otra categoria (aunque sea valida)
# tumba este test. La correspondencia es editorial y se revisa a ojo.
PINNED_SUBTYPE_CATEGORY = {
    "brand_trust": "intangible_assets",
    "capex_entry_barrier": "capital_intensity_barrier",
    "capex_knowhow_scale": "scale_economies",
    "compliance_advantage": "regulatory_barriers",
    "concession_license": "regulatory_barriers",
    "content_rights": "intangible_assets",
    "cost_of_capital": "cost_advantage",
    "data_workflow_lockin": "switching_costs",
    "de_facto_standard": "network_effects",
    "default_os_gateway": "ecosystem_lock-in",
    "design_in_qualification": "switching_costs",
    "direct_network": "network_effects",
    "distribution_control": "distribution",
    "ecosystem_complements": "ecosystem_lock-in",
    "float_advantage": "cost_advantage",
    "format_lock_in": "switching_costs",
    "government_contracting": "regulatory_barriers",
    "habit_default": "switching_costs",
    "installed_base_consumables": "switching_costs",
    "interoperability_hub": "network_effects",
    "ip_choke_point": "intangible_assets",
    "learning_curve": "cost_advantage",
    "long_term_contracts": "switching_costs",
    "negative_working_capital": "cost_advantage",
    "operational_excellence": "cost_advantage",
    "permits_rights_of_way": "regulatory_barriers",
    "preferential_input_access": "cost_advantage",
    "procurement_inertia": "switching_costs",
    "proprietary_data": "data_advantage",
    "regulated_standards": "regulatory_barriers",
    "reputation_reviews": "intangible_assets",
    "scope_economies": "scale_economies",
    "service_field_network": "distribution",
    "suite_bundling": "switching_costs",
    "supply_chain_control": "distribution",
    "training_org_change": "switching_costs",
    "two_sided_network": "network_effects",
    "unit_scale_economies": "scale_economies",
    "yield_advantage": "cost_advantage",
}


def test_subtype_category_mapping_is_pinned():
    actual = {subtype_id: category for subtype_id, (_, category, _) in MOAT_SUBTYPES.items()}
    assert actual == PINNED_SUBTYPE_CATEGORY


def test_mutating_the_result_never_corrupts_module_globals():
    out = classify_result({"moats": [{"type": "switching_costs", "strength": 50}], "unevaluated_moats": []})
    layer = out["editorial_subtypes"]
    layer["unmapped"]["custom_one_off"] = "corrompido"
    layer["domains"]["demanda"] = "corrompido"
    layer["by_category"]["switching_costs"].clear()
    assert UNMAPPED_SUBTYPES["custom_one_off"] != "corrompido"
    assert SUBTYPE_DOMAINS["demanda"] == "Demanda"
    # Una segunda llamada devuelve la capa intacta.
    out2 = classify_result({"moats": [{"type": "switching_costs", "strength": 50}], "unevaluated_moats": []})
    assert out2["editorial_subtypes"]["by_category"]["switching_costs"] != []
