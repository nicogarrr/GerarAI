"""Comunidad social sobre tesis subidas: comentarios, likes y fork.

Revision ID: 0192_comunidad_social
Revises: 0191_perfil_inversor

Tablas nuevas y vacías + dos columnas de procedencia de fork en la
publicación. El downgrade se niega si ya hay actividad social: borrar
comentarios/likes de miembros es decisión de producto, no de esquema.
"""

import sqlalchemy as sa

from alembic import op

revision = "0192_comunidad_social"
down_revision = "0191_perfil_inversor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    columns = {c["name"] for c in sa.inspect(bind).get_columns(
        "community_thesis_publications")}
    if "forked_from_publication_id" not in columns:
        op.add_column(
            "community_thesis_publications",
            sa.Column("forked_from_publication_id", sa.Integer(), nullable=True),
        )
        # SQLite no soporta ALTER de constraints (gate smoke): la FK
        # solo se crea en Postgres, que es el motor de produccion.
        if bind.dialect.name != "sqlite":
            op.create_foreign_key(
                "fk_community_thesis_forked_from",
                "community_thesis_publications",
                "community_thesis_publications",
                ["forked_from_publication_id"], ["id"], ondelete="SET NULL",
            )
        op.create_index(
            "ix_community_thesis_forked_from",
            "community_thesis_publications", ["forked_from_publication_id"],
        )
    if "forked_from_author" not in columns:
        op.add_column(
            "community_thesis_publications",
            sa.Column("forked_from_author", sa.String(80), nullable=True),
        )
    if "community_thesis_comments" not in tables:
        op.create_table(
            "community_thesis_comments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=True),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("author_username", sa.String(80), nullable=False),
            sa.Column("publication_id", sa.Integer(), sa.ForeignKey(
                "community_thesis_publications.id", ondelete="CASCADE"),
                nullable=False),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_community_comments_pub",
                        "community_thesis_comments",
                        ["publication_id", "created_at"])
        op.create_index("ix_community_thesis_comments_tenant_id",
                        "community_thesis_comments", ["tenant_id"])
        op.create_index("ix_community_thesis_comments_publication_id",
                        "community_thesis_comments", ["publication_id"])
    if "community_thesis_likes" not in tables:
        op.create_table(
            "community_thesis_likes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("tenant_id", sa.Integer(),
                      sa.ForeignKey("tenants.id"), nullable=True),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("author_username", sa.String(80), nullable=True),
            sa.Column("publication_id", sa.Integer(), sa.ForeignKey(
                "community_thesis_publications.id", ondelete="CASCADE"),
                nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("tenant_id", "user_id", "publication_id",
                                name="uq_community_thesis_like"),
        )
        op.create_index("ix_community_likes_pub", "community_thesis_likes",
                        ["publication_id", "created_at"])
        op.create_index("ix_community_thesis_likes_tenant_id",
                        "community_thesis_likes", ["tenant_id"])
        op.create_index("ix_community_thesis_likes_publication_id",
                        "community_thesis_likes", ["publication_id"])


def downgrade() -> None:
    bind = op.get_bind()
    tables = sa.inspect(bind).get_table_names()
    for table in ("community_thesis_comments", "community_thesis_likes"):
        if table in tables and bind.scalar(
                sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(
                "Hay actividad social en tesis de la comunidad. "
                "Conserva las tablas al revertir.")
    if "community_thesis_likes" in tables:
        op.drop_table("community_thesis_likes")
    if "community_thesis_comments" in tables:
        op.drop_table("community_thesis_comments")
    columns = {c["name"] for c in sa.inspect(bind).get_columns(
        "community_thesis_publications")}
    if "forked_from_author" in columns:
        op.drop_column("community_thesis_publications", "forked_from_author")
    if "forked_from_publication_id" in columns:
        op.drop_index("ix_community_thesis_forked_from",
                      table_name="community_thesis_publications")
        if bind.dialect.name != "sqlite":
            op.drop_constraint("fk_community_thesis_forked_from",
                               "community_thesis_publications",
                               type_="foreignkey")
        op.drop_column("community_thesis_publications",
                       "forked_from_publication_id")
