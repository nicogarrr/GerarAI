from __future__ import annotations

import asyncio
from datetime import date

from app.services import macro_weekly_preview as preview

AS_OF = date(2026, 12, 10)


def event(day: str, title: str, time_et: str | None = None) -> dict:
    return {"date": day, "title": title, "time_et": time_et, "source": "BLS", "source_url": "https://www.bls.gov/"}


def test_preview_orders_bounded_agendas_and_labels_known_and_unknown_hours():
    result = preview.render_weekly_preview(
        AS_OF,
        evidence={"status": "ok", "sources": []},
        calendar={"status": "ready", "events": [
            event("2026-12-17", "Fuera después"),
            event("2026-12-10", "Primero próximo", "08:30"),
            event("2026-12-03", "Primero pasado"),
            event("2026-12-02", "Fuera antes"),
            event("2026-12-09", "Último pasado", "10:00"),
            event("2026-12-16", "Último próximo"),
        ]},
    )
    assert result.startswith("BORRADOR INTERNO · SIN ENVÍO\nResumen macro · 2026-12-10\n")
    assert "Fuera" not in result
    assert "Agenda pasada (2026-12-03 a 2026-12-09)" in result
    assert "Agenda de hoy y próximos días (2026-12-10 a 2026-12-16)" in result
    assert result.index("Primero pasado") < result.index("Último pasado") < result.index("Primero próximo")
    assert result.index("Primero próximo") < result.index("Último próximo")
    assert "2026-12-10 · 08:30 ET: Primero próximo (BLS: https://www.bls.gov/)" in result
    assert "2026-12-16 · hora sin confirmar: Último próximo" in result
    assert "No atribuye movimientos de mercado" in result


def test_indicators_keep_citations_and_stale_notice_without_inventing_missing_figures():
    def indicator(key, value, state, **other):
        return {"id": key, "nombre": key, "valor": value, "estado": state, "fuente": "Fuente", **other}

    result = preview.render_weekly_preview(
        AS_OF,
        evidence={"status": "partial", "sources": [
            {"status": "unavailable", "indicators": [indicator("bls_empleo", 9999, "ok")]},
            {"status": "ok", "indicators": [
                indicator("bls_cpi", 301, "desfasado", periodo="2026-11", unidad="índice", aviso="Dato desfasado",
                          fuente_url="https://www.bls.gov/cpi/"),
                indicator("bls_paro", 9998, "no_disponible"),
                indicator("extra", 9997, "ok"),
            ]},
        ]},
        calendar={"status": "ready"},
    )
    assert "Cobertura parcial o no disponible" in result
    assert "bls_cpi: 301 índice, periodo 2026-11 (fuente: Fuente). Dato desfasado https://www.bls.gov/cpi/" in result
    assert "bls_paro: sin cifra (Fuente)." in result
    assert "999" not in result and "extra" not in result
    assert result.count("Sin publicaciones de seguimiento") == 2


def test_calendar_distinguishes_partial_from_unavailable():
    evidence = {"status": "unavailable"}
    unavailable = preview.render_weekly_preview(AS_OF, evidence=evidence, calendar={"status": "unavailable"})
    assert unavailable.count("Agenda oficial no disponible") == 2
    assert "No se pudieron verificar lecturas" in unavailable
    partial = preview.render_weekly_preview(
        AS_OF, evidence=evidence, calendar={"status": "partial", "events": [event("2026-12-11", "IPC")]}
    )
    assert partial.count("Cobertura parcial de la agenda") == 2
    assert "IPC" in partial and "Sin publicaciones" not in partial


def test_build_gets_registered_sources_and_exact_range(monkeypatch):
    async def evidence(sources):
        assert {spec.id for spec in sources} == {"bls", "treasury", "nyfed"}
        return {"status": "ok"}

    async def calendar(start, end):
        assert (start, end) == (date(2026, 12, 3), date(2026, 12, 16))
        return {"status": "ready"}

    monkeypatch.setattr(preview, "build_macro_evidence_pack", evidence)
    monkeypatch.setattr(preview, "get_macro_events", calendar)
    assert "BORRADOR INTERNO · SIN ENVÍO" in asyncio.run(preview.build_weekly_preview(AS_OF))


def test_build_calendar_timeout_retains_preview(monkeypatch):
    async def evidence(sources):
        return {"status": "ok"}

    async def calendar(start, end):
        raise TimeoutError

    monkeypatch.setattr(preview, "build_macro_evidence_pack", evidence)
    monkeypatch.setattr(preview, "get_macro_events", calendar)
    result = asyncio.run(preview.build_weekly_preview(AS_OF))
    assert result.count("Agenda oficial no disponible") == 2


def test_exact_plain_text_and_sort_within_one_day():
    result = preview.render_weekly_preview(
        AS_OF,
        evidence={"status": "ok", "sources": [{"status": "ok"}]},
        calendar={"status": "ready", "events": [
            event("2026-12-10", "Al cierre", "16:00"),
            event("2026-12-10", "Temprano", "08:30"),
            event("2026-12-10", "Z sin hora"),
        ]},
    )
    assert result == (
        "BORRADOR INTERNO · SIN ENVÍO\nResumen macro · 2026-12-10\n\n"
        "Últimas lecturas oficiales (fechas de referencia en cada dato)\n"
        "No se pudieron verificar lecturas para este borrador.\n\n"
        "Agenda pasada (2026-12-03 a 2026-12-09)\n"
        "Sin publicaciones de seguimiento en las fuentes consultadas.\n\n"
        "Agenda de hoy y próximos días (2026-12-10 a 2026-12-16)\n"
        "- 2026-12-10 · hora sin confirmar: Z sin hora (BLS: https://www.bls.gov/)\n"
        "- 2026-12-10 · 08:30 ET: Temprano (BLS: https://www.bls.gov/)\n"
        "- 2026-12-10 · 16:00 ET: Al cierre (BLS: https://www.bls.gov/)\n\n"
        "No atribuye movimientos de mercado ni es asesoramiento financiero.\n"
    )


def test_slow_calendar_is_cancelled_but_evidence_survives(monkeypatch):
    cancelled = False

    async def evidence(sources):
        return {"status": "ok"}

    async def calendar(start, end):
        nonlocal cancelled
        try:
            await asyncio.sleep(0.05)
            raise AssertionError("El presupuesto debe cancelar la consulta")
        finally:
            cancelled = True

    monkeypatch.setattr(preview, "build_macro_evidence_pack", evidence)
    monkeypatch.setattr(preview, "get_macro_events", calendar)
    monkeypatch.setattr(preview, "_CALENDAR_TIMEOUT", 0.01)
    result = asyncio.run(preview.build_weekly_preview(AS_OF))
    assert cancelled and result.count("Agenda oficial no disponible") == 2
