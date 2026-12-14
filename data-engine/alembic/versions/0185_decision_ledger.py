"""Libro de decisiones: tesis, recomendación y expertos a 30/90/365 días.

Tabla nueva ``decision_ledger_entries``: una fila por decisión ya persistida
en su fuente (versión de tesis publicada, cambio de veredicto de la
recomendación, veredicto de expertos) con lo que se dijo congelado y el
resultado determinista posterior. El binario anterior convive con la tabla
(no la lee). Revertir código no borra la evidencia: el downgrade se niega si
hay filas.
"""
import sqlalchemy as sa

from alembic import op

revision = "0185_decision_ledger"
down_revision = "0184_p6_cierre"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    # init_db también puede haberla creado ya en una BD local.
    if "decision_ledger_entries" in tables:
        return
    op.create_table(
        "decision_ledger_entries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("company_id", sa.Integer, sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("ticker", sa.String(20), nullable=False),
        sa.Column("source_ref", sa.String(80), nullable=False),
        sa.Column("decision_type", sa.String(20), nullable=False),
        sa.Column("source_status", sa.String(40), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decision_date", sa.Date, nullable=False),
        sa.Column("stance", sa.String(40), nullable=False),
        sa.Column("conviction", sa.Float),
        sa.Column("conviction_basis", sa.String(60), nullable=False),
        sa.Column("declared_horizon_days", sa.Integer),
        sa.Column("thesis_summary", sa.Text, nullable=False),
        sa.Column("dissent", sa.Text, nullable=False),
        sa.Column("invalidation", sa.JSON, nullable=False),
        sa.Column("citations", sa.JSON, nullable=False),
        sa.Column("price_at_decision", sa.Numeric(20, 6)),
        sa.Column("price_currency", sa.String(10)),
        sa.Column("price_as_of", sa.String(40)),
        sa.Column("benchmark_ticker", sa.String(20), nullable=False),
        sa.Column("benchmark_price_at_decision", sa.Numeric(20, 6)),
        sa.Column("evaluations", sa.JSON, nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("revisions", sa.JSON, nullable=False),
        sa.Column("price_fingerprint", sa.String(64), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "tenant_id", "source_ref", name="uq_decision_ledger_tenant_source"
        ),
    )
    op.create_index("ix_decision_ledger_entries_tenant_id", "decision_ledger_entries", ["tenant_id"])
    op.create_index("ix_decision_ledger_entries_company_id", "decision_ledger_entries", ["company_id"])
    op.create_index("ix_decision_ledger_entries_ticker", "decision_ledger_entries", ["ticker"])
    op.create_index("ix_decision_ledger_entries_decision_type", "decision_ledger_entries", ["decision_type"])
    op.create_index("ix_decision_ledger_entries_decision_date", "decision_ledger_entries", ["decision_date"])
    op.create_index(
        "ix_decision_ledger_tenant_type_date",
        "decision_ledger_entries",
        ["tenant_id", "decision_type", "decision_date"],
    )


def downgrade() -> None:
    # Histórico permanente: revertir la aplicación no debe borrar la
    # evidencia de qué se dijo y qué pasó después.
    if op.get_bind().scalar(sa.text("SELECT 1 FROM decision_ledger_entries LIMIT 1")):
        raise RuntimeError(
            "decision_ledger_entries contiene histórico. Conserva la tabla al revertir la aplicación."
        )
    op.drop_table("decision_ledger_entries")
