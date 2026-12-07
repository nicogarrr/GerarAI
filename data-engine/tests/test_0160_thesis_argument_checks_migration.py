"""0160 thesis_argument_checks: upgrade crea la tabla, es idempotente, downgrade la quita."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

DATA_ENGINE_DIR = Path(__file__).resolve().parents[1]
REVISION = "0160_thesis_argument_checks"
DOWN_REVISION = "0159_analyst_consensus_nullable"
TABLE = "thesis_argument_checks"


def _alembic(database_url: str, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url}
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=DATA_ENGINE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stderr


def _columns(database_url: str) -> dict | None:
    engine = create_engine(database_url)
    try:
        insp = inspect(engine)
        if TABLE not in insp.get_table_names():
            return None
        return {c["name"]: c for c in insp.get_columns(TABLE)}
    finally:
        engine.dispose()


def test_upgrade_creates_table_and_downgrade_drops_it(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    _alembic(url, "upgrade", DOWN_REVISION)
    assert _columns(url) is None
    _alembic(url, "upgrade", REVISION)
    cols = _columns(url)
    assert cols is not None
    assert {
        "company_id",
        "side",
        "argument",
        "status",
        "source_url",
        "source_date",
        "next_check_date",
        "tenant_id",
    } <= set(cols)
    assert cols["source_url"]["nullable"] is True
    assert cols["argument"]["nullable"] is False
    _alembic(url, "downgrade", DOWN_REVISION)
    assert _columns(url) is None
