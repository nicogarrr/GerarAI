"""Semilla del Cerebro SIN datos personales: mismos importes, tickers y nombres ficticios.

``seeded_session()`` de ``cerebro_seed`` lleva la cartera y la watchlist reales de Nico
(tickers, nombres, un texto de tesis con un satélite concreto). Mandar esas preguntas con su
contexto a un proveedor externo envía datos personales fuera. Esta versión copia la semilla y
sustituye, en TODAS las columnas de texto y JSON, cada ticker real y cada nombre de empresa por
uno ficticio (``ZA01``, «Empresa Ficticia 01»). Los importes, fechas y relaciones no cambian.
Límite declarado: los porcentajes dentro del TEXTO de los criterios de invalidación de una tesis
son umbrales de la empresa, no importes ni pesos de la cartera, y no se transforman.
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


# Clasificación de TODA columna Numeric/Float del metadata (con o sin datos en la semilla).
# Un test exige que ninguna quede sin clasificar: una columna nueva obliga a decidir aquí.
PRICE_COLS = {"fair_value", "open", "high", "low", "close", "adj_close", "current_price", "bear_value", "base_value",
              "bull_value", "expected_value", "price", "average_cost", "market_price", "live_price",
              "price_usd", "price_at_note", "pt_old", "pt_new", "bull_target", "bear_target",
              "proposed_entry", "stop", "target", "entry_price", "mark_price", "exit_price",
              "market_price_native", "value_per_share", "value_per_share_marginal",
              "fair_value_at_entry", "eps", "apertura", "maximo", "minimo", "cierre",
              "entrada_precio", "salida_precio"}
QTY_COLS = {"quantity", "shares", "shares_to_sell", "shares_outstanding", "shares_after", "aggregate_shares",
            "sole_voting_power", "shared_voting_power", "sole_dispositive_power", "shared_dispositive_power",
            "voting_sole", "voting_shared", "voting_none", "contratos", "cantidad"}
VALUE_COLS = {"market_value", "market_value_native", "market_value_base", "unrealized_pnl",
              "unrealized_pnl_base", "realized_pnl", "realized_pnl_base", "cost_basis_native",
              "cost_basis_base", "balance", "settled_cash", "amount", "aggregate_market_value",
              "acquired_amount", "disposed_amount", "value_usd", "value_usd_thousands",
              "positions_value_base", "cash_value_base", "total_value_base", "net_external_flow_base",
              "balance_native", "balance_base", "fees", "entry_fee", "exit_fee", "dividends_total",
              "equity_value", "revenue", "fcf", "value", "previous_value", "new_value", "actual_value",
              "target_value", "normalized_value", "metric_value", "numerator", "denominator", "variance",
              "base", "usd", "fee_entrada", "fee_salida"}
PLAN_COLS = {"monthly_contribution"}
# Pesos de cartera: se transforman (y se renormalizan al mismo total dentro de cada lista).
WEIGHT_QUALIFIED = {"position_daily_snapshots.weight"}
# Razones, puntuaciones, tasas y costes de la propia app: no son importes ni pesos de la cartera.
KEEP_COLS = {"margin_of_safety", "data_confidence_score", "volume", "weight_pct", "confidence", "interest_rate",
             "ratio", "rate", "fx_rate", "ownership_pct", "percent_of_class", "score", "base_score",
             "outcome_return", "probability", "daily_return", "cumulative_twr", "pricing_coverage", "strength",
             "variance_percent", "upside_at_entry", "conviction", "threshold", "input_cost", "output_cost",
             "cost", "cost_eur", "volumen", "sr_periodo", "sr0_periodo", "dsr", "pnl_pct_neto"}
KEEP_QUALIFIED = {"knowledge_graph_edges.weight", "valuation_level_states.margin",
                   # Tasas de funding, valor/umbral del indicador: razones de la app, no importes.
                   "cripto_funding.tasa", "cripto_funding.proxima_tasa",
                   "crypto_signals.valor", "crypto_signals.umbral"}
MONEY_COLS = PRICE_COLS | QTY_COLS | VALUE_COLS | PLAN_COLS
SCALED_JSON_KEYS = {"price": "price", "weight": "weight", "value": "price"}  # value: umbral numerico del criterio del screener


def _kind(table: str, column: str) -> str | None:
    q = f"{table}.{column}"
    if q in WEIGHT_QUALIFIED:
        return "weight"
    if q in KEEP_QUALIFIED or column in KEEP_COLS:
        return "keep"
    if column in PRICE_COLS:
        return "price"
    if column in QTY_COLS:
        return "qty"
    if column in VALUE_COLS:
        return "value"
    if column in PLAN_COLS:
        return "plan"
    return None


def unclassified_columns() -> list[str]:
    return [f"{t.name}.{c.name}" for t in cerebro_seed.Base.metadata.sorted_tables for c in t.columns
            if isinstance(c.type, (Numeric, Float)) and not c.foreign_keys and _kind(t.name, c.name) is None]


def _factor(company_id: int, salt: int) -> Decimal:
    """Factor determinista por empresa, siempre a más de un 10 % de 1 (nunca deja el importe igual)."""
    f = 0.6 + ((company_id * salt) % 17) / 20  # 0,60 .. 1,40
    if abs(f - 1) < 0.1:
        f += 0.25
    return Decimal(str(round(f, 2)))


def _scale_weights(items: list[dict]) -> None:
    """Pesos de una lista: factor distinto por posición y mismo total que el original."""
    idx = [i for i, it in enumerate(items) if isinstance(it.get("weight"), (int, float))
           and not isinstance(it.get("weight"), bool)]
    if not idx:
        return
    total = sum(float(items[i]["weight"]) for i in idx)
    if total <= 0 or any(float(items[i]["weight"]) < 0 for i in idx):
        return  # sin pesos positivos (p. ej. solo ceros): no hay nada que ocultar ni que renormalizar
    raw = [float(items[i]["weight"]) * float(_factor(n + 1, 13)) for n, i in enumerate(idx)]
    norm = sum(raw)
    for n, i in enumerate(idx):
        items[i]["weight"] = round(raw[n] / norm * total, 1)


def _scale_json(value, company_id: int, where: str):
    """Transforma los números de un JSON; falla cerrado ante una clave numérica sin regla."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                kind = SCALED_JSON_KEYS.get(k)
                if kind is None:
                    raise RuntimeError(f"Número en JSON sin regla de anonimizado: {where}.{k}")
                out[k] = round(float(Decimal(str(v)) * _factor(company_id or 1, 7)), 2) if kind == "price" else v
            else:
                out[k] = _scale_json(v, company_id, f"{where}.{k}")
        return out
    if isinstance(value, list):
        items = [_scale_json(v, company_id, where + "[]") for v in value]
        if all(isinstance(i, dict) for i in items):
            _scale_weights(items)
        return items
    return value


def _scale_numbers(db: Session) -> None:
    for tbl in cerebro_seed.Base.metadata.sorted_tables:
        cols = [c for c in tbl.columns if isinstance(c.type, (Numeric, Float, JSON)) and not c.foreign_keys]
        rows = db.execute(tbl.select()).mappings().all()
        used = [c for c in cols if any(r[c.name] is not None for r in rows)]
        unknown = [c.name for c in used if isinstance(c.type, (Numeric, Float)) and _kind(tbl.name, c.name) is None]
        if unknown:
            raise RuntimeError(f"Columna numérica sin regla de anonimizado: {tbl.name}.{unknown}")
        for row in rows:
            cid = (row.get("company_id", 0)) or 1
            fp, fq = _factor(cid, 7), _factor(cid, 11)
            changes = {}
            for c in used:
                v = row[c.name]
                if v is None:
                    continue
                if isinstance(c.type, JSON):
                    new = _scale_json(v, cid, f"{tbl.name}.{c.name}")
                    if new != v:
                        changes[c.name] = new
                    continue
                kind = _kind(tbl.name, c.name)
                if kind in ("keep", "weight"):
                    continue
                f = fp if kind == "price" else fq if kind == "qty" else fp * fq if kind == "value" else Decimal("0.83")
                changes[c.name] = (Decimal(str(v)) * f).quantize(Decimal("0.01"))
            if changes:
                db.connection().execute(
                    tbl.update().where(*[c == row[c.name] for c in tbl.primary_key.columns]).values(**changes))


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


def _num_leaves(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _num_leaves(v, f"{path}.{k}")
    elif isinstance(value, list):
        for n, v in enumerate(value):
            yield from _num_leaves(v, f"{path}[{n}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield path, value


def surviving_amounts(real: Session, anon: Session) -> list[str]:
    """Importes, pesos y números en JSON idénticos al original (misma fila y columna, distintos de 0)."""
    found: list[str] = []
    for tbl in cerebro_seed.Base.metadata.sorted_tables:
        cols = [c for c in tbl.columns if isinstance(c.type, JSON)
                or (isinstance(c.type, (Numeric, Float)) and _kind(tbl.name, c.name) not in ("keep", None))]
        if not cols:
            continue
        pk = [c.name for c in tbl.primary_key.columns]
        a_rows = {tuple(r[k] for k in pk): r for r in anon.execute(tbl.select()).mappings().all()}
        for r in real.execute(tbl.select()).mappings().all():
            key = tuple(r[k] for k in pk)
            other = a_rows.get(key)
            if other is None:
                continue
            for c in cols:
                v = r[c.name]
                if v is None:
                    continue
                if isinstance(c.type, JSON):
                    mine = dict(_num_leaves(v))
                    theirs = dict(_num_leaves(other[c.name]))
                    found += [f"{tbl.name}.{c.name}{p}#{key}={x}" for p, x in mine.items()
                              if x != 0 and theirs.get(p) == x]
                elif Decimal(str(v)) != 0 and Decimal(str(other[c.name])) == Decimal(str(v)):
                    found.append(f"{tbl.name}.{c.name}#{key}={v}")
    return found


__all__ = ["anon_dca_reader", "anonymized_session", "leaks", "mapping", "surviving_amounts", "unclassified_columns"]
