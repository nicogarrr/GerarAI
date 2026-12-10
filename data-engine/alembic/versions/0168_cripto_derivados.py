"""cripto_velas, cripto_funding y cripto_oi_snapshots: derivados cripto por tenant.

Aditiva y reversible. Las tablas pueden existir ya en produccion porque
``init_db`` ejecuta ``create_all``: si el esquema reflejado coincide se adopta
(solo creando el indice que falte y anotandolo en ``migration_adoption_log``);
si diverge, la migracion falla sin tocar nada. Downgrade nunca destruye una
tabla adoptada.
"""

import sqlalchemy as sa
import sqlalchemy.engine.mock

from alembic import op

revision = "0168_cripto_derivados"
down_revision = "0167_strategy_lab_prereg"
branch_labels = None
depends_on = None

_ADOPTION_TABLE = "migration_adoption_log"


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False)


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("simbolo", sa.String(10), nullable=False),
    ]


# nombre de tabla -> (columnas especificas, nombre del unico, columnas del unico)
_SPECS: dict[str, tuple[list[tuple[str, sa.types.TypeEngine]], str, tuple[str, ...]]] = {
    "cripto_velas": (
        [
            ("fuente", sa.String(40)),
            ("intervalo_min", sa.Integer()),
            ("ts_utc", sa.DateTime(timezone=True)),
            ("apertura", sa.Numeric(20, 6)),
            ("maximo", sa.Numeric(20, 6)),
            ("minimo", sa.Numeric(20, 6)),
            ("cierre", sa.Numeric(20, 6)),
            ("volumen", sa.Numeric(28, 8)),
        ],
        "uq_cripto_vela_serie_ts",
        ("tenant_id", "simbolo", "fuente", "intervalo_min", "ts_utc"),
    ),
    "cripto_funding": (
        [
            ("tasa", sa.Numeric(28, 16)),
            ("ts_funding_utc", sa.DateTime(timezone=True)),
            ("ts_dato_utc", sa.DateTime(timezone=True)),
            ("leido_utc", sa.DateTime(timezone=True)),
        ],
        "uq_cripto_funding_ts",
        ("tenant_id", "simbolo", "ts_funding_utc"),
    ),
    "cripto_oi_snapshots": (
        [
            ("contratos", sa.Numeric(28, 8)),
            ("usd", sa.Numeric(28, 8)),
            ("ts_dato_utc", sa.DateTime(timezone=True)),
            ("leido_utc", sa.DateTime(timezone=True)),
        ],
        "uq_cripto_oi_ts",
        ("tenant_id", "simbolo", "ts_dato_utc"),
    ),
}

_NULLABLE = {("cripto_funding", "proxima_tasa"): sa.Numeric(28, 16)}


def _index_name(table: str) -> str:
    return f"ix_{table}_tenant_id"


def _expected_columns(table: str) -> list[tuple[str, sa.types.TypeEngine, bool]]:
    cols: list[tuple[str, sa.types.TypeEngine, bool]] = [
        ("id", sa.Integer(), False),
        ("tenant_id", sa.Integer(), False),
        ("simbolo", sa.String(10), False),
    ]
    cols += [(name, type_, False) for name, type_ in _SPECS[table][0]]
    for (t, name), type_ in _NULLABLE.items():
        if t == table:
            cols.append((name, type_, True))
    cols += [
        ("created_at", sa.DateTime(timezone=True), False),
        ("updated_at", sa.DateTime(timezone=True), False),
    ]
    return cols


def _create_table(table: str) -> None:
    specific, unique_name, unique_cols = _SPECS[table]
    nullable = [sa.Column(name, type_, nullable=True) for (t, name), type_ in _NULLABLE.items() if t == table]
    op.create_table(
        table,
        *_base_columns(),
        *[sa.Column(name, type_, nullable=False) for name, type_ in specific],
        *nullable,
        _ts("created_at"),
        _ts("updated_at"),
        sa.UniqueConstraint(*unique_cols, name=unique_name),
    )
    op.create_index(_index_name(table), table, ["tenant_id"])


def _validate_existing(table: str, inspector: sa.Inspector, dialect: sa.engine.Dialect) -> list[str]:
    divergences: list[str] = []
    reflected = {col["name"]: col for col in inspector.get_columns(table)}
    expected = _expected_columns(table)
    expected_names = {name for name, _, _ in expected}
    if expected_names - set(reflected):
        divergences.append(f"columnas ausentes: {sorted(expected_names - set(reflected))}")
    if set(reflected) - expected_names:
        divergences.append(f"columnas de mas: {sorted(set(reflected) - expected_names)}")
    for name, expected_type, expected_nullable in expected:
        if name not in reflected:
            continue
        column = reflected[name]
        got = column["type"].compile(dialect=dialect)
        want = expected_type.compile(dialect=dialect)
        if got != want:
            divergences.append(f"columna {name}: tipo {got} != {want}")
        if bool(column["nullable"]) != expected_nullable:
            divergences.append(f"columna {name}: nullable={column['nullable']} != {expected_nullable}")
    unique_cols = set(_SPECS[table][2])
    unique_ok = any(set(uc["column_names"]) == unique_cols for uc in inspector.get_unique_constraints(table)) or any(
        ix["unique"] and set(ix["column_names"]) == unique_cols for ix in inspector.get_indexes(table)
    )
    if not unique_ok:
        divergences.append(f"falta restriccion UNIQUE sobre {sorted(unique_cols)}")
    return divergences


def _ensure_index(table: str) -> list[str]:
    inspector = sa.inspect(op.get_bind())
    existing = inspector.get_indexes(table)
    name = _index_name(table)
    covered = any(not ix["unique"] and tuple(ix["column_names"]) == ("tenant_id",) for ix in existing)
    if covered or name in {ix["name"] for ix in existing}:
        return []
    op.create_index(name, table, ["tenant_id"])
    return [name]


def _record_adoption(table: str, created_indexes: list[str]) -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(_ADOPTION_TABLE):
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
        {"revision": revision, "table_name": table, "created_indexes": ",".join(created_indexes)},
    )


def _adopted_indexes(table: str) -> str | None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(_ADOPTION_TABLE):
        return None
    row = bind.execute(
        sa.text(f"SELECT created_indexes FROM {_ADOPTION_TABLE} WHERE revision = :r AND table_name = :t"),
        {"r": revision, "t": table},
    ).fetchone()
    return None if row is None else str(row[0])


def _drop_adoption_marker(table: str) -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(f"DELETE FROM {_ADOPTION_TABLE} WHERE revision = :r AND table_name = :t"),
        {"r": revision, "t": table},
    )
    if bind.execute(sa.text(f"SELECT COUNT(*) FROM {_ADOPTION_TABLE}")).scalar_one() == 0:
        op.drop_table(_ADOPTION_TABLE)


def _is_offline() -> bool:
    return isinstance(op.get_bind(), sa.engine.mock.MockConnection)


def _drop_table(table: str) -> None:
    if not _is_offline():
        inspector = sa.inspect(op.get_bind())
        if not inspector.has_table(table):
            return
        if _index_name(table) in {ix["name"] for ix in inspector.get_indexes(table)}:
            op.drop_index(_index_name(table), table_name=table)
    else:
        op.drop_index(_index_name(table), table_name=table)
    op.drop_table(table)


def upgrade() -> None:
    if _is_offline():
        for table in _SPECS:
            _create_table(table)
        return
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = [t for t in _SPECS if inspector.has_table(t)]
    # Validar todo antes de tocar nada: o se adopta/crea el conjunto, o falla limpio.
    problems = [
        f"{t}: " + "; ".join(d)
        for t in existing
        if (d := _validate_existing(t, inspector, bind.dialect))
    ]
    if problems:
        raise RuntimeError(
            "0168_cripto_derivados: tabla preexistente NO coincide con el esquema esperado; no se adopta ni"
            " se modifica nada. Divergencias: " + " | ".join(problems)
        )
    for table in _SPECS:
        if table in existing:
            _record_adoption(table, _ensure_index(table))
        else:
            _create_table(table)


def downgrade() -> None:
    if _is_offline():
        for table in reversed(list(_SPECS)):
            _drop_table(table)
        return
    for table in reversed(list(_SPECS)):
        if not sa.inspect(op.get_bind()).has_table(table):
            continue
        adopted = _adopted_indexes(table)
        if adopted is None:
            _drop_table(table)
            continue
        existing = {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes(table)}
        for name in filter(None, adopted.split(",")):
            if name in existing:
                op.drop_index(name, table_name=table)
        _drop_adoption_marker(table)
