"""Detecta y repara mojibake (UTF-8 leido como cp1252/latin-1, p. ej. "PrÃ³ximos").

DRY-RUN por defecto: solo cuenta y muestra ejemplos. Con ``--apply`` exige
``--backup-file`` y escribe ese JSON (valor original de cada celda tocada y de cada
fila borrada) ANTES de cambiar nada; todo va en una transaccion y luego se vuelve a
barrer: si queda mojibake reparable, sale con codigo 1.

    python scripts/repair_mojibake.py --tenant 2                       # informe
    python scripts/repair_mojibake.py --tenant 2 --apply --backup-file /tmp/mojibake_backup.json

Reglas:
- Solo se repara un tramo "inicio de secuencia + 1-3 continuaciones" que decodifica
  como UTF-8 estricto y que, vuelto a codificar, da exactamente el original (reversible).
  El texto correcto del mismo campo no se toca (se repara por tramos, no el campo entero).
- En listas JSON (catalizadores, criterios...) que contenian algun elemento reparado se
  eliminan los elementos IDENTICOS tras reparar (el duplicado "mojibake + correcto"),
  conservando el orden. Las filas ``catalysts`` que quedarian identicas a otra existente
  (empresa, titulo, fecha, tipo) se borran, tambien con backup.
- Solo el tenant indicado. No se regenera ninguna tesis ni se llama a ningun proveedor.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _continuation_chars() -> str:
    chars = []
    for byte in range(0x80, 0xC0):
        try:
            chars.append(bytes([byte]).decode("cp1252"))
        except UnicodeDecodeError:  # 0x81, 0x8D, 0x8F, 0x90, 0x9D: sin definir en cp1252
            pass
        chars.append(chr(byte))  # lectura latin-1 pura (controles C1)
    return "".join(re.escape(c) for c in dict.fromkeys(chars))


_CONT = _continuation_chars()
# Inicio de secuencia UTF-8 de 2-4 bytes visto como latin-1/cp1252 (U+00C2..U+00F4).
_RUN = re.compile(rf"[\u00c2-\u00f4][{_CONT}]{{1,3}}")


def _to_bytes(run: str) -> bytes | None:
    out = bytearray()
    for char in run:
        try:
            out += char.encode("cp1252")
        except UnicodeEncodeError:
            if ord(char) > 0xFF:
                return None
            out.append(ord(char))
    return bytes(out)


def _fix_run(match: re.Match[str]) -> str:
    run = match.group(0)
    raw = _to_bytes(run)
    if raw is None:
        return run
    # Una secuencia de longitud n usa 1 inicio + (n-1) continuaciones: se prueba la mas larga.
    for length in range(len(raw), 1, -1):
        piece = raw[:length]
        try:
            fixed = piece.decode("utf-8")
        except UnicodeDecodeError:
            continue
        return fixed + run[length:]
    return run


def repair_text(text: str) -> str:
    return _RUN.sub(_fix_run, text)


def has_mojibake(text: str) -> bool:
    return repair_text(text) != text


def repair_json(value: Any) -> tuple[Any, int]:
    """Repara cada cadena de un JSON. Devuelve (nuevo valor, cadenas reparadas)."""
    if isinstance(value, str):
        fixed = repair_text(value)
        return fixed, int(fixed != value)
    if isinstance(value, list):
        items, count = [], 0
        for item in value:
            new, n = repair_json(item)
            items.append(new)
            count += n
        if count:  # solo si esta lista tenia algo corrupto: quita identicos tras reparar
            seen: set[str] = set()
            unique = []
            for item in items:
                key = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
                if key not in seen:
                    seen.add(key)
                    unique.append(item)
            items = unique
        return items, count
    if isinstance(value, dict):
        out, count = {}, 0
        for key, item in value.items():
            new, n = repair_json(item)
            out[key] = new
            count += n
        return out, count
    return value, 0


# (modelo, columnas de texto, columnas JSON)
TARGETS = (
    (
        "ThesisVersion",
        ("thesis_markdown", "executive_summary", "hypothesis"),
        ("catalysts", "invalidation_criteria", "invalidation_rules", "narrative_sections"),
    ),
    ("ThesisSection", ("title", "body"), ()),
    ("ThesisDiff", ("change_summary",), ()),
    ("Catalyst", ("title",), ()),
)


def _snippet(text: str, width: int = 36) -> str:
    match = _RUN.search(text)
    if not match:
        return ""
    return text[max(match.start() - 12, 0) : match.start() + width]


def scan(db, tenant: int, models: dict) -> dict:
    """Plan de cambios sin escribir: celdas a reparar y filas catalysts a borrar."""
    from sqlalchemy import select

    from app.models.entities import Company

    tickers = dict(db.execute(select(Company.id, Company.ticker)).all())
    cells: list[dict] = []
    for model_name, text_cols, json_cols in TARGETS:
        model = models[model_name]
        for row in db.scalars(select(model).where(model.tenant_id == tenant)).all():
            for col in text_cols:
                value = getattr(row, col, None)
                if isinstance(value, str) and has_mojibake(value):
                    cells.append(
                        {
                            "table": model.__tablename__,
                            "pk": row.id,
                            "column": col,
                            "old": value,
                            "new": repair_text(value),
                            "ticker": tickers.get(getattr(row, "company_id", None)),
                            "sample": _snippet(value),
                        }
                    )
            for col in json_cols:
                value = getattr(row, col, None)
                new, count = repair_json(value) if value is not None else (None, 0)
                if count:
                    cells.append(
                        {
                            "table": model.__tablename__,
                            "pk": row.id,
                            "column": col,
                            "old": value,
                            "new": new,
                            "ticker": tickers.get(getattr(row, "company_id", None)),
                            "sample": _snippet(json.dumps(value, ensure_ascii=False)),
                            "strings": count,
                        }
                    )
    catalyst = models["Catalyst"]
    rows = db.scalars(select(catalyst).where(catalyst.tenant_id == tenant)).all()

    def key(row, title):
        return (row.company_id, title, row.due_date, row.catalyst_type)

    existing = {key(r, r.title) for r in rows if not has_mojibake(r.title)}
    deletions = []
    seen_new: set = set()
    for row in rows:
        if not has_mojibake(row.title):
            continue
        k = key(row, repair_text(row.title))
        if k in existing or k in seen_new:
            deletions.append(
                {
                    "table": "catalysts",
                    "pk": row.id,
                    "row": {
                        "company_id": row.company_id,
                        "title": row.title,
                        "due_date": str(row.due_date),
                        "catalyst_type": row.catalyst_type,
                        "status": row.status,
                    },
                }
            )
        seen_new.add(k)
    return {"cells": cells, "deletions": deletions}


def summarize(plan: dict) -> dict:
    by_col = Counter(f"{c['table']}.{c['column']}" for c in plan["cells"])
    by_ticker = Counter(str(c["ticker"]) for c in plan["cells"])
    return {
        "cells_to_repair": len(plan["cells"]),
        "catalyst_rows_to_delete_as_duplicates": len(plan["deletions"]),
        "by_column": dict(by_col),
        "by_ticker": dict(by_ticker),
        "samples": [
            {k: c[k] for k in ("table", "pk", "column", "ticker", "sample")} for c in plan["cells"][:12]
        ],
    }


def apply_plan(db, plan: dict, models: dict, backup_file: Path) -> None:
    """Backup JSON primero; luego todo en una transaccion."""
    backup = {
        "cells": [{k: c[k] for k in ("table", "pk", "column", "old")} for c in plan["cells"]],
        "deleted_rows": plan["deletions"],
    }
    backup_file.write_text(json.dumps(backup, ensure_ascii=False, default=str), encoding="utf-8")
    if not backup_file.is_file() or backup_file.stat().st_size == 0:
        raise RuntimeError("backup no escrito: no se toca nada")
    by_table = {m.__tablename__: m for m in models.values()}
    try:
        for cell in plan["cells"]:
            row = db.get(by_table[cell["table"]], cell["pk"])
            setattr(row, cell["column"], cell["new"])
        for item in plan["deletions"]:
            row = db.get(models["Catalyst"], item["pk"])
            if row is not None:
                db.delete(row)
        db.commit()
    except Exception:
        db.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--tenant", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-file", default="")
    args = parser.parse_args()
    if args.apply and not args.backup_file:
        parser.error("--apply exige --backup-file")

    from app.core.database import SessionLocal
    from app.models import entities

    models = {name: getattr(entities, name) for name, _t, _j in TARGETS}
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        plan = scan(db, args.tenant, models)
        out = {"dry_run": not args.apply, "tenant": args.tenant, **summarize(plan)}
        failed = False
        if args.apply and (plan["cells"] or plan["deletions"]):
            apply_plan(db, plan, models, Path(args.backup_file))
            after = scan(db, args.tenant, models)
            out["remaining_cells"] = len(after["cells"])
            failed = bool(after["cells"])
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
        if failed:
            sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
