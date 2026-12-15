"""Claves de la API pública v1 por usuario.

Revision ID: 0188_api_keys
Revises: 0187_session_briefings

Tabla nueva y vacía: nadie tiene claves hasta crearlas en Ajustes. Solo se
guarda el SHA-256 de cada clave y su prefijo público. El downgrade se
niega si ya hay claves creadas (revocarlas es decisión del dueño, no de
una reversión de esquema).
"""

import sqlalchemy as sa

from alembic import op

revision = "0188_api_keys"
down_revision = "0187_session_briefings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "api_keys" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("prefix", sa.String(32), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("prefix", name="uq_api_keys_prefix"),
    )
    op.create_index("ix_api_keys_tenant_id", "api_keys", ["tenant_id"])
    op.create_index("ix_api_keys_user_id", "api_keys", ["user_id"])
    op.create_index("ix_api_keys_prefix", "api_keys", ["prefix"])


def downgrade() -> None:
    bind = op.get_bind()
    if "api_keys" not in sa.inspect(bind).get_table_names():
        return
    if bind.scalar(sa.text("SELECT 1 FROM api_keys LIMIT 1")):
        raise RuntimeError(
            "Hay claves de API creadas. Conserva la tabla al revertir."
        )
    op.drop_index("ix_api_keys_prefix", table_name="api_keys")
    op.drop_index("ix_api_keys_user_id", table_name="api_keys")
    op.drop_index("ix_api_keys_tenant_id", table_name="api_keys")
    op.drop_table("api_keys")
