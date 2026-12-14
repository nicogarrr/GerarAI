"""Hub de comunidad: votos «útil» (reputación derivada) y sanciones del foro.

Tablas nuevas ``company_post_votes`` y ``company_forum_sanctions``. El
binario anterior convive con ambas (no las lee). Revertir código no borra
votos ni sanciones: el downgrade se niega si hay filas.
"""
import sqlalchemy as sa

from alembic import op

revision = "0183_comunidad_hub"
down_revision = "0182_recommendation_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    # init_db también puede haberlas creado ya en una BD local.
    if "company_post_votes" not in tables:
        op.create_table(
            "company_post_votes",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("post_id", sa.Integer,
                      sa.ForeignKey("company_posts.id", ondelete="CASCADE"), nullable=False),
            sa.UniqueConstraint("post_id", "tenant_id", name="uq_company_vote_tenant"),
        )
        op.create_index("ix_company_votes_actor", "company_post_votes",
                        ["tenant_id", "user_id", "created_at"])
    if "company_forum_sanctions" not in tables:
        op.create_table(
            "company_forum_sanctions",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("post_id", sa.Integer,
                      sa.ForeignKey("company_posts.id", ondelete="SET NULL")),
            sa.Column("until", sa.DateTime(timezone=True), nullable=False),
            sa.Column("reason", sa.String(40), nullable=False),
        )
        op.create_index("ix_company_sanctions_subject", "company_forum_sanctions",
                        ["tenant_id", "user_id", "until"])


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("company_post_votes", "company_forum_sanctions"):
        if bind.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(
                "La comunidad contiene votos o sanciones. Conserva las tablas al revertir la aplicación.")
    op.drop_table("company_forum_sanctions")
    op.drop_table("company_post_votes")
