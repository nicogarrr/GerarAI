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
    for name in ("DB_STATEMENT_TIMEOUT_MS", "DB_POOL_TIMEOUT", "WORKERS_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)  # type: ignore[call-arg]


def test_proceso_http_sin_declarar_arranca_con_techo_60s(monkeypatch):
    settings = _settings(monkeypatch, WORKERS_ENABLED="false")
    assert settings.db_statement_timeout_ms == 60_000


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


def test_pool_timeout_explicito_se_respeta(monkeypatch):
    settings = _settings(
        monkeypatch, WORKERS_ENABLED="false", DB_POOL_TIMEOUT="12"
    )
    assert settings.db_pool_timeout == 12.0
