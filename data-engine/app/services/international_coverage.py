"""Registro honesto de cobertura internacional y licencias.

Declara, por mercado, qué fuente oficial existe, cómo se accede y qué
tiene GerarAI realmente integrado hoy. Reglas:

- ``integrated`` solo si hay conector en el repo (SEC EDGAR, ESEF,
  CNMV, FCA NSM, Companies House, AMF). Lo demás es ``not_integrated``
  aunque la fuente oficial sea pública: no se finge cobertura.
- Acceso público para leer no equivale a licencia de redistribución.
  ``redistribution`` queda ``verify_terms`` salvo fuente con términos
  abiertos conocidos; antes de servir datos de una fuente nueva a
  terceros hay que verificar sus términos, no asumirlos.
- Precios en tiempo real de bolsas no están en este registro: son
  datos licenciados por bolsa y sin licencia no se muestran como
  tiempo real.
"""

from __future__ import annotations

from typing import Any

# status: integrated | partial | not_integrated
# access: official_open | official_registration | official_public_search
#         | licensed_only
INTERNATIONAL_COVERAGE: tuple[dict[str, Any], ...] = (
    {
        "market": "EE. UU.",
        "suffixes": [],
        "official_source": "SEC EDGAR",
        "access": "official_open",
        "status": "integrated",
        "covers": "10-K/10-Q/20-F/40-F/6-K/8-K, XBRL, Form 4/13F/13D-G",
        "redistribution": "verify_terms",
        "note_es": "Fuente oficial gratuita con límites de ritmo; se respeta el pacing.",
    },
    {
        "market": "España",
        "suffixes": ["MC"],
        "official_source": "CNMV (OIR, posiciones cortas, participaciones)",
        "access": "official_open",
        "status": "integrated",
        "covers": "Hechos relevantes, resultados, cortos y participaciones significativas",
        "redistribution": "verify_terms",
        "note_es": "Además ESEF para el informe anual etiquetado.",
    },
    {
        "market": "Unión Europea (ESEF)",
        "suffixes": ["PA", "AS", "BR", "LS", "DE", "F", "MI", "VI", "HE", "WA", "IR", "AT", "LU", "BD", "RO"],
        "official_source": "ESEF / filings.xbrl.org (OAM nacionales)",
        "access": "official_open",
        "status": "partial",
        "covers": "Informe anual iXBRL cuando el emisor lo deposita en ESEF",
        "redistribution": "verify_terms",
        "note_es": (
            "Parcial: no todos los emisores ni todos los OAM nacionales "
            "están; un hueco ESEF es «sin datos», no ausencia de informe."
        ),
    },
    {
        "market": "Reino Unido",
        "suffixes": ["L"],
        "official_source": "FCA National Storage Mechanism + Companies House",
        "access": "official_open",
        "status": "partial",
        "covers": "Informes anuales etiquetados (NSM) y datos societarios (Companies House)",
        "redistribution": "verify_terms",
        "note_es": "Companies House exige clave de API (registro oficial).",
    },
    {
        "market": "Francia (cortos)",
        "suffixes": ["PA"],
        "official_source": "AMF (ventas en corto declaradas)",
        "access": "official_open",
        "status": "integrated",
        "covers": "Posiciones cortas netas declaradas",
        "redistribution": "verify_terms",
        "note_es": "Solo cortos; los fundamentales franceses van por ESEF.",
    },
    {
        "market": "Canadá",
        "suffixes": ["TO", "V"],
        "official_source": "SEDAR+ (CSA)",
        "access": "official_public_search",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": (
            "Búsqueda pública oficial sin API masiva integrada; los "
            "emisores canadienses con 40-F sí entran por SEC."
        ),
    },
    {
        "market": "Japón",
        "suffixes": ["T"],
        "official_source": "EDINET (FSA)",
        "access": "official_registration",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": "La API de EDINET exige clave con registro; sin ella no hay cobertura que declarar.",
    },
    {
        "market": "Hong Kong",
        "suffixes": ["HK"],
        "official_source": "HKEXnews",
        "access": "official_public_search",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": "Consulta pública; sin integración ni licencia de redistribución verificada.",
    },
    {
        "market": "Australia",
        "suffixes": ["AX"],
        "official_source": "ASX Announcements",
        "access": "official_public_search",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": "Anuncios públicos; el acceso masivo de ASX es producto licenciado.",
    },
    {
        "market": "Suiza",
        "suffixes": ["SW"],
        "official_source": "SIX Exchange Regulation",
        "access": "official_public_search",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": "Sin integración; los ADR suizos con 20-F entran por SEC.",
    },
    {
        "market": "Nórdicos",
        "suffixes": ["ST", "CO", "OL"],
        "official_source": "Nasdaq Nordic / Oslo Børs (OAM)",
        "access": "official_public_search",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": "Parte del informe anual puede llegar vía ESEF; el resto no está integrado.",
    },
    {
        "market": "Brasil",
        "suffixes": ["SA"],
        "official_source": "CVM (datos abiertos)",
        "access": "official_open",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "verify_terms",
        "note_es": "La CVM publica datos abiertos; falta el conector, no la fuente.",
    },
    {
        "market": "Precios en tiempo real (todas las bolsas)",
        "suffixes": [],
        "official_source": "Cada bolsa / vendor licenciado",
        "access": "licensed_only",
        "status": "not_integrated",
        "covers": "—",
        "redistribution": "licensed_only",
        "note_es": (
            "Sin licencia de bolsa no se presenta ningún precio como "
            "tiempo real; se etiqueta el retraso o la procedencia real."
        ),
    },
)


def coverage_for_suffix(suffix: str | None) -> list[dict[str, Any]]:
    """Filas del registro para un sufijo de bolsa (p. ej. ``MC``, ``L``).

    Vacío significa «mercado no registrado»: cobertura desconocida, que
    se comunica como tal y nunca como cubierta.
    """
    code = (suffix or "").strip().upper().lstrip(".")
    if not code:
        return []
    return [row for row in INTERNATIONAL_COVERAGE if code in row["suffixes"]]


def coverage_summary() -> dict[str, Any]:
    counts: dict[str, int] = {}
    for row in INTERNATIONAL_COVERAGE:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "markets": len(INTERNATIONAL_COVERAGE),
        "by_status": counts,
        "note_es": (
            "Cobertura declarada por fuente oficial integrada; lo no "
            "integrado se muestra como sin datos, no se rellena con "
            "fuentes sin licencia verificada."
        ),
    }
