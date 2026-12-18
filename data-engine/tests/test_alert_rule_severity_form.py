"""Severidad de regla coherente: formulario -> regla -> alerta -> bandeja.

Regresión (re-test 2026-12-19, alertas 7,75/10): la prioridad no se
podía elegir ni conservar. El formulario no tenía selector, la server
action y la API descartaban el campo, el servicio forzaba «medium» al
crear (también al recrear una regla existente) y la lista/edición no
enseñaban la severidad guardada aunque AlertRuleOut ya la devolvía.
Además, una crítica de precio del usuario se degradaba en el triaje
si la observación no traía fuente, mientras la vista la pintaba
crítica: bandeja y contadores no cuadraban con lo elegido.

Contrato: defecto «medium» sin elección expresa; la elegida se guarda
y se puede editar; silenciar no la resetea; valores fuera de escala
se rechazan; la crítica auto-evidenciada del usuario (precio) se
conserva y la noticia de opinión/genérica sigue degradada aunque la
regla pida crítica.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models.entities import Company
from app.services.alert_triage import TriageRow, effective_severity
from tests.auth_helpers import auth_settings, signed_request

SECRET = "alert-rule-severity-secret"
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


@pytest.fixture()
def world(monkeypatch):
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    suffix = uuid4().hex[:8]
    client = TestClient(main.app, raise_server_exceptions=False)

    def call(tenant, method, path, json_body=None, params=None):
        return signed_request(
            client, SECRET, f"{tenant}-{suffix}", f"user-{tenant}-{suffix}",
            method, path, json_body=json_body, params=params,
        )

    ticker = f"SV{suffix[:4].upper()}"
    with SessionLocal() as db:
        db.add(Company(
            ticker=ticker, name="Severity Co", exchange="NASDAQ",
            currency="USD", sector="Tech", industry="Software",
            company_type="standard", valuation_model="standard_dcf",
            special_sources=[], special_risks=[], factor_tags=[],
        ))
        db.commit()
    return call, ticker


def _create(call, ticker, **extra):
    body = {
        "ticker": ticker, "alert_type": "price_above",
        "operator": ">", "value": 150,
    }
    body.update(extra)
    return call("a", "POST", "/api/alerts", json_body=body)


def test_sin_eleccion_la_regla_nace_media_no_critica(world):
    call, ticker = world
    res = _create(call, ticker)
    assert res.status_code == 201, res.text
    assert res.json()["severity"] == "medium"


def test_severidad_elegida_se_guarda_y_se_lista(world):
    call, ticker = world
    res = _create(call, ticker, severity="critical")
    assert res.status_code == 201, res.text
    assert res.json()["severity"] == "critical"
    rules = call("a", "GET", "/api/alerts/rules").json()
    assert [r["severity"] for r in rules] == ["critical"]


def test_editar_severidad_y_silenciar_no_la_resetea(world):
    call, ticker = world
    rule_id = _create(call, ticker, severity="high").json()["id"]

    res = call("a", "PATCH", f"/api/alerts/rules/{rule_id}",
               json_body={"severity": "low"})
    assert res.status_code == 200, res.text
    assert res.json()["severity"] == "low"

    # Silenciar pasa por la misma edición: sin campo, conserva la elegida.
    until = (datetime.now(UTC) + timedelta(days=7)).isoformat()
    res = call("a", "PATCH", f"/api/alerts/rules/{rule_id}",
               json_body={"snoozed_until": until})
    assert res.status_code == 200, res.text
    assert res.json()["severity"] == "low"


def test_severidad_fuera_de_escala_se_rechaza(world):
    call, ticker = world
    assert _create(call, ticker, severity="info").status_code == 422
    assert _create(call, ticker, severity="urgentisima").status_code == 422
    rule_id = _create(call, ticker).json()["id"]
    res = call("a", "PATCH", f"/api/alerts/rules/{rule_id}",
               json_body={"severity": "info"})
    assert res.status_code == 422


def _row(**kw) -> TriageRow:
    base = dict(
        id=1, severity="critical", status="open",
        alert_type="price_above", title="AAA por encima de 150",
        company_id=100, ticker="AAA",
        triggered_at=NOW - timedelta(hours=1),
        created_at=NOW - timedelta(hours=1),
        user_rule=True,
    )
    base.update(kw)
    return TriageRow(**base)


def test_critica_de_precio_del_usuario_se_conserva_sin_fuente_de_noticia():
    # La evidencia es la condición disparada, como pinta la vista.
    assert effective_severity(_row(), NOW) == "critical"
    assert effective_severity(_row(severity="high"), NOW) == "high"
    # Automática sin evidencia verificable: no hereda crítica.
    assert effective_severity(_row(user_rule=False), NOW) != "critical"


def test_noticia_de_opinion_o_generica_no_es_critica_aunque_la_regla_lo_pida():
    for headline in (
        "Why Nvidia is a must-own stock",
        "Dow futures fall ahead of the open",
    ):
        row = _row(
            alert_type="news", title="Noticia sobre AAA",
            headline=headline, source_url="https://example.com/noticia",
            event_date=NOW - timedelta(hours=2),
            impact_direction="negative",
        )
        assert effective_severity(row, NOW) in ("low", "medium"), headline
