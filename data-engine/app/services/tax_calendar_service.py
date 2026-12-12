"""Calendario fiscal y checklist de temporada (solo lectura, sin importes).

Hasta ahora la fiscalidad no tenía fechas: el asistente decía qué revisar
pero no cuándo, la cosecha solo aparecía si el usuario abría su pestaña en
noviembre-diciembre y la ventana del Modelo 720 solo se mostraba si el
chequeo pedía atención. Este módulo es puro (fecha inyectable) y devuelve
los hitos del ejercicio con estado respecto a hoy, para que la UI avise
antes de que el plazo pase, no después.

Honestidad de fechas:

- Cierre del ejercicio (31 de diciembre) y ventana del Modelo 720
  (1 de enero a 31 de marzo del año siguiente, Orden HAP/72/2013) son
  reglas fijas: se calculan para cualquier ejercicio.
- La campaña de Renta NO tiene fechas fijas por ley: la AEAT las publica
  cada año en el Calendario del contribuyente. Solo se publican fechas
  concretas para los ejercicios verificados en fuente oficial
  (``_CAMPANA_OFICIAL``); para el resto se devuelve
  ``sin_fecha_oficial`` con la referencia habitual (abril-junio) marcada
  como NO oficial. Inventar el 8 de abril del año que viene sería mentir.
- La ventana de cosecha (noviembre-diciembre) es una convención del
  producto (``HARVEST_SEASON_MONTHS``), no un plazo legal: el plazo legal
  es que la venta se materialice dentro del ejercicio (art. 14.1.c
  LIRPF: imputación al período en que tiene lugar la alteración
  patrimonial).

Información general con disclaimer: no promete ahorro ni recomienda
operar.
"""

from __future__ import annotations

from datetime import date
from typing import Any

CALENDAR_DISCLAIMER = (
    "Calendario orientativo de información general, no asesoramiento "
    "fiscal: contrasta las fechas con el Calendario del contribuyente de "
    "la AEAT y tu situación con un asesor antes de operar o presentar."
)

# Campañas verificadas en fuente oficial AEAT (Calendario del
# contribuyente 2026 / Manual Renta 2025, cap. 1): ejercicio -> fechas.
# Añadir un ejercicio SOLO con la publicación oficial delante.
_CAMPANA_OFICIAL: dict[int, dict[str, str]] = {
    2025: {
        "starts_on": "2026-04-08",
        "ends_on": "2026-06-30",
        "domiciliacion_hasta": "2026-06-25",
        "segundo_plazo": "2026-11-05",
        "source": (
            "https://sede.agenciatributaria.gob.es/Sede/ayuda/"
            "calendario-contribuyente/calendario-contribuyente-2026/"
            "calendario-anual/abril/8-abril-hasta-30-junio.html"
        ),
    },
}

_SOURCES = {
    "lirpf_art_14_1_c": "https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a14",
    "lirpf_art_33_5_f": "https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a33-5-f",
    "lirpf_art_49_1": "https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a49-1",
    "modelo_720_plazos": (
        "https://sede.agenciatributaria.gob.es/Sede/todas-gestiones/"
        "impuestos-tasas/declaraciones-informativas/"
        "modelo-720-decla_____sobre-bienes-derechos-extranjero_/"
        "plazos-presentacion.html"
    ),
}

# Checklist de temporada: códigos estables que la UI traduce, cada uno
# atado al hito que lo hace urgente. El orden es el del año fiscal.
_CHECKLIST = (
    ("revisar_cosecha", "cierre_ejercicio"),
    ("no_recomprar_2_meses", "cierre_ejercicio"),
    ("arrastres_que_caducan", "cierre_ejercicio"),
    ("guardar_extracto_cierre", "modelo_720"),
    ("revisar_modelo_720", "modelo_720"),
    ("contrastar_borrador_aeat", "campana_renta"),
    ("domiciliacion_a_ingresar", "campana_renta"),
)


def _milestone(
    milestone_id: str,
    starts_on: date | None,
    ends_on: date | None,
    today: date,
    *,
    official: bool,
    source: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if starts_on is None or ends_on is None:
        status = "sin_fecha_oficial"
    elif today > ends_on:
        status = "pasado"
    elif today >= starts_on:
        status = "en_curso"
    else:
        status = "proximo"
    return {
        "id": milestone_id,
        "starts_on": starts_on.isoformat() if starts_on else None,
        "ends_on": ends_on.isoformat() if ends_on else None,
        "status": status,
        "official": official,
        "days_to_start": (starts_on - today).days if starts_on and today < starts_on else None,
        "days_to_end": (ends_on - today).days if ends_on and today <= ends_on else None,
        "source": source,
        **(extra or {}),
    }


def build_tax_calendar(fiscal_year: int, today: date) -> dict[str, Any]:
    """Hitos y checklist del ejercicio ``fiscal_year`` respecto a ``today``."""
    campana = _CAMPANA_OFICIAL.get(fiscal_year)
    milestones = [
        _milestone(
            "cierre_ejercicio",
            date(fiscal_year, 11, 1),
            date(fiscal_year, 12, 31),
            today,
            official=True,
            source=_SOURCES["lirpf_art_14_1_c"],
            extra={"sell_by": date(fiscal_year, 12, 31).isoformat()},
        ),
        _milestone(
            "modelo_720",
            date(fiscal_year + 1, 1, 1),
            date(fiscal_year + 1, 3, 31),
            today,
            official=True,
            source=_SOURCES["modelo_720_plazos"],
        ),
        _milestone(
            "campana_renta",
            date.fromisoformat(campana["starts_on"]) if campana else None,
            date.fromisoformat(campana["ends_on"]) if campana else None,
            today,
            official=campana is not None,
            source=campana["source"] if campana else None,
            extra=(
                {
                    "domiciliacion_hasta": campana["domiciliacion_hasta"],
                    "segundo_plazo": campana["segundo_plazo"],
                }
                if campana
                else {"habitual": "abril-junio del año siguiente (sin publicar por la AEAT)"}
            ),
        ),
    ]
    by_id = {m["id"]: m for m in milestones}
    # Lo que exige acción ahora: hito en curso, o próximo a <= 45 días.
    # Un hito pasado no avisa (ya no hay nada que hacer en esa ventana) y
    # uno sin fecha oficial tampoco: no se inventa urgencia.
    alerts = [
        m["id"]
        for m in milestones
        if m["status"] == "en_curso"
        or (m["status"] == "proximo" and (m["days_to_start"] or 999) <= 45)
    ]
    return {
        "fiscal_year": fiscal_year,
        "as_of": today.isoformat(),
        "milestones": milestones,
        "checklist": [
            {"code": code, "milestone": milestone, "status": by_id[milestone]["status"]}
            for code, milestone in _CHECKLIST
        ],
        "alerts": alerts,
        "sources": _SOURCES,
        "disclaimer": CALENDAR_DISCLAIMER,
    }
