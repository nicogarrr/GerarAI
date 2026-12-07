"""Bateria: aislamiento del dispatch de canales de salida (telegram) entre tenants.

El camino de envio es dispatch_pending: candidatas -> subscription_for ->
NotificationService.dispatch. Aqui se siembra el MISMO user_id en A y en B
(un usuario puede pertenecer a dos tenants), cada uno con su binding, su
suscripcion price_alert y una alerta abierta, y se captura el envio con un
double de NotificationService.

Sondas:
1. dispatch_pending en la sesion de A solo despacha la alerta de A: la de B
   no recibe envio, ni canales, ni filas de AlertDelivery (ni siquiera la
   marca "skipped" escrita desde la sesion de A seria aceptable: es una
   escritura cruzada).
2. Simetrico en la sesion de B.

Mutantes (aplicados y medidos):
- M1: consulta de candidatas sin `ResearchAlert.tenant_id == tenant` y con
  include_all_tenants=True. MEDIDO: la guarda de alert_category evita el
  ENVIO cruzado (no se despacha nada de B), pero la marca de skips escribe
  una fila AlertDelivery para la alerta de B DESDE la sesion de A: escritura
  cruzada que la sonda 1 caza (deliveries de B no vacios). Rojo en ambas.
- M2: M1 + alert_category sin la guarda de tenant -> la sesion de A despacha
  TAMBIEN la alerta de B (redispatched=2, candidates=2): envio cruzado real.
  Rojo.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal, init_db
from app.models import AlertDelivery, AlertSubscription, ResearchAlert, Tenant
from app.models.entities import TelegramChatBinding
from app.services import outbound_alerts
from app.services.notification_service import NotificationService

YESTERDAY = datetime.now(UTC) - timedelta(days=1)


@pytest.fixture()
def world(monkeypatch):
    init_db()
    suffix = uuid4().hex[:8]
    user = f"compartido-{suffix}"
    sent: list[tuple[int, int | None]] = []
    monkeypatch.setattr(
        NotificationService,
        "dispatch",
        lambda self, db, alert: sent.append((alert.id, alert.tenant_id)),
    )

    db = SessionLocal()
    try:
        tenants = {}
        for name in ("a", "b"):
            row = Tenant(external_id=f"disp-{name}-{suffix}", name=f"Disp {name}")
            db.add(row)
            db.flush()
            tenants[name] = row.id
        alerts = {}
        for name, pk in tenants.items():
            chat = f"9{int(suffix, 16) % 899_999_999 + 100_000_000}{0 if name == 'a' else 1}"
            db.add(TelegramChatBinding(tenant_id=pk, user_id=user, chat_id=chat))
            db.add(
                AlertSubscription(
                    tenant_id=pk,
                    user_id=user,
                    event_type="price_alert",
                    enabled=True,
                    chat_id=chat,
                    enabled_at=YESTERDAY,
                )
            )
            alert = ResearchAlert(
                tenant_id=pk,
                alert_type="price_above",
                title=f"Alerta {name} {suffix}",
                message=f"Mensaje privado {name} {suffix}",
                fingerprint=f"fp-{name}-{suffix}",
                status="open",
                channels=[],
            )
            db.add(alert)
            db.flush()
            alerts[name] = alert.id
        db.commit()
    finally:
        db.close()
    return {"tenants": tenants, "alerts": alerts, "user": user, "sent": sent}


def _session(tenant_pk: int, user: str):
    db = SessionLocal()
    db.info["tenant_id"] = tenant_pk
    db.info["user_id"] = user
    return db


def _alert_state(alert_id: int) -> tuple[list, list]:
    """(channels, channels de AlertDelivery) de una alerta, con bypass de tenant."""
    db = SessionLocal()
    try:
        alert = db.scalars(
            select(ResearchAlert)
            .where(ResearchAlert.id == alert_id)
            .execution_options(include_all_tenants=True)
        ).one()
        deliveries = db.scalars(
            select(AlertDelivery.channel)
            .where(AlertDelivery.alert_id == alert_id)
            .execution_options(include_all_tenants=True)
        ).all()
        return list(alert.channels or []), list(deliveries)
    finally:
        db.close()


def _dispatch_in_session(world, who: str) -> dict:
    db = _session(world["tenants"][who], world["user"])
    try:
        return outbound_alerts.dispatch_pending(db)
    finally:
        db.close()


# 1. En la sesion de A: solo la alerta de A se despacha; la de B queda
# intacta (sin envio, sin canales, sin filas de entrega).
def test_dispatch_en_sesion_a_solo_toca_lo_de_a(world):
    stats = _dispatch_in_session(world, "a")
    alert_a = world["alerts"]["a"]
    alert_b = world["alerts"]["b"]

    assert stats["redispatched"] == 1, stats
    assert world["sent"] == [(alert_a, world["tenants"]["a"])]

    channels_a, deliveries_a = _alert_state(alert_a)
    assert channels_a == ["telegram"]
    channels_b, deliveries_b = _alert_state(alert_b)
    assert channels_b == []
    assert deliveries_b == []


# 2. Simetrico: en la sesion de B solo se toca lo de B (tras la pasada de A,
# que ya entrego la suya).
def test_dispatch_en_sesion_b_solo_toca_lo_de_b(world):
    _dispatch_in_session(world, "a")
    world["sent"].clear()

    stats = _dispatch_in_session(world, "b")
    alert_b = world["alerts"]["b"]
    assert stats["redispatched"] == 1, stats
    assert world["sent"] == [(alert_b, world["tenants"]["b"])]
    channels_b, _deliveries_b = _alert_state(alert_b)
    assert channels_b == ["telegram"]
