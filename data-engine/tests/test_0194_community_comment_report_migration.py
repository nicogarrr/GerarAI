"""0194 adds the report store without changing BCT-12 comment state."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


def test_report_table_fk_dedupe_and_guarded_downgrade(monkeypatch):
    path = Path(__file__).parents[1] / "alembic/versions/0194_community_comment_reports.py"
    spec = spec_from_file_location("community_comment_reports_migration", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "0193_community_comment_status"
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE tenants (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE community_thesis_comments (id INTEGER PRIMARY KEY, status VARCHAR(16))")
        conn.exec_driver_sql("INSERT INTO tenants VALUES (1), (2)")
        conn.exec_driver_sql("INSERT INTO community_thesis_comments VALUES (1, 'visible'), (2, 'hidden')")
        monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(conn)))
        module.upgrade()
        table = "community_thesis_comment_reports"
        insert = text(
            "INSERT INTO community_thesis_comment_reports "
            "(tenant_id, comment_id, user_id, reason, created_at, updated_at) "
            "VALUES (:tenant, 1, :actor, 'spam', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
        conn.execute(insert, {"tenant": 1, "actor": "a"})
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.execute(insert, {"tenant": 1, "actor": "b"})
        conn.execute(insert, {"tenant": 2, "actor": "c"})
        with pytest.raises(RuntimeError, match="moderation history"):
            module.downgrade()
        conn.exec_driver_sql("DELETE FROM community_thesis_comments WHERE id=1")
        assert conn.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0
        assert conn.exec_driver_sql("SELECT status FROM community_thesis_comments WHERE id=2").scalar_one() == "hidden"
        module.downgrade()
        assert not inspect(conn).has_table(table)
    engine.dispose()
