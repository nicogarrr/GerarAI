"""Comunidad de tesis: publicaciones, adopciones, derechos y correcciones.

Revision ID: 0189_comunidad_tesis
Revises: 0188_api_keys

Tablas nuevas y vacías. El pago queda preparado (precio + estado
``prepared_no_charge`` + tabla de derechos): no se cobra nada hasta que
existan Stripe y revisión legal. El downgrade se niega si ya hay
publicaciones, para no borrar tesis de la comunidad al revertir esquema.
"""
import sqlalchemy as sa

from alembic import op

revision = "0189_comunidad_tesis"
down_revision = "0188_api_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    if "community_thesis_publications" not in tables:
        op.create_table(
            "community_thesis_publications",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), index=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("author_username", sa.String(80)),
            sa.Column("document_id", sa.Integer,
                      sa.ForeignKey("knowledge_documents.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("title", sa.String(400), nullable=False),
            sa.Column("ticker", sa.String(32), index=True),
            sa.Column("summary", sa.Text, nullable=False, server_default=""),
            sa.Column("visibility", sa.String(16), nullable=False,
                      server_default="private", index=True),
            sa.Column("price_cents", sa.Integer),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("paywall_status", sa.String(32), nullable=False,
                      server_default="prepared_no_charge"),
            sa.Column("version", sa.Integer, nullable=False, server_default="1"),
            sa.Column("published_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("document_id", name="uq_community_thesis_document"),
        )
        op.create_index("ix_community_thesis_feed",
                        "community_thesis_publications", ["visibility", "updated_at"])
        op.create_index("ix_community_thesis_author",
                        "community_thesis_publications", ["tenant_id", "user_id"])
    if "community_thesis_adoptions" not in tables:
        op.create_table(
            "community_thesis_adoptions",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), index=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("publication_id", sa.Integer,
                      sa.ForeignKey("community_thesis_publications.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("copied_document_id", sa.Integer,
                      sa.ForeignKey("knowledge_documents.id", ondelete="SET NULL")),
            sa.Column("adopted_version", sa.Integer, nullable=False, server_default="1"),
            sa.Column("updates_enabled", sa.Boolean, nullable=False, server_default=sa.true()),
            sa.Column("last_synced_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("tenant_id", "user_id", "publication_id",
                                name="uq_community_adoption"),
        )
    if "community_thesis_entitlements" not in tables:
        op.create_table(
            "community_thesis_entitlements",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), index=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("publication_id", sa.Integer,
                      sa.ForeignKey("community_thesis_publications.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("source", sa.String(32), nullable=False, server_default="manual"),
            sa.Column("granted_at", sa.DateTime(timezone=True)),
            sa.Column("revoked_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("tenant_id", "user_id", "publication_id",
                                name="uq_community_entitlement"),
        )
    if "community_thesis_corrections" not in tables:
        op.create_table(
            "community_thesis_corrections",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), index=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("publication_id", sa.Integer,
                      sa.ForeignKey("community_thesis_publications.id", ondelete="CASCADE"),
                      nullable=False, index=True),
            sa.Column("fingerprint", sa.String(64), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("claim_excerpt", sa.Text, nullable=False, server_default=""),
            sa.Column("correction", sa.Text, nullable=False, server_default=""),
            sa.Column("citation", sa.JSON, nullable=False, server_default="{}"),
            sa.Column("status", sa.String(16), nullable=False, server_default="open"),
            sa.UniqueConstraint("fingerprint", name="uq_community_correction_fingerprint"),
        )
        op.create_index("ix_community_corrections_pub",
                        "community_thesis_corrections", ["publication_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if "community_thesis_publications" in sa.inspect(bind).get_table_names():
        if bind.scalar(sa.text("SELECT 1 FROM community_thesis_publications LIMIT 1")):
            raise RuntimeError(
                "La comunidad ya tiene tesis publicadas. Conserva las tablas al revertir.")
    for table in ("community_thesis_corrections", "community_thesis_entitlements",
                  "community_thesis_adoptions", "community_thesis_publications"):
        if table in sa.inspect(bind).get_table_names():
            op.drop_table(table)
