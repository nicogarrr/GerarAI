"""Barrido adversarial de bordes compartidos: paper-trading y propicks.

El paper trading es privado del tenant (propuestas, scoreboard, cierres): una
fuga aqui expone la estrategia simulada del usuario. Los runs del embudo
propicks son FUNGIBLES entre workspaces por diseño (salida determinista de
datos publicos de mercado): la lectura cruzada es intencional y llega marcada
shared=True, pero la escritura debe quedar en el tenant que la pide.

Patron: A siembra (propuesta con clave marca, run + candidato, snapshot
mensual) y B ataca por la API firmada.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import main
from app.core import auth as auth_module
from app.core.database import SessionLocal, init_db
from app.models import Company, ProPickCandidate, ProPickRun, Tenant
from app.models.paper_trading import PaperTrade
from app.models.propick_snapshot import PropickSnapshot
from tests.auth_helpers import auth_settings, signed_request

SECRET = "propicks-paper-sweep-secret-with-32-chars"


def _no_network(monkeypatch) -> None:
    import socket

    real = socket.create_connection

    def local_only(address, *args, **kwargs):
        host = address[0] if isinstance(address, tuple) else address
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise OSError(f"network disabled in propicks sweep: {host}")
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", local_only)
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "testserver")


@pytest.fixture()
def env(monkeypatch):
    _no_network(monkeypatch)
    init_db()
    monkeypatch.setattr(
        auth_module,
        "get_settings",
        lambda: auth_settings(strict=True, secret=SECRET, app_env="test"),
    )
    from app.workers import dramatiq_app

    monkeypatch.setattr(dramatiq_app.broker, "enqueue", lambda message, delay=None: message)
    suffix = uuid4().hex[:8]
    client = TestClient(main.app, raise_server_exceptions=False)

    def call(tenant: str, method: str, path: str, json_body=None, params=None, headers=None, user=None):
        return signed_request(
            client, SECRET, f"{tenant}-{suffix}", user or f"user-{tenant}-{suffix}",
            method, path, json_body=json_body, params=params, headers=headers,
        )

    ensured = call("a", "POST", "/api/companies/ensure", {"ticker": "MSFT"})
    assert ensured.status_code in (200, 201), ensured.text

    def tenant_id(tenant: str) -> int:
        with SessionLocal() as db:
            row = db.scalar(select(Tenant).where(Tenant.external_id == f"{tenant}-{suffix}"))
            assert row is not None
            return row.id

    def company_id() -> int:
        with SessionLocal() as db:
            row = db.scalar(select(Company).where(Company.ticker == "MSFT"))
            assert row is not None
            return row.id

    return {"call": call, "client": client, "suffix": suffix,
            "tenant_id": tenant_id, "company_id": company_id}


def _proposal_body(key: str, ticker: str = "MSFT") -> dict:
    return {
        "proposal_key": key, "ticker": ticker, "direction": "long",
        "horizon": "short",
        "thesis": "tesis de prueba con mas de veinte caracteres",
        "conviction": "0.5", "proposed_entry": "100", "stop": "90",
        "target": "120", "quantity": "1",
        "inference_basis": "base de inferencia de prueba",
    }


def _seed_run(env) -> int:
    with SessionLocal() as db:
        run = ProPickRun(
            tenant_id=env["tenant_id"]("a"), as_of=datetime.now(UTC),
            status="completed", funnel_version="t", universe_size=10,
            passed_count=1, top_n=20, params={},
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        candidate = ProPickCandidate(
            tenant_id=env["tenant_id"]("a"), run_id=run.id,
            company_id=env["company_id"](), passed=True, rank=1, score=9.9,
        )
        db.add(candidate)
        db.commit()
        return run.id


# ------------------------------------------------------------- paper trading


def test_paper_proposals_y_scoreboard_aislados(env):
    call = env["call"]
    # Linea base de B ANTES de sembrar A: la ausencia de marcador no basta
    # (una clave podria no renderizarse); la estadistica de B no puede moverse.
    base_props = call("b", "GET", "/api/paper-trading/proposals")
    assert base_props.status_code == 200, base_props.text
    base_score = call("b", "GET", "/api/paper-trading/scoreboard")
    assert base_score.status_code == 200, base_score.text

    key = f"ClavePrivada-{env['suffix']}"
    created = call("a", "POST", "/api/paper-trading/proposals", _proposal_body(key))
    assert created.status_code == 201, created.text

    proposals_b = call("b", "GET", "/api/paper-trading/proposals")
    assert proposals_b.status_code == 200, proposals_b.text
    assert proposals_b.json() == base_props.json()

    by_ticker_b = call("b", "GET", "/api/paper-trading/proposals", params={"ticker": "MSFT"})
    assert by_ticker_b.status_code == 200, by_ticker_b.text
    assert key not in by_ticker_b.text

    scoreboard_b = call("b", "GET", "/api/paper-trading/scoreboard")
    assert scoreboard_b.status_code == 200, scoreboard_b.text

    def _estable(payload: dict) -> dict:
        # calculado_en se genera por llamada; el resto del cuadro es
        # funcion de las filas y no puede moverse con la siembra de A.
        estable = {k: (dict(v) if isinstance(v, dict) else v) for k, v in payload.items()}
        estable.get("calibracion", {}).pop("calculado_en", None)
        return estable

    assert _estable(scoreboard_b.json()) == _estable(base_score.json())


def test_paper_close_cruzado_404_uniforme_sin_escritura(env):
    call = env["call"]
    key = f"CierrePrivado-{env['suffix']}"
    created = call("a", "POST", "/api/paper-trading/proposals", _proposal_body(key))
    assert created.status_code == 201, created.text
    trade_id = created.json()["id"]

    close_b = call("b", "POST", f"/api/paper-trading/proposals/{trade_id}/close")
    close_unknown = call("b", "POST", "/api/paper-trading/proposals/999999999/close")
    assert close_b.status_code == 404, close_b.text
    assert close_unknown.status_code == 404
    assert close_b.text == close_unknown.text  # sin oraculo de existencia

    with SessionLocal() as db:
        row = db.get(PaperTrade, trade_id)
        assert row is not None
        assert row.status != "closed"
        assert row.tenant_id == env["tenant_id"]("a")


def test_misma_clave_en_los_dos_tenants_no_colisiona(env):
    call = env["call"]
    key = f"MismaClave-{env['suffix']}"
    created_a = call("a", "POST", "/api/paper-trading/proposals", _proposal_body(key))
    assert created_a.status_code == 201, created_a.text

    # La unicidad es por (tenant, clave): B puede usar la misma clave y la
    # fila de A queda intacta.
    created_b = call("b", "POST", "/api/paper-trading/proposals", _proposal_body(key))
    assert created_b.status_code == 201, created_b.text
    assert created_b.json()["id"] != created_a.json()["id"]

    with SessionLocal() as db:
        row_a = db.get(PaperTrade, created_a.json()["id"])
        assert row_a.tenant_id == env["tenant_id"]("a")


# ------------------------------------------------------------------ propicks


def test_propick_run_lectura_compartida_solo_lectura(env):
    """Diseno: los runs del embudo son fungibles entre workspaces. B puede
    LEER el run de A (llega marcado shared=True) pero no existe ruta de
    escritura sobre runs ajenos."""
    call = env["call"]
    run_id = _seed_run(env)

    detail_b = call("b", "GET", f"/api/propicks/runs/{run_id}")
    assert detail_b.status_code == 200, detail_b.text
    assert detail_b.json()["shared"] is True

    # Sin verbos de escritura sobre el run ajeno.
    for method in ("PATCH", "PUT", "DELETE"):
        response = call("b", method, f"/api/propicks/runs/{run_id}")
        assert response.status_code in (404, 405), f"{method}: {response.status_code}"

    with SessionLocal() as db:
        run = db.get(ProPickRun, run_id)
        assert run.tenant_id == env["tenant_id"]("a")
        candidate = db.scalar(select(ProPickCandidate).where(
            ProPickCandidate.run_id == run_id))
        assert candidate.tenant_id == env["tenant_id"]("a")


def test_propick_run_fallback_solo_runs_utiles(env):
    """El fallback shared de GET /runs/{id} sigue la misma regla que
    list_runs: solo sirve runs COMPLETED con passed_count>0. Un run vacio o
    fallido de otro tenant es 404: no se enumeran metadatos por id
    secuencial."""
    call = env["call"]
    for status, passed in (("completed", 0), ("failed", 3), ("running", 5)):
        with SessionLocal() as db:
            run = ProPickRun(
                tenant_id=env["tenant_id"]("a"), as_of=datetime.now(UTC),
                status=status, funnel_version="t", universe_size=10,
                passed_count=passed, top_n=20, params={},
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            run_id = run.id

        response = call("b", "GET", f"/api/propicks/runs/{run_id}")
        assert response.status_code == 404, (
            f"run {status}/passed={passed} servido a B: {response.status_code}"
        )


def test_propick_snapshot_mensual_aislado(env):
    call = env["call"]
    marker = f"SnapshotPrivado-{env['suffix']}"
    with SessionLocal() as db:
        row = PropickSnapshot(
            tenant_id=env["tenant_id"]("a"), month="2024-01",
            as_of=datetime(2024, 1, 31, tzinfo=UTC), funnel_version="t",
            universe_size=10, passed_count=1,
            payload={"picks": [{"ticker": marker}]},
        )
        db.add(row)
        db.commit()

    snapshots_b = call("b", "GET", "/api/propicks/snapshots")
    assert snapshots_b.status_code == 200, snapshots_b.text
    # Ni el mes ni la longitud (passed_count) del snapshot de A: B no tiene
    # snapshots, asi que la lista debe estar vacia del todo.
    assert snapshots_b.json() == []
    assert "2024-01" not in snapshots_b.text

    track_b = call("b", "GET", "/api/propicks/track-record")
    assert track_b.status_code == 200, track_b.text
    assert marker not in track_b.text
