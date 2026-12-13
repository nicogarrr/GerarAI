"""Foro por empresa, sin alterar comentarios ni versiones de tesis.

El binario anterior puede convivir con ambas tablas. Para volver a la
aplicación anterior no se debe eliminar contenido ya publicado.
"""
import sqlalchemy as sa

from alembic import op

revision = "0180_company_forum"
down_revision = "0179_autovacuum_big_tables"
branch_labels = None
depends_on = None


def _actor():
    return [
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    # init_db también puede haber creado ya ambas tablas en una BD local.
    if "company_posts" not in tables:
        op.create_table(
            "company_posts",
            *_actor(),
            sa.Column("company_id", sa.Integer, sa.ForeignKey("companies.id"), nullable=False),
            sa.Column("reply_to_id", sa.Integer, sa.ForeignKey("company_posts.id", ondelete="SET NULL")),
            sa.Column("is_reply", sa.Boolean, nullable=False),
            sa.Column("author_username", sa.String(20), nullable=False),
            sa.Column("body", sa.String(280), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
        )
        op.create_index("ix_company_posts_feed", "company_posts", ["company_id", "id"])
        op.create_index("ix_company_posts_reply_to_id", "company_posts", ["reply_to_id"])
        op.create_index("ix_company_posts_actor", "company_posts", ["tenant_id", "user_id", "created_at"])
    if "company_post_reports" not in tables:
        op.create_table(
            "company_post_reports",
            *_actor(),
            sa.Column("post_id", sa.Integer, sa.ForeignKey("company_posts.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reason", sa.String(20), nullable=False),
            sa.Column("resolved", sa.Boolean, nullable=False),
            sa.UniqueConstraint("post_id", "tenant_id", name="uq_company_report_tenant"),
        )
        op.create_index("ix_company_reports_actor", "company_post_reports", ["tenant_id", "user_id", "created_at"])


def downgrade() -> None:
    # Retroceder el código no requiere retroceder la BD. Nunca descartar un
    # foro con contenido al ejecutar un downgrade de mantenimiento.
    if op.get_bind().scalar(sa.text("SELECT 1 FROM company_posts LIMIT 1")):
        raise RuntimeError("El foro contiene publicaciones. Conserva las tablas al revertir la aplicación.")
    op.drop_table("company_post_reports")
    op.drop_table("company_posts")
