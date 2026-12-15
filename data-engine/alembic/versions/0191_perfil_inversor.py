"""Perfil inversor opt-in y cartera publica (pesos, nunca importes).

Revision ID: 0191_perfil_inversor
Revises: 0190_thesis_social

Tabla nueva y vacia: sin fila no hay perfil y ambos interruptores nacen
apagados (privado por defecto). El downgrade se niega si ya hay perfiles
creados: borrar la opt-in de un titular es decision suya, no de una
reversion de esquema.
"""

import sqlalchemy as sa

from alembic import op

revision = "0191_perfil_inversor"
down_revision = "0190_thesis_social"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "community_profiles" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "community_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id"),
            nullable=True,
        ),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("username", sa.String(20), nullable=False),
        sa.Column("bio", sa.String(280), nullable=False, server_default=""),
        sa.Column(
            "profile_public", sa.Boolean(), nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "portfolio_public", sa.Boolean(), nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "user_id", name="uq_community_profile_owner"),
        sa.UniqueConstraint("username", name="uq_community_profile_username"),
    )
    op.create_index(
        "ix_community_profiles_tenant_id", "community_profiles", ["tenant_id"])
    op.create_index(
        "ix_community_profiles_username", "community_profiles", ["username"])
    op.create_index(
        "ix_community_profiles_public", "community_profiles",
        ["profile_public", "updated_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if "community_profiles" not in sa.inspect(bind).get_table_names():
        return
    if bind.scalar(sa.text("SELECT 1 FROM community_profiles LIMIT 1")):
        raise RuntimeError(
            "Hay perfiles inversores creados. Conserva la tabla al revertir."
        )
    op.drop_index("ix_community_profiles_public", table_name="community_profiles")
    op.drop_index("ix_community_profiles_username", table_name="community_profiles")
    op.drop_index("ix_community_profiles_tenant_id", table_name="community_profiles")
    op.drop_table("community_profiles")
