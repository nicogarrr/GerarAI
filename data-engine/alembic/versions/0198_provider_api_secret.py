"""Secreto BYOK por fuente (par clave+secreto de Alpaca).

Columnas aditivas y anulables: las fuentes de clave unica las dejan a
null y las filas existentes no se tocan. El secreto solo viaja cifrado
(misma Fernet que la clave) mas su last4 para la vista de ajustes.
"""

import sqlalchemy as sa

from alembic import op

revision = "0198_provider_api_secret"
down_revision = "0197_finance_horizons"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Idempotente: un create_all fresco (init_db) ya trae las columnas
    # del modelo actual antes de que Alembic llegue aqui.
    inspector = sa.inspect(op.get_bind())
    existing = {col["name"] for col in inspector.get_columns("tenant_provider_settings")}
    if "api_secret_ciphertext" not in existing:
        op.add_column(
            "tenant_provider_settings",
            sa.Column("api_secret_ciphertext", sa.Text(), nullable=True),
        )
    if "api_secret_last4" not in existing:
        op.add_column(
            "tenant_provider_settings",
            sa.Column("api_secret_last4", sa.String(8), nullable=True),
        )


def downgrade() -> None:
    # Bajar borraria secretos guardados sin forma de recuperarlos: se
    # niega si alguna fila lo tiene (mismo criterio que 0197).
    inspector = sa.inspect(op.get_bind())
    existing = {col["name"] for col in inspector.get_columns("tenant_provider_settings")}
    if "api_secret_ciphertext" not in existing:
        return
    table = sa.table(
        "tenant_provider_settings", sa.column("api_secret_ciphertext", sa.Text())
    )
    if (
        op.get_bind()
        .execute(
            sa.select(sa.literal(1))
            .select_from(table)
            .where(table.c.api_secret_ciphertext.isnot(None))
            .limit(1)
        )
        .scalar()
    ):
        raise RuntimeError("Borra los secretos BYOK guardados antes de bajar 0198")
    inspector = sa.inspect(op.get_bind())
    existing = {col["name"] for col in inspector.get_columns("tenant_provider_settings")}
    if "api_secret_last4" in existing:
        op.drop_column("tenant_provider_settings", "api_secret_last4")
    if "api_secret_ciphertext" in existing:
        op.drop_column("tenant_provider_settings", "api_secret_ciphertext")
