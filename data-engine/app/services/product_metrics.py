"""Medicion de producto propia (€0, sin trackers de terceros).

Por que existe: hasta hoy GerarAI no podia responder «¿cuantos usuarios
vuelven cada dia?» — no habia analitica de producto (solo telemetria del
Cerebro y audit log). Sin esa cifra, cualquier palanca de recurrencia
(aviso de tesis, resumen diario, decision pendiente) es una opinion.

Diseno RGPD / minimizacion:
- Allowlist cerrada de eventos y de propiedades con valores enumerados.
  Nada de texto libre: ni preguntas, ni tickers, ni importes, ni emails.
- El actor se guarda seudonimizado: sha256(user_id) truncado. La fila
  lleva tenant_id solo para que el borrado de cuenta la elimine
  (privacy_service) y la retencion la purgue (retention_service).
- Sin cookies ni fingerprinting: el evento nace de una accion ya
  autenticada en el servidor o de una llamada firmada del frontend.
- Retencion: PRODUCT_EVENT_RETENTION_DAYS (defecto 400 dias, lo justo
  para cohortes D30 anuales); despues solo quedan agregados si se
  calculan antes de purgar.

Definiciones exactas (dia = dia natural Europe/Madrid):
- Usuario activo un dia: >=1 evento de la allowlist ese dia. Todos los
  eventos de la lista son acciones con significado; no hay pageviews.
- DAU/WAU/MAU: actores distintos activos hoy / en los ultimos 7 / 30
  dias naturales incluyendo hoy. Stickiness = DAU/MAU.
- Activacion: primera cartera reconciliada (portfolio_reconciled) Y
  primera tesis publicada (thesis_published); la fecha de activacion es
  la mas tardia de las dos primeras veces.
- Retencion Dn: de la cohorte cuyo primer evento fue el dia D (o
  account_created si existe), % activo exactamente el dia D+n. Las
  cohortes inmaduras (D+n > hoy) no entran en el denominador.
- Recurrencia: actores con >=2 dias activos en 7 dias y >=4 en 30.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import Iterable, NamedTuple

from sqlalchemy.orm import Session

from app.core.local_date import USER_TIMEZONE
from app.models import ProductEvent

# Evento -> propiedades permitidas con sus valores enumerados.
EVENT_PROPS: dict[str, dict[str, frozenset[str]]] = {
    "account_created": {},
    "app_opened": {"surface": frozenset({"inicio", "cartera", "ficha", "alertas", "cerebro", "otra"})},
    "daily_brief_viewed": {"source": frozenset({"inicio", "digest", "push", "telegram", "email"})},
    "digest_opened": {"channel": frozenset({"in_app", "email", "telegram", "push"})},
    "thesis_change_viewed": {"source": frozenset({"inicio", "alertas", "digest", "ficha"})},
    "decision_saved": {"kind": frozenset({"mantener", "ampliar", "reducir", "salir", "vigilar"})},
    "decision_reviewed": {"outcome": frozenset({"confirmada", "cambiada", "sin_datos"})},
    "portfolio_reconciled": {"method": frozenset({"import", "manual", "sync"})},
    "thesis_published": {},
    "watchlist_item_added": {},
    "alert_created": {"kind": frozenset({"precio", "valor_justo", "resultados", "tesis", "otra"})},
    "cerebro_question_asked": {"route": frozenset({"llm", "determinista", "fallback"})},
    "onboarding_step_completed": {
        "step": frozenset({"cartera", "seguir", "brief", "tesis", "alertas"})
    },
}

ACTIVATION_EVENTS = ("portfolio_reconciled", "thesis_published")


class EventRow(NamedTuple):
    actor_key: str
    event: str
    occurred_at: datetime


def actor_key(user_id: str) -> str:
    """Seudonimo estable del usuario; nunca el id en claro."""
    return hashlib.sha256(f"product-event:{user_id}".encode()).hexdigest()[:32]


def validate_event(event: str, props: dict | None) -> dict:
    """Devuelve las props saneadas o levanta ValueError.

    Fail-closed: evento fuera de la allowlist o propiedad/valor no
    enumerado se rechaza entero, nunca se guarda «a medias» (un texto
    libre colado aqui seria un dato personal sin base juridica clara).
    """
    allowed = EVENT_PROPS.get(event)
    if allowed is None:
        raise ValueError(f"evento no permitido: {event}")
    clean: dict[str, str] = {}
    for key, value in (props or {}).items():
        values = allowed.get(key)
        if values is None or value not in values:
            raise ValueError(f"propiedad no permitida: {event}.{key}")
        clean[key] = value
    return clean


def record_event(
    db: Session,
    *,
    tenant_id: int | None,
    user_id: str,
    event: str,
    props: dict | None = None,
    occurred_at: datetime | None = None,
) -> ProductEvent:
    clean = validate_event(event, props)
    row = ProductEvent(
        tenant_id=tenant_id,
        actor_key=actor_key(user_id),
        event=event,
        props=clean,
        occurred_at=occurred_at or datetime.now(UTC),
    )
    db.add(row)
    db.commit()
    return row


def _local_day(moment: datetime) -> date:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(USER_TIMEZONE).date()


def summarize(rows: Iterable[EventRow], *, today: date) -> dict:
    """Metricas puras sobre filas (actor, evento, instante). Sin BD."""
    active_days: dict[str, set[date]] = defaultdict(set)
    first_event: dict[str, dict[str, date]] = defaultdict(dict)
    event_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        day = _local_day(row.occurred_at)
        if day > today:
            continue
        active_days[row.actor_key].add(day)
        event_counts[row.event] += 1
        seen = first_event[row.actor_key]
        if row.event not in seen or day < seen[row.event]:
            seen[row.event] = day

    def active_between(start: date, end: date) -> set[str]:
        return {
            actor
            for actor, days in active_days.items()
            if any(start <= d <= end for d in days)
        }

    dau = len(active_between(today, today))
    wau = len(active_between(today - timedelta(days=6), today))
    mau = len(active_between(today - timedelta(days=29), today))

    # Activacion: ambas primeras veces; fecha = la mas tardia.
    activated_at: dict[str, date] = {}
    funnel = {name: 0 for name in ACTIVATION_EVENTS}
    for actor, seen in first_event.items():
        for name in ACTIVATION_EVENTS:
            if name in seen:
                funnel[name] += 1
        if all(name in seen for name in ACTIVATION_EVENTS):
            activated_at[actor] = max(seen[name] for name in ACTIVATION_EVENTS)
    days_to_activate = [
        (activated_at[actor] - min(active_days[actor])).days for actor in activated_at
    ]

    # Cohorte = dia de account_created si existe; si no, primer evento.
    cohort_day: dict[str, date] = {
        actor: first_event[actor].get("account_created", min(active_days[actor]))
        for actor in active_days
    }

    def retention(offset: int) -> dict:
        eligible = [a for a, d in cohort_day.items() if d + timedelta(days=offset) <= today]
        retained = [
            a for a in eligible if cohort_day[a] + timedelta(days=offset) in active_days[a]
        ]
        return {
            "eligible": len(eligible),
            "retained": len(retained),
            "rate": round(len(retained) / len(eligible), 4) if eligible else None,
        }

    cohorts: dict[str, dict] = {}
    by_cohort: dict[date, list[str]] = defaultdict(list)
    for actor, day in cohort_day.items():
        by_cohort[day].append(actor)
    for day in sorted(by_cohort):
        members = by_cohort[day]
        cohorts[day.isoformat()] = {
            "size": len(members),
            **{
                f"d{offset}": (
                    round(
                        sum(1 for a in members if day + timedelta(days=offset) in active_days[a])
                        / len(members),
                        4,
                    )
                    if day + timedelta(days=offset) <= today
                    else None
                )
                for offset in (1, 7, 30)
            },
        }

    def recurrent(window_days: int, min_days: int) -> int:
        start = today - timedelta(days=window_days - 1)
        return sum(
            1
            for days in active_days.values()
            if sum(1 for d in days if start <= d <= today) >= min_days
        )

    return {
        "today": today.isoformat(),
        "actors_total": len(active_days),
        "dau": dau,
        "wau": wau,
        "mau": mau,
        "stickiness_dau_mau": round(dau / mau, 4) if mau else None,
        "recurrent_2plus_days_7d": recurrent(7, 2),
        "recurrent_4plus_days_30d": recurrent(30, 4),
        "activation": {
            "funnel_first_time": funnel,
            "activated": len(activated_at),
            "median_days_to_activate": median(days_to_activate) if days_to_activate else None,
        },
        "retention": {f"d{offset}": retention(offset) for offset in (1, 7, 30)},
        "cohorts": cohorts,
        "event_counts": dict(sorted(event_counts.items())),
    }
