"""Resumen y poda del backlog de alertas: qué cambió y si requiere acción.

Auditoría 2026-12-15 (producción 2ce25424): 4.661 hechos abiertos y 741
reglas (738 automáticas). La bandeja contaba severidades, pero no
respondía de un vistazo a «¿tengo que hacer algo hoy?» ni ofrecía una
salida para el backlog viejo que no fuera resolver aviso a aviso.

Este módulo es puro (sin BD): trabaja sobre las filas ya triadas por
``alert_triage`` (representantes deduplicados con severidad efectiva).

- ``backlog_summary``: conteos por severidad efectiva, cuántos exigen
  acción hoy (crítica/alta abiertas), cuántas copias plegó la dedup,
  cuántos hechos son archivados seguros y la antigüedad del más viejo.
- ``is_archive_candidate``: poda conservadora. Solo hechos cuya
  severidad *efectiva* ya es baja/info, con al menos 30 días desde el
  último disparo y de familias informativas (noticias, oportunidades,
  resúmenes, insider, filings). Nunca crítica/alta efectiva, nunca un
  cruce de precio (la condición de la regla puede seguir vigente) ni
  una invalidación de tesis (la tesis puede seguir rota): esas se
  resuelven a mano. Archivar = pasar a resuelta con motivo; la fila
  queda en el historial, no se borra nada.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services.alert_triage import (
    SEVERITIES,
    STALE_NOISE_MIN_AGE,
    STALE_NOISE_PREFIXES,
    TriageRow,
    is_open,
    is_stale_noise,
)

# Una sola política de caducidad: la poda segura y la salida del conteo
# abierto (alert_triage.is_stale_noise) comparten edad y familias.
ARCHIVE_MIN_AGE = STALE_NOISE_MIN_AGE
ARCHIVE_STATUSES = ("open", "acknowledged")

# Familias informativas podables cuando ya son baja/info y viejas.
_ARCHIVABLE_PREFIXES = STALE_NOISE_PREFIXES
# Nunca en bloque: precio (condición viva) e invalidación de tesis.
# Prefijos: thesis_invalidation_filing es la misma invalidación sobre
# un filing; con igualdad exacta escapaba de esta protección.
_NEVER_BULK = ("price_", "thesis_invalidation")


def _reference_at(row: TriageRow) -> datetime | None:
    for value in (row.triggered_at, row.event_date, row.created_at):
        if value is not None:
            return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return None



def row_age(row: TriageRow, now: datetime) -> timedelta | None:
    at = _reference_at(row)
    return None if at is None else now - at


def is_archive_candidate(row: TriageRow, now: datetime) -> bool:
    """¿Se puede archivar en bloque sin perder una crítica real?"""
    if row.user_rule:
        # La regla explícita del usuario nunca se poda en bloque, igual
        # que nunca caduca sola (is_stale_noise): la resuelve él.
        return False
    if row.effective_severity not in ("low", "info"):
        return False
    if row.status not in ARCHIVE_STATUSES:
        return False
    alert_type = (row.alert_type or "").lower()
    if alert_type.startswith(_NEVER_BULK):
        return False
    if not alert_type.startswith(_ARCHIVABLE_PREFIXES):
        return False
    # Same timestamp as coalesce(last_triggered_at, created_at) in the
    # archive scan. An older linked event does not pre-age a new alert.
    at = row.triggered_at or row.created_at
    if at is None:
        return False
    return now - (at if at.tzinfo is not None else at.replace(tzinfo=UTC)) >= ARCHIVE_MIN_AGE


def backlog_summary(representatives: list[TriageRow], now: datetime) -> dict:
    """«Qué cambió y si requiere acción» sobre hechos ya deduplicados."""
    by_severity = dict.fromkeys(SEVERITIES, 0)
    action_required = 0
    acknowledged_facts = 0
    stale_facts = 0
    grouped_copies = 0
    archive_candidates = 0
    oldest_days: int | None = None
    for row in representatives:
        if row.status == "acknowledged":
            # Reconocida no es abierta: la campana (_open_counts) no la
            # cuenta, y el desglose por severidad tiene que sumar el
            # mismo total que el badge. Viaja aparte, no escondida.
            acknowledged_facts += 1
        elif is_stale_noise(row, now):
            # Ruido informativo caducado: fuera del conteo abierto igual
            # que en la campana, declarado aparte y archivable en bloque.
            stale_facts += 1
        elif not is_open(row, now):
            continue
        else:
            by_severity[row.effective_severity] = (
                by_severity.get(row.effective_severity, 0) + 1
            )
            if row.effective_severity in ("critical", "high"):
                action_required += 1
        grouped_copies += max(0, row.grouped_count)
        if is_archive_candidate(row, now):
            archive_candidates += 1
        age = row_age(row, now)
        if is_open(row, now) and not is_stale_noise(row, now) and age is not None and age.days >= 0:
            oldest_days = age.days if oldest_days is None else max(oldest_days, age.days)
    return {
        "open_facts": sum(by_severity.values()),
        "acknowledged_facts": acknowledged_facts,
        "stale_facts": stale_facts,
        "by_severity": by_severity,
        "action_required": action_required,
        "requires_action": action_required > 0,
        "grouped_copies": grouped_copies,
        "archive_candidates": archive_candidates,
        "archive_min_age_days": ARCHIVE_MIN_AGE.days,
        "oldest_open_days": oldest_days,
    }
