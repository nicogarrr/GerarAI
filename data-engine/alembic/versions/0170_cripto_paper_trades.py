"""Crea ``crypto_paper_trades`` (paper trading de senales cripto por tenant).

Patron de adopcion identico a 0169: si la tabla ya existe (dev) se valida el
esquema y se adopta sin tocar datos; downgrade borra solo lo creado por esta
migracion y conserva lo adoptado.

Revision ID: 0170_cripto_paper_trades
Revises: 0169_crypto_signals
Create Date: 2026-12-10
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0170_cripto_paper_trades"
down_revision: str | None = "0169_crypto_signals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crypto_paper_trades"
_UNIQUE = "uq_crypto_paper_signal"
_UNIQUE_COLS = ("tenant_id", "signal_id")
_ADOPTION_TABLE = "migration_adoption_log"

# nombre -> (tipo, nullable)
_COLUMNS: list[tuple[str, sa.types.TypeEngine, bool]] = [
    ("id", sa.Integer(), False),
    ("tenant_id", sa.Integer(), False),
    ("signal_id", sa.Integer(), False),
    ("simbolo", sa.String(10), False),
    ("direccion", sa.String(8), False),
    ("entrada_precio", sa.Numeric(28, 8), False),
    ("entrada_ts_utc", sa.DateTime(timezone=True), False),
    ("entrada_leido_utc", sa.DateTime(timezone=True), False),
    ("fee_entrada", sa.Numeric(28, 8), False),
    ("status", sa.String(8), False),
    ("salida_precio", sa.Numeric(28, 8), True),
    ("salida_ts_utc", sa.DateTime(timezone=True), True),
    ("salida_motivo", sa.String(24), True),
    ("fee_salida", sa.Numeric(28, 8), True),
    ("pnl_pct_neto", sa.Numeric(12, 6), True),
    ("cantidad", sa.Numeric(28, 8), False),
    ("version_coste", sa.String(80), False),
    ("created_at", sa.DateTime(timezone=True), False),
    ("updated_at", sa.DateTime(timezone=True), False),
]


def _index_name() -> str:
    return f"ix_{_TABLE}_tenant_id"


def _create_table() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("signal_id", sa.Integer(), sa.ForeignKey("crypto_signals.id", ondelete="CASCADE"), nullable=False),
        sa.Column("simbolo", sa.String(10), nullable=False),
        sa.Column("direccion", sa.String(8), nullable=False),
        sa.Column("entrada_precio", sa.Numeric(28, 8), nullable=False),
        sa.Column("entrada_ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entrada_leido_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fee_entrada", sa.Numeric(28, 8), nullable=False),
        sa.Column("status", sa.String(8), nullable=False, server_default="open"),
        sa.Column("salida_precio", sa.Numeric(28, 8), nullable=True),
        sa.Column("salida_ts_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("salida_motivo", sa.String(24), nullable=True),
        sa.Column("fee_salida", sa.Numeric(28, 8), nullable=True),
        sa.Column("pnl_pct_neto", sa.Numeric(12, 6), nullable=True),
        sa.Column("cantidad", sa.Numeric(28, 8), nullable=False),
        sa.Column("version_coste", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(*_UNIQUE_COLS, name=_UNIQUE),
    )
    op.create_index(_index_name(), _TABLE, ["tenant_id"])


def _validate_existing(inspector: sa.Inspector, dialect: sa.engine.Dialect) -> list[str]:
    divergences: list[str] = []
    reflected = {col["name"]: col for col in inspector.get_columns(_TABLE)}
    expected_names = {name for name, _, _ in _COLUMNS}
    if expected_names - set(reflected):
        divergences.append(f"columnas ausentes: {sorted(expected_names - set(reflected))}")
    if set(reflected) - expected_names:
        divergences.append(f"columnas de mas: {sorted(set(reflected) - expected_names)}")
    for name, expected_type, expected_nullable in _COLUMNS:
        if name not in reflected:
            continue
        column = reflected[name]
        got = column["type"].compile(dialect=dialect)
        want = expected_type.compile(dialect=dialect)
        if got != want:
            divergences.append(f"columna {name}: tipo {got} != {want}")
        if bool(column["nullable"]) != expected_nullable:
            divergences.append(f"columna {name}: nullable={column['nullable']} != {expected_nullable}")
    unique_ok = any(
        set(uc["column_names"]) == set(_UNIQUE_COLS) for uc in inspector.get_unique_constraints(_TABLE)
    ) or any(
        ix["unique"] and set(ix["column_names"]) == set(_UNIQUE_COLS) for ix in inspector.get_indexes(_TABLE)
    )
    if not unique_ok:
        divergences.append(f"falta restriccion UNIQUE sobre {sorted(_UNIQUE_COLS)}")
    return divergences


def _is_offline() -> bool:
    return isinstance(op.get_bind(), sa.engine.mock.MockConnection)


def upgrade() -> None:
    if _is_offline():
        _create_table()
        return
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(_TABLE):
        _create_table()
        return
    problems = _validate_existing(inspector, bind.dialect)
    if problems:
        raise RuntimeError(
            "0170_cripto_paper_trades: tabla preexistente NO coincide con el esquema esperado; no se adopta"
            " ni se modifica nada. Divergencias: " + " | ".join(problems)
        )
    created: list[str] = []
    name = _index_name()
    existing = inspector.get_indexes(_TABLE)
    if not any(not ix["unique"] and tuple(ix["column_names"]) == ("tenant_id",) for ix in existing):
        op.create_index(name, _TABLE, ["tenant_id"])
        created.append(name)
    if not inspector.has_table(_ADOPTION_TABLE):
        op.create_table(
            _ADOPTION_TABLE,
            sa.Column("revision", sa.String(64), primary_key=True),
            sa.Column("table_name", sa.String(128), primary_key=True),
            sa.Column("created_indexes", sa.Text(), nullable=False),
            sa.Column("adopted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    bind.execute(
        sa.text(
            f"INSERT INTO {_ADOPTION_TABLE} (revision, table_name, created_indexes)"
            " VALUES (:revision, :table_name, :created_indexes)"
        ),
        {"revision": revision, "table_name": _TABLE, "created_indexes": ",".join(created)},
    )


def downgrade() -> None:
    if _is_offline():
        op.drop_index(_index_name(), table_name=_TABLE)
        op.drop_table(_TABLE)
        return
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(_TABLE):
        return
    adopted: str | None = None
    if sa.inspect(bind).has_table(_ADOPTION_TABLE):
        row = bind.execute(
            sa.text(f"SELECT created_indexes FROM {_ADOPTION_TABLE} WHERE revision = :r AND table_name = :t"),
            {"r": revision, "t": _TABLE},
        ).fetchone()
        adopted = None if row is None else str(row[0])
    if adopted is None:
        op.drop_index(_index_name(), table_name=_TABLE)
        op.drop_table(_TABLE)
        return
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(_TABLE)}
    for name in filter(None, adopted.split(",")):
        if name in existing:
            op.drop_index(name, table_name=_TABLE)
    bind.execute(
        sa.text(f"DELETE FROM {_ADOPTION_TABLE} WHERE revision = :r AND table_name = :t"),
        {"r": revision, "t": _TABLE},
    )
    if bind.execute(sa.text(f"SELECT COUNT(*) FROM {_ADOPTION_TABLE}")).scalar_one() == 0:
        op.drop_table(_ADOPTION_TABLE)
