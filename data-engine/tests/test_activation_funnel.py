"""Embudo de activación derivado: mediana, hitos ausentes y sin ids.

El servicio agrega desde Tenant/WatchItem/Transaction/ThesisVersion/
AlertRule (created_at) sin endpoint y sin identificadores en la salida.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    AlertRule,
    Company,
    Portfolio,
    Tenant,
    ThesisVersion,
    Transaction,
    WatchItem,
)
from app.services.activation_funnel import (
    build_activation_funnel,
    compute_activation_funnel,
    format_activation_funnel,
)

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _stat(funnel, key):
    return next(s for s in funnel.milestones if s.key == key)


def test_median_and_share_per_milestone():
    tenants = {1: T0, 2: T0, 3: T0, 4: T0}
    reached = {
        # 3 de 4 tenants; horas 2, 4, 12 -> mediana 4
        "watchlist_2": {
            1: T0 + timedelta(hours=2),
            2: T0 + timedelta(hours=4),
            3: T0 + timedelta(hours=12),
        },
        # 2 de 4; horas 10 y 30 -> mediana par = 20
        "first_transaction": {
            1: T0 + timedelta(hours=10),
            2: T0 + timedelta(hours=30),
        },
    }
    funnel = compute_activation_funnel(tenants, reached)

    assert funnel.tenants_total == 4
    watch = _stat(funnel, "watchlist_2")
    assert watch.tenants_reached == 3
    assert watch.share_percent == 75.0
    assert watch.median_hours_to_reach == 4.0
    txn = _stat(funnel, "first_transaction")
    assert txn.tenants_reached == 2
    assert txn.share_percent == 50.0
    assert txn.median_hours_to_reach == 20.0


def test_absent_milestone_is_declared_zero_not_invented():
    funnel = compute_activation_funnel({1: T0, 2: T0}, {})

    for stat in funnel.milestones:
        assert stat.tenants_reached == 0
        assert stat.share_percent == 0.0
        assert stat.median_hours_to_reach is None
    text = format_activation_funnel(funnel)
    assert "Primera tesis: 0 (0,0 % de los tenants), mediana: sin datos" in text


def test_no_tenants_is_zero_everywhere():
    funnel = compute_activation_funnel({}, {"first_alert": {9: T0}})

    assert funnel.tenants_total == 0
    assert all(s.tenants_reached == 0 for s in funnel.milestones)
    assert all(s.share_percent == 0.0 for s in funnel.milestones)


def test_unknown_tenant_and_negative_duration_do_not_fabricate_median():
    tenants = {1: T0, 2: T0}
    reached = {
        "first_thesis": {
            1: T0 - timedelta(hours=5),  # sembrado antes del alta
            2: T0 + timedelta(hours=6),
            999: T0 + timedelta(hours=1),  # tenant desconocido: no cuenta
        }
    }
    funnel = compute_activation_funnel(tenants, reached)

    thesis = _stat(funnel, "first_thesis")
    assert thesis.tenants_reached == 2
    # La duración negativa cuenta como hito pero no entra en la mediana.
    assert thesis.median_hours_to_reach == 6.0


def test_output_carries_no_identifiers():
    secret_id = 987654
    tenants = {secret_id: T0, 123456: T0}
    reached = {"first_alert": {secret_id: T0 + timedelta(hours=3)}}
    funnel = compute_activation_funnel(tenants, reached)

    text = format_activation_funnel(funnel)
    payload = json.dumps(asdict(funnel))
    assert str(secret_id) not in text
    assert str(secret_id) not in payload
    assert "123456" not in text
    assert "tenant_id" not in payload
    # El límite honesto viaja en el propio informe.
    assert "no desde la solicitud de acceso" in text


def test_build_from_tables_watchlist_needs_second_item():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        bind=engine,
        tables=[
            Tenant.__table__,
            Portfolio.__table__,
            Company.__table__,
            WatchItem.__table__,
            Transaction.__table__,
            ThesisVersion.__table__,
            AlertRule.__table__,
        ],
    )
    with Session(engine) as session:
        session.add_all(
            [
                Tenant(id=1, external_id="t-1", created_at=T0),
                Tenant(id=2, external_id="t-2", created_at=T0),
                Company(
                    id=1,
                    ticker="ACME",
                    name="Acme",
                    exchange="NASDAQ",
                    company_type="operating",
                    valuation_model="dcf",
                ),
            ]
        )
        session.add_all(
            [
                # Tenant 1: segunda seguida a las 8 h -> hito watchlist_2.
                WatchItem(tenant_id=1, symbol="AAA", created_at=T0 + timedelta(hours=1)),
                WatchItem(tenant_id=1, symbol="BBB", created_at=T0 + timedelta(hours=8)),
                # Tenant 2: solo una seguida -> no alcanza el hito.
                WatchItem(tenant_id=2, symbol="AAA", created_at=T0 + timedelta(hours=1)),
                # Fila legada sin tenant: no se atribuye a nadie.
                WatchItem(tenant_id=None, symbol="CCC", created_at=T0),
                Transaction(
                    tenant_id=1,
                    trade_date=date(2020, 1, 1),  # histórico importado
                    action="buy",
                    created_at=T0 + timedelta(hours=24),
                ),
                ThesisVersion(
                    tenant_id=2,
                    company_id=1,
                    thesis_markdown="tesis",
                    executive_summary="resumen",
                    created_at=T0 + timedelta(hours=48),
                ),
                # Sin AlertRule: hito ausente = 0 declarado.
            ]
        )
        session.commit()

        funnel = build_activation_funnel(session)

    assert funnel.tenants_total == 2
    watch = _stat(funnel, "watchlist_2")
    assert (watch.tenants_reached, watch.median_hours_to_reach) == (1, 8.0)
    txn = _stat(funnel, "first_transaction")
    # created_at (cuándo entró), no el trade_date histórico de 2020.
    assert (txn.tenants_reached, txn.median_hours_to_reach) == (1, 24.0)
    thesis = _stat(funnel, "first_thesis")
    assert (thesis.tenants_reached, thesis.share_percent) == (1, 50.0)
    alert = _stat(funnel, "first_alert")
    assert alert.tenants_reached == 0
    assert alert.median_hours_to_reach is None
