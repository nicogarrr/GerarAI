"""Social de tesis: colecciones, suscripciones, notificaciones, fork,
propuestas de mejora y likes de comentarios.

Revision ID: 0190_thesis_social
Revises: 0189_comunidad_tesis

Solo DDL aditivo (tablas nuevas y vacias): comentarios, votos «me sirve»,
seguir autores e historial de versiones ya existian; esto anade lo que
faltaba sin tocar esas tablas. El downgrade se niega si ya hay datos
sociales creados por usuarios.
"""

import sqlalchemy as sa

from alembic import op

revision = "0190_thesis_social"
down_revision = "0189_comunidad_tesis"
branch_labels = None
depends_on = None

_TABLES = (
    "thesis_comment_likes",
    "thesis_improvement_proposals",
    "thesis_forks",
    "thesis_social_notifications",
    "thesis_subscriptions",
    "thesis_collection_items",
    "thesis_collections",
)


def _ts():
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def _tenant():
    return sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=True, index=True)


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    if "thesis_collections" not in existing:
        op.create_table(
            "thesis_collections",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("name", sa.String(80), nullable=False),
            sa.Column("description", sa.String(280), nullable=False, server_default=""),
            sa.Column("visibility", sa.String(20), nullable=False, server_default="private"),
            sa.Column("author_username", sa.String(20), nullable=True),
            *_ts(),
            sa.UniqueConstraint("tenant_id", "user_id", "name", name="uq_thesis_collection_name"),
        )
        op.create_index("ix_thesis_collections_public", "thesis_collections", ["visibility", "created_at"])
    if "thesis_collection_items" not in existing:
        op.create_table(
            "thesis_collection_items",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("collection_id", sa.Integer(),
                      sa.ForeignKey("thesis_collections.id", ondelete="CASCADE"), nullable=False, index=True),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False, index=True),
            sa.Column("thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True),
            sa.Column("saved_version", sa.Integer(), nullable=False, server_default="1"),
            *_ts(),
            sa.UniqueConstraint("collection_id", "company_id", name="uq_thesis_collection_item_company"),
        )
        op.create_index("ix_thesis_collection_items_company", "thesis_collection_items", ["company_id"])
    if "thesis_subscriptions" not in existing:
        op.create_table(
            "thesis_subscriptions",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False, index=True),
            sa.Column("baseline_thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("baseline_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_notified_thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True),
            *_ts(),
            sa.UniqueConstraint("tenant_id", "user_id", "company_id", name="uq_thesis_subscription_company"),
        )
    if "thesis_social_notifications" not in existing:
        op.create_table(
            "thesis_social_notifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("kind", sa.String(40), nullable=False),
            sa.Column("company_id", sa.Integer(),
                      sa.ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True),
            sa.Column("thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True),
            sa.Column("dedup_key", sa.String(160), nullable=False),
            sa.Column("title", sa.String(200), nullable=False),
            sa.Column("body", sa.String(500), nullable=False, server_default=""),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
            *_ts(),
            sa.UniqueConstraint("tenant_id", "user_id", "dedup_key",
                                name="uq_thesis_social_notification_dedup"),
        )
        op.create_index("ix_thesis_social_notifications_inbox", "thesis_social_notifications",
                        ["tenant_id", "user_id", "read_at", "created_at"])
    if "thesis_forks" not in existing:
        op.create_table(
            "thesis_forks",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False, index=True),
            sa.Column("source_thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_version", sa.Integer(), nullable=False),
            sa.Column("fork_thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False, unique=True),
            *_ts(),
            sa.UniqueConstraint("tenant_id", "user_id", "source_thesis_version_id",
                                name="uq_thesis_fork_source"),
        )
        op.create_index("ix_thesis_forks_source", "thesis_forks", ["source_thesis_version_id"])
    if "thesis_improvement_proposals" not in existing:
        op.create_table(
            "thesis_improvement_proposals",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("author_username", sa.String(20), nullable=False),
            sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=False, index=True),
            sa.Column("thesis_version_id", sa.Integer(),
                      sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("target_tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"),
                      nullable=False, index=True),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("body", sa.String(2000), nullable=False),
            sa.Column("section_key", sa.String(80), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending", index=True),
            sa.Column("decision_note", sa.String(500), nullable=False, server_default=""),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            *_ts(),
        )
        op.create_index("ix_thesis_proposals_target", "thesis_improvement_proposals",
                        ["target_tenant_id", "status", "created_at"])
        op.create_index("ix_thesis_proposals_thesis", "thesis_improvement_proposals",
                        ["thesis_version_id", "status"])
        op.create_index("ix_thesis_proposals_author", "thesis_improvement_proposals",
                        ["tenant_id", "user_id", "created_at"])
    if "thesis_comment_likes" not in existing:
        op.create_table(
            "thesis_comment_likes",
            sa.Column("id", sa.Integer(), primary_key=True),
            _tenant(),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("comment_id", sa.Integer(),
                      sa.ForeignKey("thesis_comments.id", ondelete="CASCADE"), nullable=False, index=True),
            *_ts(),
            sa.UniqueConstraint("comment_id", "tenant_id", "user_id",
                                name="uq_thesis_comment_like_user"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table in _TABLES:
        if table in existing and bind.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(
                f"Hay datos sociales en {table}. Conserva las tablas al revertir."
            )
    for table in _TABLES:
        if table in existing:
            op.drop_table(table)
