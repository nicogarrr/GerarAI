"""Taxonomia editorial fina de subtipos de foso. Capa editorial, no puntua.

Curacion propia: cada subtipo etiqueta UNA categoria puntuable de
``moat_framework.MOAT_CATEGORIES`` cuando la correspondencia es inequivoca, y
agrupa las categorias en dominios (demanda, suministro, legal, red,
financiero). Lo ambiguo se declara en ``UNMAPPED_SUBTYPES`` con su motivo y NO
se asigna: forzar una categoria dudosa seria inventar una lectura que la
evidencia no sostiene. Nada aqui modifica el score, el agregado ni la
persistencia: es vocabulario para leer el resultado, no evidencia nueva.
"""

from copy import deepcopy

SUBTYPE_DOMAINS = {
    "demanda": "Demanda",
    "suministro": "Suministro",
    "legal": "Legal",
    "red": "Red",
    "financiero": "Financiero",
}

#: id -> (etiqueta ES, categoria puntuable madre, dominio). Solo
#: correspondencias inequivocas; el resto va a UNMAPPED_SUBTYPES.
MOAT_SUBTYPES: dict[str, tuple[str, str, str]] = {
    # Red
    "direct_network": ("Efectos de red directos", "network_effects", "red"),
    "two_sided_network": ("Red de dos caras", "network_effects", "red"),
    "de_facto_standard": ("Estándar de facto", "network_effects", "red"),
    "interoperability_hub": ("Nodo de interoperabilidad", "network_effects", "red"),
    "ecosystem_complements": ("Complementos de ecosistema", "ecosystem_lock-in", "red"),
    "default_os_gateway": ("Plataforma por defecto", "ecosystem_lock-in", "red"),
    # Demanda: costes de cambio
    "data_workflow_lockin": ("Datos y flujo de trabajo incrustados", "switching_costs", "demanda"),
    "format_lock_in": ("Bloqueo de formato propietario", "switching_costs", "demanda"),
    "habit_default": ("Hábito y opción por defecto", "switching_costs", "demanda"),
    "long_term_contracts": ("Contratos largos o take-or-pay", "switching_costs", "demanda"),
    "procurement_inertia": ("Inercia de compras y listas aprobadas", "switching_costs", "demanda"),
    "suite_bundling": ("Paquete integrado (suite)", "switching_costs", "demanda"),
    "training_org_change": ("Formación y cambio organizativo", "switching_costs", "demanda"),
    "installed_base_consumables": ("Base instalada y consumibles", "switching_costs", "demanda"),
    "design_in_qualification": (
        "Diseño cualificado en el producto del cliente",
        "switching_costs",
        "demanda",
    ),
    # Demanda: intangibles
    "brand_trust": ("Marca y confianza", "intangible_assets", "demanda"),
    "reputation_reviews": ("Reputación y reseñas", "intangible_assets", "demanda"),
    # Suministro: coste
    "learning_curve": ("Curva de aprendizaje", "cost_advantage", "suministro"),
    "yield_advantage": ("Ventaja de rendimiento productivo", "cost_advantage", "suministro"),
    "operational_excellence": ("Excelencia operativa", "cost_advantage", "suministro"),
    "preferential_input_access": ("Acceso preferente a insumos", "cost_advantage", "suministro"),
    # Suministro: escala y distribución
    "unit_scale_economies": ("Economías de escala unitarias", "scale_economies", "suministro"),
    "scope_economies": ("Economías de variedad", "scale_economies", "suministro"),
    "capex_knowhow_scale": ("Escala de capex y know-how", "scale_economies", "suministro"),
    "distribution_control": ("Control del canal de distribución", "distribution", "suministro"),
    "supply_chain_control": ("Control de la cadena de suministro", "distribution", "suministro"),
    "service_field_network": ("Red de servicio de campo", "distribution", "suministro"),
    # Legal
    "concession_license": ("Concesión o licencia", "regulatory_barriers", "legal"),
    "permits_rights_of_way": ("Permisos y derechos de paso", "regulatory_barriers", "legal"),
    "government_contracting": ("Contratación con la administración", "regulatory_barriers", "legal"),
    "regulated_standards": ("Estándares regulados", "regulatory_barriers", "legal"),
    "compliance_advantage": ("Ventaja de cumplimiento normativo", "regulatory_barriers", "legal"),
    "ip_choke_point": ("Punto de estrangulamiento de IP", "intangible_assets", "legal"),
    "content_rights": ("Derechos de contenido", "intangible_assets", "legal"),
    # Financiero (ventaja de coste de financiacion: es coste, no foso aparte)
    "cost_of_capital": ("Ventaja en coste de capital", "cost_advantage", "financiero"),
    "negative_working_capital": ("Capital de trabajo negativo", "cost_advantage", "financiero"),
    "float_advantage": ("Float de primas o depósitos", "cost_advantage", "financiero"),
    # Barrera de entrada por capital
    "capex_entry_barrier": ("Entrada solo con capex masivo", "capital_intensity_barrier", "suministro"),
    # Datos
    "proprietary_data": ("Datos propietarios acumulados", "data_advantage", "suministro"),
}

#: Subtipos conocidos SIN categoria inequivoca: se declaran y no se asignan.
UNMAPPED_SUBTYPES: dict[str, str] = {
    "physical_network_density": "Densidad de red física: admite escala, coste y distribución a la vez.",
    "data_network_effects": "Efectos de red de datos: admite network_effects y data_advantage.",
    "benchmark_pricing_power": "Pricing power de referencia: es síntoma, no mecanismo; lo mide el checklist.",
    "custom_one_off": "Ventaja única de un segmento: sin categoría estándar honesta.",
}

SUBTYPES_VERSION = "NICO_MOAT_SUBTYPES_V1"


def subtypes_for_category(category: str) -> list[dict]:
    """Subtipos editoriales de una categoria puntuable (puede ser lista vacia)."""
    return [
        {"id": subtype_id, "label": label, "domain": domain, "domain_label": SUBTYPE_DOMAINS[domain]}
        for subtype_id, (label, mapped, domain) in sorted(MOAT_SUBTYPES.items())
        if mapped == category
    ]


def editorial_subtypes(result: dict) -> dict:
    """Anade la capa editorial de subtipos al resultado del moat (in situ).

    Cubre TODAS las categorias del resultado (evaluadas y no evaluadas):
    una categoria sin subtipos finos lleva lista vacia, nunca se omite.
    """
    categories = {item["type"] for item in result.get("moats", []) + result.get("unevaluated_moats", [])}
    result["editorial_subtypes"] = {
        "version": SUBTYPES_VERSION,
        "basis": "Capa editorial sobre la categoría puntuable; no modifica el score ni añade evidencia.",
        # Copias: mutar el resultado nunca corrompe los globales del modulo.
        "domains": deepcopy(SUBTYPE_DOMAINS),
        "by_category": {category: subtypes_for_category(category) for category in sorted(categories)},
        "unmapped": deepcopy(UNMAPPED_SUBTYPES),
    }
    return result
