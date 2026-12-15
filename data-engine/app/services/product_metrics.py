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
  la mas tardia de las dos primeras veces. El tiempo a activacion se
  mide en minutos desde el primer evento del actor (o account_created
  si existe) hasta ese instante: mediana, p90 y % en <=5 minutos, que
  es el objetivo de activacion para 1.000 MAU. Emisores: la importacion
  que confirma (portfolio_reconciled) y la transicion a publicada con
  usuario en sesion (thesis_published); sin ambos, el cero es honesto.
- Primera decision: primer decision_saved; % de activados que llegan
  a ella y minutos medianos desde el primer evento.
- Embudo onboarding: actores distintos por paso completado
  (onboarding_step_completed.step), primera vez por actor y paso. El
  paso se deriva en el servidor de la accion real que lo completa
  (ONBOARDING_STEP_BY_EVENT): importar/sincronizar cartera, seguir un
  valor, ver el brief, publicar tesis y crear la primera alerta. No
  depende de que la tarjeta de primeros pasos acierte a emitirlo.
- Retencion Dn: de la cohorte cuyo primer evento fue el dia D (o
  account_created si existe), % activo exactamente el dia D+n. Las
  cohortes inmaduras (D+n > hoy) no entran en el denominador.
- Recurrencia: actores con >=2 dias activos en 7 dias y >=4 en 30.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import NamedTuple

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
    "decision_saved": {"kind": frozenset({"mantener", "ampliar", "reducir", "salir", "vigilar", "evitar"})},
    "decision_reviewed": {"outcome": frozenset({"confirmada", "cambiada", "sin_datos"})},
    "portfolio_reconciled": {"method": frozenset({"import", "manual", "sync"})},
    "thesis_published": {},
    "watchlist_item_added": {},
    "alert_created": {"kind": frozenset({"precio", "valor_justo", "resultados", "tesis", "combinada", "otra"})},
    "cerebro_question_asked": {"route": frozenset({"llm", "determinista", "fallback"})},
    "onboarding_step_completed": {
        "step": frozenset({"cartera", "seguir", "brief", "tesis", "alertas"})
    },
}

ACTIVATION_EVENTS = ("portfolio_reconciled", "thesis_published")

# Accion real -> paso de onboarding que completa. Derivar en el servidor
# (unico punto de ingesta, record_event) evita que el embudo diga cero
# porque una tarjeta del frontend no emitio: si la accion ocurrio, el
# paso esta hecho, lo haya hecho desde la tarjeta o desde otra pantalla.
ONBOARDING_STEP_BY_EVENT: dict[str, str] = {
    "portfolio_reconciled": "cartera",
    "watchlist_item_added": "seguir",
    "daily_brief_viewed": "brief",
    "thesis_published": "tesis",
    "alert_created": "alertas",
}


class EventRow(NamedTuple):
    actor_key: str
    event: str
    occurred_at: datetime
    props: dict | None = None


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
    _emit_onboarding_step_once(db, tenant_id=tenant_id, user_id=user_id, event=event)
    return row


def _emit_onboarding_step_once(
    db: Session, *, tenant_id: int | None, user_id: str, event: str
) -> None:
    """Primera vez que la accion ocurre, marca su paso de onboarding.

    Best-effort: el evento principal ya hizo commit; medir el embudo
    nunca rompe la accion medida. Sin recursion: onboarding_step_completed
    no esta en el mapa.
    """
    step = ONBOARDING_STEP_BY_EVENT.get(event)
    if step is None:
        return
    try:
        existing = (
            db.query(ProductEvent.props)
            .filter(
                ProductEvent.actor_key == actor_key(user_id),
                ProductEvent.event == "onboarding_step_completed",
            )
            .all()
        )
        if any((props or {}).get("step") == step for (props,) in existing):
            return
        db.add(
            ProductEvent(
                tenant_id=tenant_id,
                actor_key=actor_key(user_id),
                event="onboarding_step_completed",
                props={"step": step},
                occurred_at=datetime.now(UTC),
            )
        )
        db.commit()
    except Exception:  # noqa: BLE001 - la medicion es secundaria
        db.rollback()


def emit_product_event(db: Session, event: str, props: dict | None = None) -> None:
    """Emisor servidor best-effort desde una ruta ya autenticada.

    Lee la identidad de la sesion (db.info) como la ruta de ingesta;
    sin usuario no emite (jobs y llamadas internas no son un usuario
    activandose). Medir nunca rompe la accion medida: cualquier fallo
    se traga con rollback, porque la accion principal ya hizo commit
    antes de llamar aqui. Las rutas llaman DESPUES de su commit.
    """
    user_id = db.info.get("user_id")
    if not user_id:
        return
    try:
        tenant_id = db.info.get("tenant_id")
        record_event(
            db,
            tenant_id=int(tenant_id) if tenant_id is not None else None,
            user_id=str(user_id),
            event=event,
            props=props,
        )
    except Exception:  # noqa: BLE001 - la medicion es secundaria
        db.rollback()


def emit_product_event_once(
    db: Session, event: str, props: dict | None = None
) -> None:
    """Como emit_product_event, pero solo la primera vez por actor.

    Para los eventos de activacion: sincronizar IBKR cada dia o publicar
    la decima tesis no debe engordar la tabla ni los conteos; la cifra
    que importa es la primera vez. Best-effort igual que el emisor base.
    """
    user_id = db.info.get("user_id")
    if not user_id:
        return
    try:
        existing = (
            db.query(ProductEvent.id)
            .filter(
                ProductEvent.actor_key == actor_key(str(user_id)),
                ProductEvent.event == event,
            )
            .first()
        )
    except Exception:  # noqa: BLE001 - la medicion es secundaria
        db.rollback()
        return
    if existing is None:
        emit_product_event(db, event, props)


def _local_day(moment: datetime) -> date:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(USER_TIMEZONE).date()


def summarize(rows: Iterable[EventRow], *, today: date) -> dict:
    """Metricas puras sobre filas (actor, evento, instante). Sin BD."""
    active_days: dict[str, set[date]] = defaultdict(set)
    first_event: dict[str, dict[str, date]] = defaultdict(dict)
    first_moment: dict[str, dict[str, datetime]] = defaultdict(dict)
    onboarding_steps: dict[str, set[str]] = defaultdict(set)
    event_counts: dict[str, int] = defaultdict(int)
    for row in rows:
        day = _local_day(row.occurred_at)
        if day > today:
            continue
        moment = row.occurred_at
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        active_days[row.actor_key].add(day)
        event_counts[row.event] += 1
        seen = first_event[row.actor_key]
        if row.event not in seen or day < seen[row.event]:
            seen[row.event] = day
        moments = first_moment[row.actor_key]
        if row.event not in moments or moment < moments[row.event]:
            moments[row.event] = moment
        if row.event == "onboarding_step_completed":
            step = (row.props or {}).get("step")
            if step in EVENT_PROPS["onboarding_step_completed"]["step"]:
                onboarding_steps[step].add(row.actor_key)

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
    funnel = dict.fromkeys(ACTIVATION_EVENTS, 0)
    for actor, seen in first_event.items():
        for name in ACTIVATION_EVENTS:
            if name in seen:
                funnel[name] += 1
        if all(name in seen for name in ACTIVATION_EVENTS):
            activated_at[actor] = max(seen[name] for name in ACTIVATION_EVENTS)
    days_to_activate = [
        (activated_at[actor] - min(active_days[actor])).days for actor in activated_at
    ]

    def _start_moment(actor: str) -> datetime:
        moments = first_moment[actor]
        return moments.get("account_created", min(moments.values()))

    def _minutes(actor: str, end: datetime) -> float:
        return max(0.0, (end - _start_moment(actor)).total_seconds() / 60.0)

    def _p90(values: list[float]) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        index = min(len(ordered) - 1, int(0.9 * len(ordered)))
        return round(ordered[index], 2)

    minutes_to_activate = [
        _minutes(actor, max(first_moment[actor][name] for name in ACTIVATION_EVENTS))
        for actor in activated_at
    ]
    within_5 = sum(1 for value in minutes_to_activate if value <= 5.0)
    decision_actors = {
        actor for actor, seen in first_event.items() if "decision_saved" in seen
    }
    minutes_to_decision = [
        _minutes(actor, first_moment[actor]["decision_saved"])
        for actor in decision_actors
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

    def retention_subset(actors: set[str], offset: int) -> dict:
        eligible = [
            a for a in actors if cohort_day[a] + timedelta(days=offset) <= today
        ]
        retained = [
            a for a in eligible if cohort_day[a] + timedelta(days=offset) in active_days[a]
        ]
        return {
            "eligible": len(eligible),
            "retained": len(retained),
            "rate": round(len(retained) / len(eligible), 4) if eligible else None,
        }

    activated_set = set(activated_at)
    not_activated_set = set(active_days) - activated_set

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
            "median_minutes_to_activate": (
                round(median(minutes_to_activate), 2) if minutes_to_activate else None
            ),
            "p90_minutes_to_activate": _p90(minutes_to_activate),
            "activated_within_5min": within_5,
            "activated_within_5min_rate": (
                round(within_5 / len(minutes_to_activate), 4)
                if minutes_to_activate
                else None
            ),
        },
        "onboarding_funnel_first_time": {
            step: len(onboarding_steps.get(step, set()))
            for step in sorted(EVENT_PROPS["onboarding_step_completed"]["step"])
        },
        "first_decision": {
            "actors": len(decision_actors),
            "activated_with_decision": len(decision_actors & activated_set),
            "activated_with_decision_rate": (
                round(len(decision_actors & activated_set) / len(activated_set), 4)
                if activated_set
                else None
            ),
            "median_minutes_to_first_decision": (
                round(median(minutes_to_decision), 2) if minutes_to_decision else None
            ),
        },
        "retention": {f"d{offset}": retention(offset) for offset in (1, 7, 30)},
        "retention_by_activation": {
            "activated": {
                f"d{offset}": retention_subset(activated_set, offset)
                for offset in (7, 30)
            },
            "not_activated": {
                f"d{offset}": retention_subset(not_activated_set, offset)
                for offset in (7, 30)
            },
        },
        "cohorts": cohorts,
        "event_counts": dict(sorted(event_counts.items())),
    }
