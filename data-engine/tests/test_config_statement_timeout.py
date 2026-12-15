"""Techo SQL por defecto (A16): el proceso HTTP no depende del compose.

Medido en produccion el 12-dic-2026: DB_STATEMENT_TIMEOUT_MS no llegaba al
contenedor backend (compose de la VM desactualizado) y el techo de #8034
estaba apagado (statement_timeout_ms: 0 en /api/backend-status). El defecto
debe ser seguro sin depender de que el compose declare la variable, sin
imponer el techo a workers/scheduler (backfills legitimos >60 s) ni pisar
un valor explicito del operador.
"""

import pytest

from app.core.config import Settings


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for name in ("DB_STATEMENT_TIMEOUT_MS", "DB_POOL_TIMEOUT", "WORKERS_ENABLED",
                     "IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_proceso_http_sin_declarar_arranca_con_techo_20s(monkeypatch):
    # 60 s dejaba retener la conexion muy por encima del presupuesto
    # del cliente web (8/15 s); 20 s = global + margen (2026-12-15).
    settings = _settings(monkeypatch, WORKERS_ENABLED="false")
    assert settings.db_statement_timeout_ms == 20_000


def test_techo_http_explicito_alto_se_acota(monkeypatch):
    # Un compose viejo que declare 60000 no reabre el techo en HTTP,
    # pero el 0 explicito (via de escape) se respeta (test siguiente).
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="false", DB_STATEMENT_TIMEOUT_MS="60000"
    )
    assert settings.db_statement_timeout_ms == 20_000


def test_workers_sin_declarar_siguen_sin_techo(monkeypatch):
    assert _settings(monkeypatch).db_statement_timeout_ms == 0
    assert _settings(monkeypatch, WORKERS_ENABLED="true").db_statement_timeout_ms == 0


def test_valor_explicito_se_respeta_incluido_cero(monkeypatch):
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="false", DB_STATEMENT_TIMEOUT_MS="0"
    )
    assert settings.db_statement_timeout_ms == 0
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="true", DB_STATEMENT_TIMEOUT_MS="45000"
    )
    assert settings.db_statement_timeout_ms == 45_000


def test_proceso_http_sin_declarar_espera_pool_5s(monkeypatch):
    """Pool saturado: el HTTP no espera 30 s tras el timeout del cliente."""
    settings = _settings(monkeypatch, WORKERS_ENABLED="false")
    assert settings.db_pool_timeout == 5.0


def test_workers_sin_declarar_conservan_espera_pool_30s(monkeypatch):
    assert _settings(monkeypatch).db_pool_timeout == 30.0
    assert _settings(monkeypatch, WORKERS_ENABLED="true").db_pool_timeout == 30.0


def test_pool_timeout_explicito_alto_se_acota_en_http(monkeypatch):
    # Produccion declaraba DB_POOL_TIMEOUT=30 en el backend y eso
    # anulaba el fail-fast de 5 s (medido en el contenedor 2026-12-15).
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="false", DB_POOL_TIMEOUT="30"
    )
    assert settings.db_pool_timeout == 5.0
    # Un valor menor explicito si se respeta, y en workers no hay techo.
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="false", DB_POOL_TIMEOUT="2"
    )
    assert settings.db_pool_timeout == 2.0
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="true", DB_POOL_TIMEOUT="30"
    )
    assert settings.db_pool_timeout == 30.0


def test_idle_in_transaction_http_acotado_30s(monkeypatch):
    # Retenciones idle-in-transaction de hasta 96 s medidas en prod con
    # el techo de 120 s; en HTTP se acota a 30 s, workers conservan 120 s.
    assert _settings(monkeypatch, WORKERS_ENABLED="false").idle_in_transaction_session_timeout_ms == 30_000
    assert _settings(monkeypatch, WORKERS_ENABLED="true").idle_in_transaction_session_timeout_ms == 120_000
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="false",
        IDLE_IN_TRANSACTION_SESSION_TIMEOUT_MS="0",
    )
    assert settings.idle_in_transaction_session_timeout_ms == 0
