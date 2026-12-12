"""Tesis viva al dia: hitos operativos por tesis y eventos con evidencia.

Revision ID: 0178_thesis_watch
Revises: 0177_public_deals

Aditiva: dos tablas nuevas y vacias. Con thesis_watch_enabled apagado (por
defecto) nadie escribe en ellas; el deploy no cambia el comportamiento.
"""

import sqlalchemy as sa

from alembic import op

revision = "0178_thesis_watch"
down_revision = "0177_public_deals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    if "thesis_watch_items" not in tables:
        op.create_table(
            "thesis_watch_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("watch_key", sa.String(160), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False, server_default="otro"),
            sa.Column("label", sa.String(300), nullable=False),
            sa.Column("expected_window", sa.String(300), nullable=True),
            sa.Column("state", sa.String(40), nullable=False, server_default="sin_datos"),
            sa.Column("claim_id", sa.Integer(),
                      sa.ForeignKey("claims.id", ondelete="SET NULL"), nullable=True),
            sa.Column("driver_key", sa.String(160), nullable=True),
            sa.Column("depends_on_watch_key", sa.String(160), nullable=True),
            sa.Column("source_quote", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_url", sa.String(1000), nullable=True),
            sa.Column("materiality_score", sa.Integer(), nullable=False, server_default="5"),
            sa.Column("metadata", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("tenant_id", "thesis_version_id", "watch_key",
                                name="uq_thesis_watch_item_version_key"),
        )
        op.create_index("ix_thesis_watch_items_tenant_id", "thesis_watch_items", ["tenant_id"])
        op.create_index("ix_thesis_watch_items_company_id", "thesis_watch_items", ["company_id"])
        op.create_index("ix_thesis_watch_items_thesis_version_id",
                        "thesis_watch_items", ["thesis_version_id"])
        op.create_index("ix_thesis_watch_items_kind", "thesis_watch_items", ["kind"])
        op.create_index("ix_thesis_watch_items_state", "thesis_watch_items", ["state"])
        op.create_index("ix_thesis_watch_items_claim_id", "thesis_watch_items", ["claim_id"])
        op.create_index("ix_thesis_watch_items_company_state",
                        "thesis_watch_items", ["company_id", "state"])
    if "thesis_watch_events" not in tables:
        op.create_table(
            "thesis_watch_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("watch_item_id", sa.Integer(),
                      sa.ForeignKey("thesis_watch_items.id", ondelete="CASCADE"), nullable=False),
            sa.Column("evidence_identity", sa.String(200), nullable=False),
            sa.Column("relation", sa.String(40), nullable=False, server_default="actualiza"),
            sa.Column("quote", sa.Text(), nullable=False),
            sa.Column("source_url", sa.String(1000), nullable=True),
            sa.Column("news_event_id", sa.Integer(),
                      sa.ForeignKey("news_events.id", ondelete="SET NULL"), nullable=True),
            sa.Column("document_id", sa.Integer(),
                      sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True),
            sa.Column("financial_fact_id", sa.Integer(),
                      sa.ForeignKey("financial_facts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("thesis_change_id", sa.Integer(),
                      sa.ForeignKey("thesis_changes.id", ondelete="SET NULL"), nullable=True),
            sa.Column("review_id", sa.Integer(),
                      sa.ForeignKey("research_reviews.id", ondelete="SET NULL"), nullable=True),
            sa.Column("alert_id", sa.Integer(),
                      sa.ForeignKey("research_alerts.id", ondelete="SET NULL"), nullable=True),
            sa.Column("observed_date", sa.Date(), nullable=True),
            sa.Column("observed_value", sa.String(300), nullable=True),
            sa.Column("state_before", sa.String(40), nullable=False, server_default="sin_datos"),
            sa.Column("state_after", sa.String(40), nullable=False, server_default="sin_datos"),
            sa.Column("decision", sa.String(40), nullable=True),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decided_by", sa.String(160), nullable=True),
            sa.Column("metadata", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("tenant_id", "watch_item_id", "evidence_identity",
                                name="uq_thesis_watch_event_identity"),
        )
        for column in ("tenant_id", "company_id", "watch_item_id", "evidence_identity",
                       "news_event_id", "document_id", "financial_fact_id",
                       "thesis_change_id", "review_id", "alert_id"):
            op.create_index(f"ix_thesis_watch_events_{column}",
                            "thesis_watch_events", [column])
        op.create_index("ix_thesis_watch_events_company_created",
                        "thesis_watch_events", ["company_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    if "thesis_watch_events" in tables:
        op.drop_table("thesis_watch_events")
    if "thesis_watch_items" in tables:
        op.drop_table("thesis_watch_items")
