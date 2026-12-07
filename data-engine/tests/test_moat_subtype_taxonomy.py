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
    assert layer["unmapped"] is UNMAPPED_SUBTYPES
    # La capa no toca el score ni el contrato existente.
    assert out["moats"][0]["strength"] == 50
    assert "nico_mapping" in out and "nico_classification" in out["moats"][0]


def test_result_without_categories_gets_empty_layer_not_an_error():
    out = classify_result({"moats": [], "unevaluated_moats": []})
    assert out["editorial_subtypes"]["by_category"] == {}
