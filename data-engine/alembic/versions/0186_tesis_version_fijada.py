"""Tesis fijada a version: foto de hechos oficiales por version.

Tabla aditiva para «que cambio y por que» antes de regenerar: al generar
una version se fotografian los FinancialFact reportados de fuente oficial
(SEC/ESEF/CNMV). Las versiones anteriores no tienen foto y la vista previa
lo declara («no registrada»); no se reconstruye con datos actuales.
Revertir el codigo no borra las fotos: el downgrade se niega si hay filas.
"""
import sqlalchemy as sa

from alembic import op

revision = "0186_tesis_version_fijada"
down_revision = "0185_decision_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "thesis_official_fact_snapshots" in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        "thesis_official_fact_snapshots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=True),
        sa.Column(
            "thesis_version_id", sa.Integer,
            sa.ForeignKey("thesis_versions.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("company_id", sa.Integer, sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("metric", sa.String(120), nullable=False),
        sa.Column("period", sa.String(40), nullable=False),
        sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("value", sa.Numeric(24, 6), nullable=False),
        sa.Column("source_type", sa.String(80), nullable=False),
        sa.Column(
            "source_id", sa.Integer,
            sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("accession_number", sa.String(40), nullable=True),
        sa.Column("filed", sa.Date, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "thesis_version_id", "metric", "period", "unit", "source_type",
            name="uq_thesis_fact_snapshot_key",
        ),
    )
    op.create_index(
        "ix_thesis_fact_snapshot_version",
        "thesis_official_fact_snapshots", ["thesis_version_id"],
    )
    op.create_index(
        "ix_thesis_official_fact_snapshots_tenant_id",
        "thesis_official_fact_snapshots", ["tenant_id"],
    )
    op.create_index(
        "ix_thesis_official_fact_snapshots_company_id",
        "thesis_official_fact_snapshots", ["company_id"],
    )
    op.create_index(
        "ix_thesis_official_fact_snapshots_thesis_version_id",
        "thesis_official_fact_snapshots", ["thesis_version_id"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "thesis_official_fact_snapshots" not in sa.inspect(bind).get_table_names():
        return
    rows = bind.execute(
        sa.text("SELECT COUNT(*) FROM thesis_official_fact_snapshots")
    ).scalar()
    if rows:
        raise RuntimeError(
            "No se borra thesis_official_fact_snapshots con fotos registradas"
        )
    op.drop_table("thesis_official_fact_snapshots")
