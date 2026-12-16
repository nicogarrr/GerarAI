"""BCT-05 shadow projection: bulk/public activation is deliberately out of scope here."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import CommunityProfile, Tenant
from app.models.entities import CommunityAliasProjection
from app.services.community_alias_projection import (
    CurrentAliasState,
    apply_current_alias_projection,
    publicly_visible_alias_profile,
)


def test_projection_uses_stable_owner_and_exact_alias_slot_without_changing_any_profile():
    engine = sa.create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        a, b, c = (Tenant(external_id=key, name=key) for key in ("actor-a", "actor-b", "actor-c"))
        db.add_all((a, b, c))
        db.flush()
        profile_a = CommunityProfile(tenant_id=a.id, user_id="actor-a", username="luz_3",
                                     bio="Bio A", profile_public=True, portfolio_public=True)
        profile_b = CommunityProfile(tenant_id=b.id, user_id="actor-b", username="old_b",
                                     bio="Bio B", profile_public=True, portfolio_public=False)
        # Same user string under an unrelated tenant is not the auth actor.
        unrelated = CommunityProfile(tenant_id=c.id, user_id="actor-a", username="old_c", bio="Bio C")
        db.add_all((profile_a, profile_b, unrelated))
        db.commit()
        id_a, id_b, id_c = profile_a.id, profile_b.id, unrelated.id

        first = CurrentAliasState("actor-a", 1, "luz_3", 1)
        assert apply_current_alias_projection(db, first) == "saved"
        assert publicly_visible_alias_profile(db, first).id == id_a
        assert db.get(CommunityAliasProjection, id_c) is None
        assert db.get(CommunityAliasProjection, id_b) is None
        # Mongo has moved the alias to B. A's still-valid SQL snapshot is not a fallback.
        claimed = CurrentAliasState("actor-b", 1, "luz_3", 3)
        assert publicly_visible_alias_profile(db, claimed) is None
        assert apply_current_alias_projection(db, claimed) == "saved"
        assert publicly_visible_alias_profile(db, claimed).id == id_b
        assert publicly_visible_alias_profile(db, CurrentAliasState("actor-b", 1, "luz_3", 5)) is None
        assert publicly_visible_alias_profile(db, CurrentAliasState("actor-b", 1, None, None)) is None
        assert apply_current_alias_projection(db, CurrentAliasState("actor-a", 3, "luz_3", 5)) == "saved"
        assert apply_current_alias_projection(db, CurrentAliasState("actor-a", 2, "luz_nueva", 1)) == "no_change"
        assert db.get(CommunityAliasProjection, id_a).slot_version == 5
        assert db.get(CommunityAliasProjection, id_b).slot_version == 3
        db.commit()
        assert db.get(CommunityProfile, id_a).bio == "Bio A"
        assert db.get(CommunityProfile, id_a).profile_public and db.get(CommunityProfile, id_a).portfolio_public
        assert db.get(CommunityProfile, id_a).username == "luz_3"
        assert db.get(CommunityProfile, id_b).username == "old_b"
        assert db.get(CommunityProfile, id_c).bio == "Bio C"
        db.get(CommunityProfile, id_b).profile_public = False
        db.commit()
        assert publicly_visible_alias_profile(db, claimed) is None
    engine.dispose()


def test_projection_never_creates_a_profile_even_if_the_account_exists():
    engine = sa.create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(external_id="actor-a", name="A"))
        db.commit()
        state = CurrentAliasState("actor-a", 1, "luz_3", 1)
        assert apply_current_alias_projection(db, state) == "no_profile"
        assert publicly_visible_alias_profile(db, state) is None
        assert db.scalar(sa.select(sa.func.count()).select_from(CommunityProfile)) == 0
    engine.dispose()


def test_shadow_migration_does_not_change_live_username_and_cascades_on_account_deletion(monkeypatch):
    path = Path(__file__).parents[1] / "alembic/versions/0195_community_alias_projection.py"
    spec = spec_from_file_location("community_alias_projection_migration", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE community_profiles (id INTEGER PRIMARY KEY, username VARCHAR(20) UNIQUE)")
        conn.exec_driver_sql("INSERT INTO community_profiles VALUES (1, 'luz_3'), (2, 'otro')")
        monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(conn)))
        module.upgrade()
        conn.exec_driver_sql("INSERT INTO community_alias_projections VALUES (1, 'luz_3', 2, 3)")
        # A shadow can show a newer owner without renaming either live profile.
        conn.exec_driver_sql("INSERT INTO community_alias_projections VALUES (2, 'luz_3', 1, 5)")
        with pytest.raises(sa.exc.IntegrityError), conn.begin_nested():
            conn.exec_driver_sql("UPDATE community_alias_projections SET slot_version=NULL WHERE profile_id=2")
        assert conn.exec_driver_sql("SELECT username FROM community_profiles ORDER BY id").scalars().all() == [
            "luz_3", "otro",
        ]
        conn.exec_driver_sql("DELETE FROM community_profiles WHERE id=1")
        assert conn.exec_driver_sql("SELECT profile_id FROM community_alias_projections").scalar_one() == 2
        module.downgrade()
        assert not sa.inspect(conn).has_table("community_alias_projections")
    engine.dispose()
