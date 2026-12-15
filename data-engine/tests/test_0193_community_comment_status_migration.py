from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_legacy_comment_markup_is_hidden_without_publishing_it_on_downgrade():
    path = (Path(__file__).resolve().parents[1] / "alembic" / "versions"
            / "0193_community_comment_status.py")
    spec = spec_from_file_location("community_comment_status", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE community_thesis_comments (id INTEGER PRIMARY KEY, body TEXT)")
        conn.execute(sa.text("INSERT INTO community_thesis_comments (id, body) VALUES (:id, :body)"), [
            {"id": 1, "body": "Comentario en texto plano"},
            {"id": 502, "body": "&lt;b&gt;Texto con marcado&lt;/b&gt;"},
        ])
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            statuses = conn.exec_driver_sql("SELECT status FROM community_thesis_comments ORDER BY id").scalars()
            assert statuses.all() == ["visible", "hidden"]
            with pytest.raises(RuntimeError, match="would republish"):
                migration.downgrade()
