"""Pasos del asistente de la renta (solo lectura).

Convierte el informe fiscal y el chequeo del Modelo 720 YA calculados en una
lista de pasos con estado. No calcula importes, no escribe y no inventa
cifras: cada paso solo resume señales que el informe ya publica. Un dato
ausente es ``desconocido``, nunca "ok".

Estados: ``ok``, ``atencion`` (el usuario debe revisar algo), ``bloqueado``
(no se puede avanzar con lo que hay), ``desconocido`` (faltan datos para
decidir), ``pendiente`` (acción del usuario esperada).
"""

from __future__ import annotations

from typing import Any

ASSISTANT_DISCLAIMER = (
    "Orientativo, no es asesoramiento fiscal ni una declaración lista para "
    "presentar. Contrasta con el borrador de la AEAT y, si dudas, con un "
    "asesor fiscal colegiado."
)

_DATA_DEPENDENT = ("tipos_de_cambio", "casillas", "revision_manual", "tme_borrador")

OK = "ok"
ATTENTION = "atencion"
BLOCKED = "bloqueado"
UNKNOWN = "desconocido"
PENDING = "pendiente"


def _step(step_id: str, status: str, detail: str, **extra: Any) -> dict:
    return {"id": step_id, "status": status, "detail": detail, **extra}


def _activity(report: dict) -> bool | None:
    """True/False con listas publicadas; None si el informe no las trae.

    Un informe sin ``realized``, ``dividends`` ni ``misc`` no dice «sin
    operaciones»: dice que no sabemos.
    """
    lists = [report.get(k) for k in ("realized", "dividends", "misc")]
    if all(not isinstance(v, list) for v in lists):
        return None
    return any(isinstance(v, list) and bool(v) for v in lists)


def _manual_review_count(filing: dict) -> int | None:
    """Revisiones manuales publicadas por la doble imposición y la compensación."""
    total = 0
    seen = False
    for block in ("double_taxation", "loss_compensation"):
        part = filing.get(block)
        if not isinstance(part, dict):
            continue
        items = part.get("manual_review")
        if isinstance(items, list):
            seen = True
            total += len(items)
    return total if seen else None


def _step_720(thresholds: dict | None) -> dict:
    if not isinstance(thresholds, dict):
        return _step("modelo_720", UNKNOWN, "No se pudo evaluar el Modelo 720.")
    categories = thresholds.get("categories")
    if not isinstance(categories, dict) or not categories:
        return _step("modelo_720", UNKNOWN, "Sin categorías evaluables para el Modelo 720.")
    over = sorted(k for k, v in categories.items() if isinstance(v, dict) and v.get("exceeds") is True)
    unknown = sorted(k for k, v in categories.items() if not isinstance(v, dict) or v.get("exceeds") is None)
    if over:
        return _step(
            "modelo_720", ATTENTION,
            "Alguna categoría supera el umbral de 50.000 EUR: puede haber obligación de presentar el Modelo 720.",
            categories=over,
        )
    if unknown:
        return _step(
            "modelo_720", UNKNOWN,
            "Faltan datos para decidir si alguna categoría supera el umbral del Modelo 720.",
            categories=unknown,
        )
    return _step("modelo_720", OK, "Ninguna categoría evaluada supera el umbral del Modelo 720.")


def build_assistant(fiscal_year: int, report: dict, thresholds720: dict | None) -> dict:
    """Pasos del asistente para ``fiscal_year`` a partir de datos ya calculados."""
    summary = report.get("summary") or {}
    filing = report.get("filing") or {}
    versioning = report.get("versioning") or {}
    steps: list[dict] = []

    activity = _activity(report)
    if activity is True:
        steps.append(_step("datos", OK, "Hay operaciones, dividendos o intereses del ejercicio."))
    elif activity is False:
        steps.append(_step("datos", PENDING, "No hay operaciones del ejercicio: importa tu extracto de IBKR."))
    else:
        steps.append(_step("datos", UNKNOWN, "El informe no indica si hay operaciones del ejercicio."))

    if versioning.get("stale"):
        steps.append(_step("informe_actualizado", ATTENTION, "Los datos cambiaron desde que se guardó el informe: regenéralo."))
    elif versioning.get("persisted") is False:
        steps.append(_step("informe_actualizado", PENDING, "El informe no está guardado: se calcula en memoria al abrir."))
    elif versioning.get("persisted") is True:
        steps.append(_step("informe_actualizado", OK, "El informe guardado coincide con los datos actuales."))
    else:
        steps.append(_step("informe_actualizado", UNKNOWN, "El informe no indica si está guardado y actualizado."))

    if summary.get("incomplete_fx") is True:
        steps.append(_step("tipos_de_cambio", ATTENTION, "Falta algún tipo de cambio: los totales afectados no se publican."))
    elif summary.get("incomplete_fx") is False:
        steps.append(_step("tipos_de_cambio", OK, "Los importes se convirtieron con tipos de cambio disponibles."))
    else:
        steps.append(_step("tipos_de_cambio", UNKNOWN, "El informe no indica si hay tipos de cambio ausentes."))

    casillas = filing.get("casillas") if isinstance(filing.get("casillas"), dict) else {}
    if filing.get("available") is not True:
        steps.append(_step("casillas", BLOCKED, str(filing.get("reason") or "La capa de declaración no está disponible.")))
    elif casillas.get("available") is True:
        steps.append(_step("casillas", OK, "Las casillas del Modelo 100 están calculadas."))
    else:
        steps.append(_step("casillas", BLOCKED, str(casillas.get("unavailable_reason") or "Casillas no disponibles para este ejercicio.")))

    reviews = _manual_review_count(filing) if filing.get("available") is True else None
    if reviews is None:
        steps.append(_step("revision_manual", UNKNOWN, "No se pudo contar las revisiones manuales."))
    elif reviews:
        steps.append(_step("revision_manual", ATTENTION, "Hay casos que requieren revisión manual.", count=reviews))
    else:
        steps.append(_step("revision_manual", OK, "Sin casos pendientes de revisión manual.", count=0))

    dt = filing.get("double_taxation") if isinstance(filing.get("double_taxation"), dict) else {}
    if filing.get("available") is True and dt.get("status") == "pendiente_tme":
        steps.append(_step("tme_borrador", PENDING, "Para la deducción por doble imposición copia el tipo medio del borrador de la AEAT."))
    elif filing.get("available") is True and dt.get("status") == "calculada_con_tme_manual":
        steps.append(_step("tme_borrador", OK, "Deducción calculada con el tipo medio indicado (vista previa, no guardada)."))

    steps.append(_step_720(thresholds720))

    if activity is not True:
        # Sin operaciones confirmadas, «en orden» de un paso que depende de los
        # datos no significa nada: se degrada a pendiente (lo bloqueado y lo
        # que ya pide atención se conservan).
        for step in steps:
            if step["id"] in _DATA_DEPENDENT and step["status"] == OK:
                step["status"] = PENDING
                step["detail"] = "Sin operaciones que evaluar todavía."

    statuses = {s["status"] for s in steps}
    overall = BLOCKED if BLOCKED in statuses else ATTENTION if ATTENTION in statuses else (
        UNKNOWN if UNKNOWN in statuses else PENDING if PENDING in statuses else OK
    )
    return {
        "fiscal_year": fiscal_year,
        "overall": overall,
        "steps": steps,
        "disclaimer": ASSISTANT_DISCLAIMER,
    }
