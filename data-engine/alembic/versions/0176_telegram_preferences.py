"""Preferencias del bot de Telegram: silencio nocturno + techo horario.

Revision ID: 0176_telegram_preferences
Revises: 0175_news_url_trgm_idx

Tabla nueva y vacia: sin fila, el servicio aplica sin silencio y el techo
por defecto. Ningun dato existente se toca; el canal sigue apagado hasta
configurar token (fail-closed), asi que el deploy no cambia el envio.
"""

import sqlalchemy as sa

from alembic import op

revision = "0176_telegram_preferences"
down_revision = "0175_news_url_trgm_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "telegram_preferences" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "telegram_preferences",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("quiet_start", sa.String(5), nullable=True),
        sa.Column("quiet_end", sa.String(5), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Europe/Madrid"),
        sa.Column("max_per_hour", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_telegram_preference_owner"),
    )
    op.create_index(
        "ix_telegram_preferences_tenant_id", "telegram_preferences", ["tenant_id"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "telegram_preferences" not in sa.inspect(bind).get_table_names():
        return
    op.drop_index("ix_telegram_preferences_tenant_id", table_name="telegram_preferences")
    op.drop_table("telegram_preferences")
