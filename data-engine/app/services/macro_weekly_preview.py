"""Borrador macro para revisión interna: no hay correo, outbox ni agenda de envío."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

from app.services.macro_calendar_service import get_macro_events
from app.services.macro_evidence import build_macro_evidence_pack
from app.services.macro_source_registry import MACRO_SOURCES, indicator_line

_INDICATOR_IDS = ("bls_cpi", "bls_paro", "bls_empleo", "treasury_2y", "treasury_10y", "sofr")
_SOURCE_IDS = {"bls", "treasury", "nyfed"}
_CALENDAR_TIMEOUT = 10.0


def _calendar_lines(payload: dict[str, Any], start: date, end: date) -> list[str]:
    low, high = start.isoformat(), end.isoformat()
    status = payload.get("status")
    if status == "unavailable":
        return ["Agenda oficial no disponible; no se puede confirmar si hay publicaciones."]
    lines = []
    if status != "ready":
        lines.append("Cobertura parcial de la agenda; puede haber publicaciones que no figuren aquí.")
    events = sorted(
        (event for event in payload.get("events", []) if low <= event["date"] <= high),
        key=lambda event: (event["date"], event.get("time_et") or "", event["title"]),
    )
    for event in events:
        timing = f" · {event['time_et']} ET" if event.get("time_et") else " · hora sin confirmar"
        lines.append(f"- {event['date']}{timing}: {event['title']} ({event['source']}: {event['source_url']})")
    if not events and status == "ready":
        lines.append("Sin publicaciones de seguimiento en las fuentes consultadas.")
    return lines


def render_weekly_preview(
    as_of: date, *, evidence: dict[str, Any], calendar: dict[str, Any]
) -> str:
    """Texto plano. Las cifras son últimas lecturas, no variaciones semanales."""
    first_recent, last_recent = as_of - timedelta(days=7), as_of - timedelta(days=1)
    last_upcoming = as_of + timedelta(days=6)
    lines = [
        "BORRADOR INTERNO · SIN ENVÍO",
        f"Resumen macro · {as_of.isoformat()}",
        "",
        "Últimas lecturas oficiales (fechas de referencia en cada dato)",
    ]
    indicators = {
        item["id"]: item
        for block in evidence.get("sources", [])
        if block.get("status") != "unavailable"
        for item in block.get("indicators", [])
    }
    if evidence.get("status") != "ok":
        lines.append("Cobertura parcial o no disponible; no se rellenan cifras ausentes.")
    selected = [indicators[key] for key in _INDICATOR_IDS if key in indicators]
    if not selected:
        lines.append("No se pudieron verificar lecturas para este borrador.")
    for item in selected:
        source = f" {item['fuente_url']}" if item.get("fuente_url") else ""
        lines.append(f"- {indicator_line(item, english=False)}{source}")
    lines.extend(["", f"Agenda pasada ({first_recent} a {last_recent})"])
    lines.extend(_calendar_lines(calendar, first_recent, last_recent))
    lines.extend(["", f"Agenda de hoy y próximos días ({as_of} a {last_upcoming})"])
    lines.extend(_calendar_lines(calendar, as_of, last_upcoming))
    lines.extend(["", "No atribuye movimientos de mercado ni es asesoramiento financiero."])
    return "\n".join(lines) + "\n"


async def build_weekly_preview(as_of: date) -> str:
    """Consume los conectores existentes sin guardar ni enviar el borrador."""
    sources = tuple(spec for spec in MACRO_SOURCES if spec.id in _SOURCE_IDS)

    async def load_calendar() -> dict[str, Any]:
        try:
            return await asyncio.wait_for(
                get_macro_events(as_of - timedelta(days=7), as_of + timedelta(days=6)),
                timeout=_CALENDAR_TIMEOUT,
            )
        except TimeoutError:
            return {"status": "unavailable"}

    evidence, calendar = await asyncio.gather(build_macro_evidence_pack(sources), load_calendar())
    return render_weekly_preview(as_of, evidence=evidence, calendar=calendar)
