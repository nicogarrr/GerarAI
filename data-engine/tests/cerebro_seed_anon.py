"""Semilla del Cerebro SIN datos personales: mismos importes, tickers y nombres ficticios.

``seeded_session()`` de ``cerebro_seed`` lleva la cartera y la watchlist reales de Nico
(tickers, nombres, un texto de tesis con un satélite concreto). Mandar esas preguntas con su
contexto a un proveedor externo envía datos personales fuera. Esta versión copia la semilla y
sustituye, en TODAS las columnas de texto y JSON, cada ticker real y cada nombre de empresa por
uno ficticio (``ZA01``, «Empresa Ficticia 01»). Los importes, fechas y relaciones no cambian.
``leaks()`` busca restos: el envío externo solo es admisible si devuelve una lista vacía.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal

from sqlalchemy import JSON, Float, Numeric, String, Text
from sqlalchemy.orm import Session

from tests import cerebro_seed
from tests.cerebro_seed import COMPANIES, DCA_LEVELS, FakeDcaReading, seeded_session

# Tickers que la semilla NO declara en COMPANIES pero aparecen en ella.
EXTRA_TICKERS = {"IBRX": "Immunity Bio", "SECRET": "Secret Co"}
# Palabras propias de las tesis reales que identifican a una empresa o a la persona.
EXTRA_TERMS = ["BlueBird", "Nico", "nico"]


def _real_entities() -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = [(t, v[0]) for t, v in COMPANIES.items()]
    out += [(t, n) for t, n in EXTRA_TICKERS.items()]
    return out


def mapping() -> dict[str, str]:
    """real -> ficticio, para tickers y nombres; las claves más largas primero al aplicarlo."""
    result: dict[str, str] = {}
    for i, (ticker, name) in enumerate(_real_entities(), start=1):
        result[ticker] = f"ZA{i:02d}"
        if name:
            result[name] = f"Empresa Ficticia {i:02d}"
    for j, term in enumerate(EXTRA_TERMS, start=1):
        result[term] = f"Termino{j}"
    return result


def _replace(value: str, table: dict[str, str]) -> str:
    for real in sorted(table, key=len, reverse=True):
        value = re.sub(rf"(?<![A-Za-z0-9]){re.escape(real)}(?![A-Za-z0-9])", table[real], value)
    return value


def _replace_json(value, table: dict[str, str]):
    if value is None:
        return None
    return json.loads(_replace(json.dumps(value, ensure_ascii=False), table))


# Columnas numéricas por tipo de escala. Cualquier columna numérica con datos que no esté aquí
# hace fallar el anonimizador (falla cerrado): un importe nuevo no puede colarse sin escalar.
PRICE_COLS = {"open", "high", "low", "close", "adj_close", "current_price", "bear_value", "base_value",
              "bull_value", "expected_value", "price", "average_cost", "market_price"}
QTY_COLS = {"quantity"}
VALUE_COLS = {"market_value", "market_value_native", "market_value_base", "unrealized_pnl",
              "unrealized_pnl_base", "realized_pnl", "realized_pnl_base", "cost_basis_native",
              "cost_basis_base"}
PLAN_COLS = {"monthly_contribution"}
KEEP_COLS = {"margin_of_safety", "data_confidence_score", "volume"}  # razones/puntuaciones, no importes
MONEY_COLS = PRICE_COLS | QTY_COLS | VALUE_COLS | PLAN_COLS


def _factor(company_id: int, salt: int) -> Decimal:
    """Factor determinista por empresa, siempre a más de un 10 % de 1 (nunca deja el importe igual)."""
    f = 0.6 + ((company_id * salt) % 17) / 20  # 0,60 .. 1,40
    if abs(f - 1) < 0.1:
        f += 0.25
    return Decimal(str(round(f, 2)))


def _scale_numbers(db: Session) -> None:
    for tbl in cerebro_seed.Base.metadata.sorted_tables:
        cols = [c for c in tbl.columns if isinstance(c.type, (Numeric, Float)) and not c.foreign_keys]
        rows = db.execute(tbl.select()).mappings().all()
        used = [c for c in cols if any(r[c.name] is not None for r in rows)]
        unknown = [c.name for c in used if c.name not in MONEY_COLS | KEEP_COLS]
        if unknown:
            raise RuntimeError(f"Columna numérica sin regla de anonimizado: {tbl.name}.{unknown}")
        for row in rows:
            cid = row.get("company_id", 0)
            fp, fq = _factor(cid or 1, 7), _factor(cid or 1, 11)
            changes = {}
            for c in used:
                v = row[c.name]
                if v is None or c.name in KEEP_COLS:
                    continue
                f = (fp if c.name in PRICE_COLS else fq if c.name in QTY_COLS
                     else fp * fq if c.name in VALUE_COLS else Decimal("0.83"))
                changes[c.name] = (Decimal(str(v)) * f).quantize(Decimal("0.01"))
            if changes:
                db.connection().execute(tbl.update().where(*[c == row[c.name] for c in tbl.primary_key.columns]).values(**changes))


def anonymized_session() -> Session:
    db = seeded_session()
    table = mapping()
    db.flush()
    _scale_numbers(db)
    meta = cerebro_seed.Base.metadata
    for tbl in meta.sorted_tables:
        cols = [c for c in tbl.columns if isinstance(c.type, (String, Text, JSON))]
        if not cols:
            continue
        pk = [c for c in tbl.primary_key.columns]
        if not pk:
            continue
        rows = db.execute(tbl.select()).mappings().all()
        for row in rows:
            changes = {}
            for c in cols:
                value = row[c.name]
                if value is None:
                    continue
                if isinstance(c.type, JSON):
                    new = _replace_json(value, table)
                elif isinstance(value, str):
                    new = _replace(value, table)
                else:
                    continue
                if new != value:
                    changes[c.name] = new
            if changes:
                cond = [c == row[c.name] for c in pk]
                db.connection().execute(tbl.update().where(*cond).values(**changes))
    db.commit()
    return db


def anon_dca_reader(db, tenant, symbols):  # noqa: ARG001 - firma de DcaReader
    table = mapping()
    out = {}
    for real, reading in DCA_LEVELS.items():
        fake = table.get(real)
        if fake in symbols:
            out[fake] = FakeDcaReading(fake, reading.level, reading.label, reading.status, reading.signal_date)
    return out


def leaks(db: Session) -> list[str]:
    """Restos de entidades reales en cualquier columna de texto/JSON: lista vacía = anonimizada."""
    found: list[str] = []
    needles = list(mapping())
    meta = cerebro_seed.Base.metadata
    for tbl in meta.sorted_tables:
        cols = [c for c in tbl.columns if isinstance(c.type, (String, Text, JSON))]
        if not cols:
            continue
        for row in db.execute(tbl.select()).mappings().all():
            for c in cols:
                value = row[c.name]
                if value is None:
                    continue
                blob = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
                for needle in needles:
                    if re.search(rf"(?<![A-Za-z0-9]){re.escape(needle)}(?![A-Za-z0-9])", blob):
                        found.append(f"{tbl.name}.{c.name}: {needle}")
    return found


def surviving_amounts(real: Session, anon: Session) -> list[str]:
    """Importes de cartera idénticos al original (misma fila y columna, distintos de 0)."""
    found: list[str] = []
    for tbl in cerebro_seed.Base.metadata.sorted_tables:
        cols = [c.name for c in tbl.columns if c.name in MONEY_COLS]
        if not cols:
            continue
        pk = [c.name for c in tbl.primary_key.columns]
        a_rows = {tuple(r[k] for k in pk): r for r in anon.execute(tbl.select()).mappings().all()}
        for r in real.execute(tbl.select()).mappings().all():
            other = a_rows.get(tuple(r[k] for k in pk))
            for name in cols:
                v = r[name]
                if v is not None and Decimal(str(v)) != 0 and other is not None and \
                        Decimal(str(other[name])) == Decimal(str(v)):
                    found.append(f"{tbl.name}.{name}#{tuple(r[k] for k in pk)}={v}")
    return found


__all__ = ["anon_dca_reader", "anonymized_session", "leaks", "mapping", "surviving_amounts"]
