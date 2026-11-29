"""0139 market_prices.volume pasa a BIGINT (volumenes > 2^31 reales)

El backfill de historia (barras diarias desde 2006 via yfinance) encontro
sesiones con volumen por encima de INTEGER (2_147_483_647): el INSERT
abortaba con NumericValueOutOfRange y la barra quedaba sin volumen. El
volumen diario de valores muy negociados supera int32 con datos REALES de
la fuente; BIGINT es el tipo honesto. NULL sigue significando "la fuente no
da el dato" (ver 0034).
"""

import sqlalchemy as sa

from alembic import op

revision = "0139_market_price_volume_bigint"
down_revision = "0138_facts_tenant_company_idx"
branch_labels = None
depends_on = None

_INT32_MAX = 2_147_483_647


def upgrade() -> None:
    # batch_alter_table: sqlite (tests de migracion) no soporta ALTER COLUMN
    # directo; en Postgres emite el mismo ALTER COLUMN de siempre.
    with op.batch_alter_table("market_prices") as batch_op:
        batch_op.alter_column("volume", existing_type=sa.Integer(), type_=sa.BigInteger(), nullable=True)


def downgrade() -> None:
    # Cerrado en fallo: volver a INTEGER con filas > int32 exigiria borrarlas
    # o truncar el dato. Decision humana previa, nunca silenciosa.
    bind = op.get_bind()
    big_rows = bind.execute(
        sa.text("SELECT count(*) FROM market_prices WHERE volume > :max_int"),
        {"max_int": _INT32_MAX},
    ).scalar()
    if big_rows:
        raise RuntimeError(
            f"Downgrade 0139 abortado: {big_rows} filas de market_prices tienen "
            "volume > int32. Restaurar INTEGER implicaria borrarlas o truncar "
            "el dato; corrige esas filas a mano antes de revertir."
        )
    with op.batch_alter_table("market_prices") as batch_op:
        batch_op.alter_column("volume", existing_type=sa.BigInteger(), type_=sa.Integer(), nullable=True)
