"""Foto diaria permanente de recomendaciones (validación histórica P0).

Tabla nueva ``recommendation_snapshots``: una fila por tenant+empresa+día
con la señal compuesta congelada y su resultado a 3M/6M/12M. El binario
anterior convive con la tabla (no la lee). Revertir código no borra la
evidencia: el downgrade se niega si hay filas.
"""
import sqlalchemy as sa

from alembic import op

revision = "0182_recommendation_snapshots"
down_revision = "0181_manual_net_worth_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tables = sa.inspect(op.get_bind()).get_table_names()
    # init_db también puede haberla creado ya en una BD local.
    if "recommendation_snapshots" in tables:
        return
    op.create_table(
        "recommendation_snapshots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("company_id", sa.Integer, sa.ForeignKey("companies.id"), nullable=False),
        sa.Column("ticker", sa.String(20), nullable=False),
        sa.Column("snapshot_date", sa.Date, nullable=False),
        sa.Column("origin", sa.String(20), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("score", sa.Integer),
        sa.Column("confidence", sa.Float, nullable=False),
        sa.Column("score_components", sa.JSON, nullable=False),
        sa.Column("confidence_blocks_present", sa.JSON, nullable=False),
        sa.Column("confidence_cap", sa.Float),
        sa.Column("confidence_cap_reason", sa.Text),
        sa.Column("engine_version", sa.String(40), nullable=False),
        sa.Column("thesis_version", sa.Integer),
        sa.Column("thesis_status", sa.String(40)),
        sa.Column("thesis_as_of", sa.String(40)),
        sa.Column("fair_value", sa.Numeric(20, 6)),
        sa.Column("fair_value_currency", sa.String(10)),
        sa.Column("fair_value_source", sa.String(80)),
        sa.Column("fair_value_as_of", sa.String(40)),
        sa.Column("fair_value_stale", sa.Boolean),
        sa.Column("fair_value_publishable", sa.Boolean),
        sa.Column("price_at_snapshot", sa.Numeric(20, 6)),
        sa.Column("price_as_of", sa.String(40)),
        sa.Column("upside_pct", sa.Numeric(12, 6)),
        sa.Column("horizons", sa.JSON, nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("counts_toward_hit_rate", sa.Boolean, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("revisions", sa.JSON, nullable=False),
        sa.Column("price_fingerprint", sa.String(64), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "tenant_id", "company_id", "snapshot_date",
            name="uq_recommendation_snapshot_tenant_company_day",
        ),
    )
    op.create_index("ix_recommendation_snapshots_tenant_id", "recommendation_snapshots", ["tenant_id"])
    op.create_index("ix_recommendation_snapshots_company_id", "recommendation_snapshots", ["company_id"])
    op.create_index("ix_recommendation_snapshots_ticker", "recommendation_snapshots", ["ticker"])
    op.create_index("ix_recommendation_snapshots_snapshot_date", "recommendation_snapshots", ["snapshot_date"])
    op.create_index("ix_recommendation_snapshots_verdict", "recommendation_snapshots", ["verdict"])
    op.create_index(
        "ix_recommendation_snapshots_verdict_day",
        "recommendation_snapshots",
        ["tenant_id", "verdict", "snapshot_date"],
    )


def downgrade() -> None:
    # Histórico permanente: revertir la aplicación no debe borrar la
    # evidencia de qué se recomendó y qué pasó después.
    if op.get_bind().scalar(sa.text("SELECT 1 FROM recommendation_snapshots LIMIT 1")):
        raise RuntimeError(
            "recommendation_snapshots contiene histórico. Conserva la tabla al revertir la aplicación."
        )
    op.drop_table("recommendation_snapshots")
