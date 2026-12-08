"""0161 valuation_level_states: alta y downgrade."""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION = "0161_valuation_level_states"
DOWN_REVISION = "0160_thesis_argument_checks"


def _alembic(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": database_url}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=DATA_ENGINE_DIR, env=env, capture_output=True, text=True, timeout=180,
    )


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_upgrade_creates_and_downgrade_drops(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"
    assert _alembic(url, "upgrade", REVISION).returncode == 0
    assert "valuation_level_states" in _tables(url)
    engine = create_engine(url)
    try:
        uniques = inspect(engine).get_unique_constraints("valuation_level_states")
        assert any(tuple(u["column_names"]) == ("tenant_id", "symbol") for u in uniques)
    finally:
        engine.dispose()
    result = _alembic(url, "downgrade", DOWN_REVISION)
    assert result.returncode == 0, result.stderr
    assert "valuation_level_states" not in _tables(url)
