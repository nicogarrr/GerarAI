"""Tabla public_deals: deals de fusion en efectivo (US) desde EDGAR.

Revision ID: 0177_public_deals
Revises: 0176_telegram_preferences

Public Deals (idea de Nicolas, 2026-12-12) tras flag PUBLIC_DEALS_ENABLED
apagado por defecto: la tabla nace vacia y nada la rellena hasta encender el
flag. Dato publico oficial (SEC), sin tenant, como market_prices.

Deploy: el carril de ensayo Alembic (reh-rapido.sh) es fail-closed ante
migraciones nuevas; necesita ensayo manual/marcador reh-approved como el de
0171/0172/0173/0174. Renumerada 0174->0175->0176 al ocupar product_events y news_url_trgm los
anteriores en main; si otra PR ocupa 0176, renumerar antes de fusionar.
"""

import sqlalchemy as sa

from alembic import op

revision = "0177_public_deals"
down_revision = "0176_telegram_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "public_deals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dedupe_key", sa.String(64), nullable=False),
        sa.Column("target_name", sa.String(300), nullable=True),
        sa.Column("target_ticker", sa.String(20), nullable=True),
        sa.Column("target_cik", sa.String(20), nullable=True),
        sa.Column("buyer_name", sa.String(300), nullable=True),
        sa.Column("buyer_ticker", sa.String(20), nullable=True),
        sa.Column("cash_price", sa.Numeric(20, 6), nullable=True),
        sa.Column("currency", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("announced_on", sa.Date(), nullable=True),
        sa.Column("outside_date", sa.Date(), nullable=True),
        sa.Column("expected_close_text", sa.String(300), nullable=True),
        sa.Column("estimated_close_on", sa.Date(), nullable=True),
        sa.Column("pre_announcement_price", sa.Numeric(20, 6), nullable=True),
        sa.Column("pre_announcement_source", sa.String(200), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="anunciado"),
        sa.Column("completeness", sa.String(20), nullable=False, server_default="incompleto"),
        sa.Column("missing", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("conditions", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("sources", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("dedupe_key", name="uq_public_deals_dedupe_key"),
    )
    op.create_index("ix_public_deals_target_ticker", "public_deals", ["target_ticker"])
    op.create_index("ix_public_deals_status", "public_deals", ["status"])
    op.create_index("ix_public_deals_completeness", "public_deals", ["completeness"])


def downgrade() -> None:
    op.drop_index("ix_public_deals_completeness", table_name="public_deals")
    op.drop_index("ix_public_deals_status", table_name="public_deals")
    op.drop_index("ix_public_deals_target_ticker", table_name="public_deals")
    op.drop_table("public_deals")
