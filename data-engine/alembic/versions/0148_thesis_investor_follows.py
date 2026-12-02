"""Seguir inversores con nombre publico (fase 3 comunidad).

Revision ID: 0148_thesis_investor_follows
Revises: 0147_comment_author_username

Tabla de follows: un inversor sigue a otro identificado por el par
(tenant, usuario) resuelto desde su comentario. Unico por par seguidor/
seguido; sin notificaciones ni contadores (coste 0), como acordo el diseno.
Solo DDL aditivo; el despliegue sigue la regla de backup previo de AGENTS.md.
"""

import sqlalchemy as sa

from alembic import op

revision = "0148_thesis_investor_follows"
down_revision = "0147_comment_author_username"
branch_labels = None
depends_on = None


def _ts():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.create_table(
        "thesis_investor_follows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("followed_tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("followed_user_id", sa.String(160), nullable=False),
        *_ts(),
        sa.UniqueConstraint("tenant_id", "user_id", "followed_tenant_id", "followed_user_id",
                            name="uq_thesis_investor_follow_pair"),
    )
    op.create_index("ix_thesis_investor_follows_tenant_id", "thesis_investor_follows", ["tenant_id"])
    op.create_index("ix_thesis_investor_follows_followed_tenant_id", "thesis_investor_follows", ["followed_tenant_id"])
    # Altas de follow: el tope diario cuenta altas aunque luego se deshagan,
    # para que no se eluda con ciclos de follow/unfollow.
    op.create_table(
        "thesis_investor_follow_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("followed_tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("followed_user_id", sa.String(160), nullable=False),
        *_ts(),
    )
    op.create_index("ix_thesis_investor_follow_events_tenant_id", "thesis_investor_follow_events", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_thesis_investor_follow_events_tenant_id", table_name="thesis_investor_follow_events")
    op.drop_table("thesis_investor_follow_events")
    op.drop_index("ix_thesis_investor_follows_followed_tenant_id", table_name="thesis_investor_follows")
    op.drop_index("ix_thesis_investor_follows_tenant_id", table_name="thesis_investor_follows")
    op.drop_table("thesis_investor_follows")
