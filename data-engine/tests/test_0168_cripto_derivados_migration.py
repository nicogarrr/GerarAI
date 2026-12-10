"""0168 cripto_derivados: upgrade, downgrade y adopcion no destructiva."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

from app.models.cripto_derivados import CriptoFunding, CriptoOiSnapshot, CriptoVela

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION = "0168_cripto_derivados"
DOWN_REVISION = "0167_strategy_lab_prereg"
TABLES = ("cripto_velas", "cripto_funding", "cripto_oi_snapshots")
MODELS = (CriptoVela, CriptoFunding, CriptoOiSnapshot)


def _alembic_run(database_url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=DATA_ENGINE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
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


def test_upgrade_creates_the_three_tables_and_downgrade_drops_them(tmp_path: Path) -> None:
    url = _url(tmp_path / "fresh.db")
    _alembic(url, "upgrade", REVISION)
    assert set(TABLES) <= _tables(url)
    engine = create_engine(url)
    try:
        unique = inspect(engine).get_unique_constraints("cripto_velas")
        assert any(
            set(u["column_names"]) == {"tenant_id", "simbolo", "fuente", "intervalo_min", "ts_utc"}
            for u in unique
        )
        nullable = {c["name"]: c["nullable"] for c in inspect(engine).get_columns("cripto_funding")}
        assert nullable["proxima_tasa"] is True and nullable["tasa"] is False
    finally:
        engine.dispose()
    _alembic(url, "downgrade", "-1")
    assert not set(TABLES) & _tables(url)


def test_upgrade_adopts_preexisting_tables_and_downgrade_keeps_them(tmp_path: Path) -> None:
    url = _url(tmp_path / "adopted.db")
    _alembic(url, "upgrade", DOWN_REVISION)
    engine = create_engine(url)
    try:
        for model in MODELS:
            model.__table__.create(engine)
        with engine.begin() as conn:
            for table in TABLES:
                conn.exec_driver_sql(f"DROP INDEX IF EXISTS ix_{table}_tenant_id")
    finally:
        engine.dispose()

    _alembic(url, "upgrade", REVISION)

    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        for table in TABLES:
            assert any(
                ix["name"] == f"ix_{table}_tenant_id" for ix in inspector.get_indexes(table)
            )
        assert inspector.has_table("migration_adoption_log")
    finally:
        engine.dispose()

    _alembic(url, "downgrade", "-1")
    # Las tablas adoptadas NO se destruyen en downgrade: solo se quitan los indices creados.
    assert set(TABLES) <= _tables(url)
