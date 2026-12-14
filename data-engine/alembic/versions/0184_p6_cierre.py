"""P6 cierre: tesis/evidencia en el foro, listas compartibles y objetivos.

- ``company_posts.thesis_version_id`` + ``evidence_url`` (vínculo opcional a
  una tesis publicada y a una evidencia https; el servicio valida).
- ``shared_lists``: listas compartibles y carteras modelo (solo símbolos y
  pesos, nunca importes), con token revocable guardado como SHA-256.
- ``financial_goals``: objetivos con progreso declarado.

Aditiva: el binario anterior convive (no lee las columnas ni las tablas).
Revertir código no borra listas ni objetivos: el downgrade se niega si hay
filas o vínculos.
"""
import sqlalchemy as sa

from alembic import op

revision = "0184_p6_cierre"
down_revision = "0183_comunidad_hub"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()
    columns = {c["name"] for c in inspector.get_columns("company_posts")}
    if "thesis_version_id" not in columns:
        # batch: SQLite (tests) no añade FK con ALTER TABLE simple.
        with op.batch_alter_table("company_posts") as batch:
            batch.add_column(sa.Column(
                "thesis_version_id", sa.Integer,
                sa.ForeignKey("thesis_versions.id", ondelete="SET NULL", name="fk_company_posts_thesis_version"), nullable=True))
            batch.add_column(sa.Column("evidence_url", sa.String(500), nullable=True))
        op.create_index("ix_company_posts_thesis_version_id", "company_posts",
                        ["thesis_version_id"])
    if "shared_lists" not in tables:
        op.create_table(
            "shared_lists",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("author_username", sa.String(20), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("description", sa.String(280), nullable=False, server_default=""),
            sa.Column("visibility", sa.String(20), nullable=False, server_default="link"),
            sa.Column("items", sa.JSON, nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_shared_lists_owner", "shared_lists",
                        ["tenant_id", "user_id", "created_at"])
        op.create_index("ix_shared_lists_community", "shared_lists",
                        ["visibility", "revoked_at", "created_at"])
    if "financial_goals" not in tables:
        op.create_table(
            "financial_goals",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
            sa.Column("user_id", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("target_amount", sa.Numeric(24, 2), nullable=False),
            sa.Column("current_amount", sa.Numeric(24, 2), nullable=False, server_default="0"),
            sa.Column("currency", sa.String(10), nullable=False, server_default="EUR"),
            sa.Column("target_date", sa.Date, nullable=True),
        )
        op.create_index("ix_financial_goals_owner", "financial_goals",
                        ["tenant_id", "user_id", "created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("shared_lists", "financial_goals"):
        if bind.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError(
                "Hay listas u objetivos P6. Conserva las tablas al revertir la aplicación.")
    if bind.scalar(sa.text(
            "SELECT 1 FROM company_posts WHERE thesis_version_id IS NOT NULL "
            "OR evidence_url IS NOT NULL LIMIT 1")):
        raise RuntimeError(
            "Hay publicaciones vinculadas a tesis/evidencia. Conserva las columnas.")
    op.drop_table("financial_goals")
    op.drop_table("shared_lists")
    op.drop_index("ix_company_posts_thesis_version_id", table_name="company_posts")
    with op.batch_alter_table("company_posts") as batch:
        batch.drop_column("evidence_url")
        batch.drop_column("thesis_version_id")
