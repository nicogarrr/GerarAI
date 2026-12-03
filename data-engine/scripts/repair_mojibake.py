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
- El dedupe de listas JSON elimina tambien duplicados identicos PREEXISTENTES de esa lista (no solo
  los nacidos del mojibake): cambia contenido, es benigno y queda en el backup.
- ``--restore BACKUP [--apply]`` deshace un apply (celdas y filas borradas).
- Solo el tenant indicado. No se regenera ninguna tesis ni se llama a ningun proveedor.

``--dedupe-estimated``: ademas, en ``ThesisVersion.catalysts`` quita la copia SIN
la clave ``estimated`` cuando dos catalizadores del mismo (label, date) solo
difieren en esa clave (gana la copia CON la clave, que declara si la fecha es
estimada). Cualquier otra forma de duplicado (mas de 2 items, ambos con o sin
la clave, o diferencias en otro campo) es un CONFLICTO: se reporta en
``estimated_conflicts`` y no se toca. Mismo dry-run, backup y restore.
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
# Solo mojibake INEQUIVOCO: inicio Ã / Â (letras acentuadas y signos latinos) o â (puntuacion
# de 3 bytes: comillas, guiones, puntos suspensivos, euro). Cualquier otra mayuscula latina
# seguida de una comilla curva o similar es texto legitimo ("“CAFÉ”", "¿QUÉ…", "Maß”") y
# NO se toca. El resultado ademas debe ser un caracter esperable para ese inicio.
_ALLOWED = {
    "\u00c3": set("áéíóúñüçàèìòùâêîôûäëïöÿãõÁÉÍÓÚÑÜÇ"),
    "\u00c2": set("¿¡°ªº·£§©®«»½¼¾±¬¢¥"),
    "\u00e2": set("\u2013\u2014\u2018\u2019\u201c\u201d\u2022\u2026\u20ac\u2122"),
}
_RUN = re.compile(rf"[\u00c3\u00c2\u00e2][{_CONT}]{{1,2}}")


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
    # La secuencia usa 1 inicio + n continuaciones: se prueba la mas larga que decodifique.
    for length in range(len(raw), 1, -1):
        try:
            fixed = raw[:length].decode("utf-8")
        except UnicodeDecodeError:
            continue
        if fixed in _ALLOWED[run[0]]:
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


def dedupe_estimated_catalysts(value: Any) -> tuple[Any, list[dict]]:
    """Quita la copia SIN la clave ``estimated`` cuando dos catalizadores del mismo
    (label, date) solo difieren en esa clave.

    Gana la copia CON la clave (la que declara si la fecha es estimada) y se
    conserva el orden. Cualquier otra forma de duplicado (mas de 2 items, ambos
    con o sin la clave, o diferencias en otro campo) es un conflicto: se reporta
    y no se toca. Devuelve (nueva lista, conflictos).
    """
    if not isinstance(value, list):
        return value, []
    groups: dict[tuple[str, str | None], list[int]] = {}
    for i, item in enumerate(value):
        if isinstance(item, dict):
            day = item.get("date")
            key = (str(item.get("label") or ""), str(day) if day is not None else None)
            groups.setdefault(key, []).append(i)
    drop: set[int] = set()
    conflicts: list[dict] = []
    for (label, day), idxs in groups.items():
        if len(idxs) < 2:
            continue
        stripped = []
        for i in idxs:
            item = dict(value[i])
            has_key = "estimated" in item
            item.pop("estimated", None)
            stripped.append((i, has_key, json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)))
        identical_ignoring_key = len({body for _, _, body in stripped}) == 1
        with_key = [i for i, has_key, _ in stripped if has_key]
        without_key = [i for i, has_key, _ in stripped if not has_key]
        if len(idxs) == 2 and identical_ignoring_key and len(with_key) == 1:
            drop.add(without_key[0])
        else:
            conflicts.append(
                {
                    "label": label,
                    "date": day,
                    "items": len(idxs),
                    "with_estimated_key": len(with_key),
                    "identical_ignoring_estimated": identical_ignoring_key,
                }
            )
    if not drop:
        return value, conflicts
    return [item for i, item in enumerate(value) if i not in drop], conflicts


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


def scan(db, tenant: int, models: dict, *, dedupe_estimated: bool = False) -> dict:
    """Plan de cambios sin escribir: celdas a reparar y filas catalysts a borrar.

    Con ``dedupe_estimated`` ademas planifica la retirada de la copia sin clave
    ``estimated`` en ThesisVersion.catalysts y reporta los conflictos intactos.
    """
    from sqlalchemy import select

    from app.models.entities import Company

    tickers = dict(db.execute(select(Company.id, Company.ticker)).all())
    cells: list[dict] = []
    estimated_conflicts: list[dict] = []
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
                deduped = False
                if (
                    dedupe_estimated
                    and model_name == "ThesisVersion"
                    and col == "catalysts"
                    and new is not None
                ):
                    newer, col_conflicts = dedupe_estimated_catalysts(new)
                    deduped = newer != new
                    new = newer
                    for conflict in col_conflicts:
                        estimated_conflicts.append(
                            {
                                "pk": row.id,
                                "ticker": tickers.get(getattr(row, "company_id", None)),
                                **conflict,
                            }
                        )
                if count or deduped:
                    cell = {
                        "table": model.__tablename__,
                        "pk": row.id,
                        "column": col,
                        "old": value,
                        "new": new,
                        "ticker": tickers.get(getattr(row, "company_id", None)),
                        "sample": _snippet(json.dumps(value, ensure_ascii=False)),
                        "strings": count,
                    }
                    if deduped:
                        cell["dedupe_estimated"] = True
                    cells.append(cell)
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
                        "id": row.id,
                        "tenant_id": row.tenant_id,
                        "company_id": row.company_id,
                        "title": row.title,
                        "due_date": row.due_date.isoformat() if row.due_date else None,
                        "catalyst_type": row.catalyst_type,
                        "materiality_score": row.materiality_score,
                        "status": row.status,
                        "source_id": row.source_id,
                    },
                }
            )
        seen_new.add(k)
    return {"cells": cells, "deletions": deletions, "estimated_conflicts": estimated_conflicts}


def summarize(plan: dict) -> dict:
    by_col = Counter(f"{c['table']}.{c['column']}" for c in plan["cells"])
    by_ticker = Counter(str(c["ticker"]) for c in plan["cells"])
    return {
        "cells_to_repair": len(plan["cells"]),
        "estimated_dedupes": sum(1 for c in plan["cells"] if c.get("dedupe_estimated")),
        "estimated_conflicts": plan["estimated_conflicts"],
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
    with backup_file.open("x", encoding="utf-8") as handle:  # falla si ya existe: no se pisa un backup
        handle.write(json.dumps(backup, ensure_ascii=False, default=str))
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


def restore_backup(db, backup: dict, models: dict, tenant: int) -> dict:
    """Deshace un --apply: devuelve el valor original de cada celda y recrea las filas borradas.

    Solo restaura filas del tenant indicado y no pisa una fila ``catalysts`` que ya exista.
    """
    from datetime import date

    by_table = {m.__tablename__: m for m in models.values()}
    restored = recreated = 0
    try:
        for cell in backup["cells"]:
            row = db.get(by_table[cell["table"]], cell["pk"])
            if row is None or row.tenant_id != tenant:
                continue
            setattr(row, cell["column"], cell["old"])
            restored += 1
        catalyst = models["Catalyst"]
        for item in backup["deleted_rows"]:
            data = dict(item["row"])
            if data["tenant_id"] != tenant or db.get(catalyst, data["id"]) is not None:
                continue
            if data["due_date"]:
                data["due_date"] = date.fromisoformat(data["due_date"])
            db.add(catalyst(**data))
            recreated += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"cells_restored": restored, "catalyst_rows_recreated": recreated}


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--tenant", type=int, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-file", default="")
    parser.add_argument("--restore", default="", help="Deshace un apply desde su backup (con --apply)")
    parser.add_argument(
        "--dedupe-estimated",
        action="store_true",
        help="Quita de ThesisVersion.catalysts la copia sin clave 'estimated' de cada duplicado "
        "que solo difiere en esa clave; los conflictos se reportan sin tocar",
    )
    args = parser.parse_args()
    if args.apply and not args.backup_file and not args.restore:
        parser.error("--apply exige --backup-file")

    from app.core.database import SessionLocal
    from app.models import entities

    models = {name: getattr(entities, name) for name, _t, _j in TARGETS}
    db = SessionLocal()
    db.info["tenant_id"] = args.tenant
    try:
        if args.restore:
            backup = json.loads(Path(args.restore).read_text(encoding="utf-8"))
            if not args.apply:
                print(
                    json.dumps(
                        {
                            "dry_run": True,
                            "cells": len(backup["cells"]),
                            "deleted_rows": len(backup["deleted_rows"]),
                        },
                        indent=1,
                    )
                )
                return
            print(json.dumps(restore_backup(db, backup, models, args.tenant), indent=1))
            return
        plan = scan(db, args.tenant, models, dedupe_estimated=args.dedupe_estimated)
        out = {"dry_run": not args.apply, "tenant": args.tenant, **summarize(plan)}
        failed = False
        if args.apply and (plan["cells"] or plan["deletions"]):
            apply_plan(db, plan, models, Path(args.backup_file))
            after = scan(db, args.tenant, models, dedupe_estimated=args.dedupe_estimated)
            out["remaining_cells"] = len(after["cells"])
            failed = bool(after["cells"])
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
        if failed:
            sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
