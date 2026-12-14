"""Opt-in de briefings de sesión por usuario.

Revision ID: 0187_session_briefing_preferences
Revises: 0186_tesis_version_fijada

Tabla nueva y vacía. Sin fila, el usuario no recibe briefings aunque el
despliegue encienda SESSION_BRIEFINGS_ENABLED. El upgrade no toca filas
existentes. El downgrade se niega si ya hay preferencias guardadas.
"""

import sqlalchemy as sa

from alembic import op

revision = "0187_session_briefing_preferences"
down_revision = "0186_tesis_version_fijada"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "session_briefing_preferences" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "session_briefing_preferences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_session_briefing_preference_owner"),
    )
    op.create_index(
        "ix_session_briefing_preferences_tenant_id",
        "session_briefing_preferences",
        ["tenant_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "session_briefing_preferences" not in sa.inspect(bind).get_table_names():
        return
    if bind.scalar(sa.text("SELECT 1 FROM session_briefing_preferences LIMIT 1")):
        raise RuntimeError(
            "Hay preferencias de briefings de sesión. Conserva la tabla al revertir."
        )
    op.drop_index(
        "ix_session_briefing_preferences_tenant_id",
        table_name="session_briefing_preferences",
    )
    op.drop_table("session_briefing_preferences")
