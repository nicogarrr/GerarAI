"""0169 crypto_signals: upgrade, downgrade y adopcion no destructiva."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

from app.models.cripto_signal import CriptoSignal

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION = "0169_crypto_signals"
DOWN_REVISION = "0168_cripto_derivados"
TABLE = "crypto_signals"


def _alembic(database_url: str, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=DATA_ENGINE_DIR, env=env, capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, result.stderr


def _url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_upgrade_creates_and_downgrade_drops(tmp_path: Path) -> None:
    url = _url(tmp_path / "fresh.db")
    _alembic(url, "upgrade", REVISION)
    assert TABLE in _tables(url)
    engine = create_engine(url)
    try:
        unique = inspect(engine).get_unique_constraints(TABLE)
        assert any(
            set(u["column_names"]) == {"tenant_id", "simbolo", "tipo", "ts_dato_utc"} for u in unique
        )
    finally:
        engine.dispose()
    _alembic(url, "downgrade", "-1")
    assert TABLE not in _tables(url)


def test_upgrade_adopts_preexisting_and_downgrade_keeps(tmp_path: Path) -> None:
    url = _url(tmp_path / "adopted.db")
    _alembic(url, "upgrade", DOWN_REVISION)
    engine = create_engine(url)
    try:
        CriptoSignal.__table__.create(engine)
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP INDEX IF EXISTS ix_{TABLE}_tenant_id")
    finally:
        engine.dispose()
    _alembic(url, "upgrade", REVISION)
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        assert any(ix["name"] == f"ix_{TABLE}_tenant_id" for ix in inspector.get_indexes(TABLE))
        assert inspector.has_table("migration_adoption_log")
    finally:
        engine.dispose()
    _alembic(url, "downgrade", "-1")
    assert TABLE in _tables(url)  # adoptada: el downgrade NO la destruye
