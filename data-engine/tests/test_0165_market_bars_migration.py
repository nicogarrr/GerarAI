"""0165 market_bars y market_gaps: upgrade, downgrade y adopcion no destructiva."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

from app.models.market_bar import MarketBar, MarketGap

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION = "0165_market_bars"
DOWN_REVISION = "0164_strategy_lab_verdicts"
TABLES = ("market_bars", "market_gaps")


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


def test_upgrade_creates_both_tables_and_downgrade_drops_them(tmp_path: Path) -> None:
    url = _url(tmp_path / "fresh.db")
    _alembic(url, "upgrade", REVISION)
    assert set(TABLES) <= _tables(url)
    engine = create_engine(url)
    try:
        unique = inspect(engine).get_unique_constraints("market_bars")
        assert any(
            set(u["column_names"]) == {"tenant_id", "symbol", "source", "interval", "ts_utc"} for u in unique
        )
    finally:
        engine.dispose()
    _alembic(url, "downgrade", "-1")
    assert not set(TABLES) & _tables(url)


def test_upgrade_adopts_preexisting_tables_and_downgrade_keeps_them(tmp_path: Path) -> None:
    url = _url(tmp_path / "adopted.db")
    _alembic(url, "upgrade", DOWN_REVISION)
    engine = create_engine(url)
    try:
        MarketBar.__table__.create(engine)
        MarketGap.__table__.create(engine)
        with engine.begin() as conn:
            for table in TABLES:
                conn.exec_driver_sql(f"DROP INDEX IF EXISTS ix_{table}_tenant_id")
    finally:
        engine.dispose()

    _alembic(url, "upgrade", REVISION)

    engine = create_engine(url)
    try:
        for table in TABLES:
            assert f"ix_{table}_tenant_id" in {ix["name"] for ix in inspect(engine).get_indexes(table)}
        with engine.connect() as conn:
            rows = sorted(conn.exec_driver_sql("SELECT revision, table_name FROM migration_adoption_log"))
        assert rows == [(REVISION, "market_bars"), (REVISION, "market_gaps")]
    finally:
        engine.dispose()

    _alembic(url, "downgrade", "-1")
    assert set(TABLES) <= _tables(url)


def test_upgrade_rejects_divergent_preexisting_table_and_touches_nothing(tmp_path: Path) -> None:
    url = _url(tmp_path / "divergent.db")
    _alembic(url, "upgrade", DOWN_REVISION)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE market_bars (id INTEGER PRIMARY KEY, symbol VARCHAR(5))")
    finally:
        engine.dispose()

    result = _alembic_run(url, "upgrade", REVISION)

    assert result.returncode != 0
    assert "NO coincide" in result.stderr
    assert "market_gaps" not in _tables(url)


def test_alembic_single_head(tmp_path: Path) -> None:
    result = _alembic_run(_url(tmp_path / "heads.db"), "heads")
    assert result.returncode == 0, result.stderr
    heads = [line for line in result.stdout.splitlines() if "(head)" in line]
    assert len(heads) == 1, f"heads multiples: {heads}"
    assert REVISION in heads[0]
