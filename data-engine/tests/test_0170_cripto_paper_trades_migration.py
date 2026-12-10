"""0170 crypto_paper_trades: upgrade, adopcion validada y downgrade selectivo (patron 0169)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

from app.models.cripto_paper import CriptoPaperTrade

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION = "0170_cripto_paper_trades"
DOWN_REVISION = "0169_crypto_signals"
TABLE = "crypto_paper_trades"


def _alembic_run(database_url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=DATA_ENGINE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


def _alembic(database_url: str, *args: str) -> None:
    result = _alembic_run(database_url, *args)
    assert result.returncode == 0, result.stderr


def _url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_upgrade_crea_la_tabla_y_downgrade_la_borra(tmp_path: Path) -> None:
    url = _url(tmp_path / "fresh.db")
    _alembic(url, "upgrade", REVISION)
    assert TABLE in _tables(url)
    engine = create_engine(url)
    try:
        unique = inspect(engine).get_unique_constraints(TABLE)
        assert any(set(u["column_names"]) == {"tenant_id", "signal_id"} for u in unique)
        nullable = {c["name"]: c["nullable"] for c in inspect(engine).get_columns(TABLE)}
        assert nullable["salida_precio"] is True and nullable["entrada_precio"] is False
    finally:
        engine.dispose()
    _alembic(url, "downgrade", "-1")
    assert TABLE not in _tables(url)


def test_upgrade_adopta_tabla_preexistente_y_downgrade_la_conserva(tmp_path: Path) -> None:
    url = _url(tmp_path / "adopted.db")
    _alembic(url, "upgrade", DOWN_REVISION)
    engine = create_engine(url)
    try:
        CriptoPaperTrade.__table__.create(engine)
    finally:
        engine.dispose()
    _alembic(url, "upgrade", REVISION)
    assert TABLE in _tables(url)
    _alembic(url, "downgrade", "-1")
    # La tabla adoptada NO se destruye: puede tener resultados de simulacion.
    assert TABLE in _tables(url)
