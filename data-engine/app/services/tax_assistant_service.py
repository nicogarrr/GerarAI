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

from datetime import date
from typing import Any

from app.core.local_date import local_today
from app.services.tax_calendar_service import build_tax_calendar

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
    # ``code`` es estable y sin idioma: la UI traduce por código y usa
    # ``detail`` (español) solo si no conoce el código.
    return {"id": step_id, "status": status, "code": f"{step_id}.{status}", "detail": detail, **extra}


def _activity(report: dict) -> bool | None:
    """True/False con listas publicadas; None si el informe no las trae.

    Un informe sin ``realized``, ``dividends`` ni ``misc`` no dice «sin
    operaciones»: dice que no sabemos.
    """
    lists = [report.get(k) for k in ("realized", "dividends", "misc")]
    if all(not isinstance(v, list) for v in lists):
        return None
    return any(isinstance(v, list) and bool(v) for v in lists)


_SUMMARY_FLAGS = (
    ("over_sell", "ventas", "Vendes más de lo comprado según el libro: falta alguna compra o traspaso. "
     "El remanente se valora a coste cero, así que la ganancia no es fiable."),
    ("cost_unknown", "ventas", "El coste arrastra una pérdida diferida de una venta sin compras que la cubran: "
     "coste y resultado quedan en N/D."),
    ("cancelled_lot", "ventas", "La venta puede depender de una compra anulada: no se puede fiar hasta revisar el lote."),
    ("missing_fx", "tipos_de_cambio", "Falta un tipo de cambio para convertir a EUR: el total afectado no se publica."),
    ("ambiguous_cash", "caja", "Fila de caja ambigua (cantidad fuera de 0 o 1) sin resolver: el bloque no entra en los totales."),
    ("pending_split", "ventas", "Hay un split registrado sin aplicar: el coste FIFO puede estar en términos anteriores al split."),
    ("mixed_currency", "ventas", "Los lotes consumidos están en otra divisa que la venta: coste y resultado quedan en N/D."),
)
_SOURCE_ORDER = ("ventas", "tipos_de_cambio", "caja", "compras", "duplicados",
                 "sin_clasificar", "doble_imposicion", "intereses")


def _filing_lists(filing: dict) -> tuple[list, list] | None:
    """Revisiones manuales publicadas por doble imposición e intereses (None si ninguna)."""
    parts = []
    seen = False
    for block in ("double_taxation", "intereses"):
        part = filing.get(block)
        items = part.get("manual_review") if isinstance(part, dict) else None
        if isinstance(items, list):
            seen = True
            parts.append(items)
        else:
            parts.append([])
    return (parts[0], parts[1]) if seen else None


def build_review_queue(report: dict, filing_available: bool) -> list[dict]:
    """Cola de casos a revisar a mano, con el motivo tal cual lo publica el motor.

    Fuentes: listas del resumen (tickers con ventas sin compras, coste
    desconocido, lote anulado, sin tipo de cambio, caja ambigua), compras a
    coste cero y, si la capa de declaración está disponible, las revisiones de
    doble imposición e intereses. Los textos de las listas del resumen son
    etiquetas fijas del significado de cada marca; los de la capa de
    declaración se copian sin reescribir.
    """
    summary = report.get("summary") or {}
    queue: list[dict] = []
    for key, source, reason in _SUMMARY_FLAGS:
        values = summary.get(key)
        if isinstance(values, list):
            for ticker in values:
                queue.append({"source": source, "kind": key, "ticker": str(ticker), "reason": reason})
    zero = summary.get("zero_cost_buys")
    if isinstance(zero, list):
        for row in zero:
            if isinstance(row, dict):
                queue.append({
                    "source": "compras", "kind": "zero_cost_buys",
                    "ticker": row.get("ticker"), "date": row.get("date"),
                    "reason": str(row.get("label") or "Compra registrada a coste cero: confirma que es correcta."),
                })
    # Copias exactas y filas sin clasificar: el informe las lista en el
    # resumen y fuerzan revisión manual, así que también son casos de la
    # cola (antes el conteo del asistente no cuadraba con el detalle).
    for key, source, kind in (
        ("duplicate_movements", "duplicados", "duplicate_movements"),
        ("unclassified_rows", "sin_clasificar", "unclassified_rows"),
    ):
        rows = summary.get(key)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    entry = {"source": source, "kind": kind,
                             "reason": str(row.get("reason") or "")}
                    for k in ("ticker", "date", "currency"):
                        if row.get(k) is not None:
                            entry[k] = row[k]
                    queue.append(entry)
    filing = report.get("filing") or {}
    if filing_available:
        lists = _filing_lists(filing)
        if lists is not None:
            for source, items in zip(("doble_imposicion", "intereses"), lists):
                for item in items:
                    if isinstance(item, dict):
                        entry = {"source": source, "kind": "manual_review", "reason": str(item.get("reason") or "")}
                        for k in ("ticker", "country", "date", "currency"):
                            if item.get(k) is not None:
                                entry[k] = item[k]
                        queue.append(entry)
    order = {name: n for n, name in enumerate(_SOURCE_ORDER)}
    queue.sort(key=lambda e: (order.get(e["source"], len(order)), str(e.get("ticker") or ""), str(e.get("date") or "")))
    return queue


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


_GUIDE_720_SOURCES = (
    "https://sede.agenciatributaria.gob.es/Sede/todas-gestiones/impuestos-tasas/declaraciones-informativas/modelo-720-decla_____sobre-bienes-derechos-extranjero_/plazos-presentacion.html",
    "https://sede.agenciatributaria.gob.es/Sede/todas-gestiones/impuestos-tasas/declaraciones-informativas/modelo-720-decla_____sobre-bienes-derechos-extranjero_/preguntas-frecuentes/frecuencia-presentacion-declaracion.html",
    "https://sede.agenciatributaria.gob.es/Sede/todas-gestiones/impuestos-tasas/declaraciones-informativas/modelo-721-decla-sobre-monedas-extranjero/preguntas-frecuentes-sobre-modelo-721/plazo-presentacion-modelo-721.html",
)
_GUIDE_720_POINTS = (
    "threshold_per_category",
    "custody_declared_by_user",
    "deadline",
    "repeat_20k",
    "modelo_721_not_evaluated",
)


def _guide_720(fiscal_year: int, step: dict) -> dict | None:
    """Aviso guiado del Modelo 720 (texto fijo, sin importes del usuario).

    Solo si el chequeo pide atención o no puede decidir: con ``ok`` no hay nada
    que guiar y sin chequeo no se inventa. Los puntos son códigos estables que
    la UI traduce; los plazos y el límite de 20.000 EUR son los de la AEAT
    (fuentes en ``sources``). El 721 (monedas virtuales en el extranjero) NO se
    evalúa: GerarAI no tiene datos de cripto, solo se avisa de que existe.
    """
    if step.get("status") not in (ATTENTION, UNKNOWN):
        return None
    return {
        "status": step["status"],
        "threshold_eur": 50000,
        "categories": list(step.get("categories") or []),
        "filing_window": {"from": f"{fiscal_year + 1}-01-01", "to": f"{fiscal_year + 1}-03-31"},
        "points": list(_GUIDE_720_POINTS),
        "modelo_721": {"evaluated": False, "applies": None},
        "sources": list(_GUIDE_720_SOURCES),
    }


def build_assistant(
    fiscal_year: int, report: dict, thresholds720: dict | None, today: date | None = None
) -> dict:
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
        steps.append(_step("informe_actualizado", PENDING, "El informe aún no se ha generado: pulsa «Regenerar» para calcularlo y guardarlo."))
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

    filing_ok = filing.get("available") is True
    queue = build_review_queue(report, filing_ok)
    if queue:
        steps.append(_step("revision_manual", ATTENTION, "Hay casos que requieren revisión manual.", count=len(queue)))
    elif filing_ok and _filing_lists(filing) is not None:
        steps.append(_step("revision_manual", OK, "Sin casos pendientes de revisión manual.", count=0))
    else:
        steps.append(_step("revision_manual", UNKNOWN, "No se pudo contar las revisiones manuales."))

    dt = filing.get("double_taxation") if isinstance(filing.get("double_taxation"), dict) else {}
    if filing.get("available") is True and dt.get("status") == "pendiente_tme":
        steps.append(_step("tme_borrador", PENDING, "Para la deducción por doble imposición copia el tipo medio del borrador de la AEAT."))
    elif filing.get("available") is True and dt.get("status") == "calculada_con_tme_manual":
        steps.append(_step("tme_borrador", OK, "Deducción calculada con el tipo medio indicado (vista previa, no guardada)."))

    step_720 = _step_720(thresholds720)
    steps.append(step_720)

    if activity is not True:
        # Sin operaciones confirmadas, «en orden» de un paso que depende de los
        # datos no significa nada: se degrada a pendiente (lo bloqueado y lo
        # que ya pide atención se conservan).
        for step in steps:
            if step["id"] in _DATA_DEPENDENT and step["status"] == OK:
                step["status"] = PENDING
                step["code"] = "sin_operaciones"
                step["detail"] = "Sin operaciones que evaluar todavía."

    statuses = {s["status"] for s in steps}
    overall = BLOCKED if BLOCKED in statuses else ATTENTION if ATTENTION in statuses else (
        UNKNOWN if UNKNOWN in statuses else PENDING if PENDING in statuses else OK
    )
    return {
        "fiscal_year": fiscal_year,
        "overall": overall,
        "steps": steps,
        "review_queue": queue,
        "guide_720": _guide_720(fiscal_year, step_720),
        "calendar": build_tax_calendar(fiscal_year, today or local_today()),
        "disclaimer": ASSISTANT_DISCLAIMER,
    }
