"""Tabla product_events: medicion de producto propia (recurrencia).

Revision ID: 0174_product_events
Revises: 0173_calc_metrics_tenant_metric_idx

Tabla nueva y vacia: sin backfill, sin bloqueo de escrituras sobre tablas
existentes. El actor va seudonimizado (sha256 truncado); props solo
admite valores enumerados validados en app.services.product_metrics.
Deploy: el carril de ensayo Alembic (reh-rapido.sh) es fail-closed ante
migraciones nuevas; necesita ensayo/marcador reh-approved como 0171/0172.
"""

import sqlalchemy as sa

from alembic import op

revision = "0174_product_events"
down_revision = "0173_calc_metrics_tenant_metric_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "product_events" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "product_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column("actor_key", sa.String(32), nullable=False),
        sa.Column("event", sa.String(60), nullable=False),
        sa.Column("props", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_product_events_tenant_id", "product_events", ["tenant_id"])
    op.create_index("ix_product_events_actor_key", "product_events", ["actor_key"])
    op.create_index("ix_product_events_event", "product_events", ["event"])
    op.create_index("ix_product_events_occurred_at", "product_events", ["occurred_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if "product_events" in sa.inspect(bind).get_table_names():
        op.drop_table("product_events")
