"""Rellena metadata.accession_number en Documents SEC antiguos.

Los documentos SEC ingeridos antes de que la ingesta guardara filing_metadata
(p. ej. NVDA, 26-28 sept 2026) tienen la metadata sin ``accession_number``.
La accesion SI es inequivoca desde la URL de EDGAR:

    https://www.sec.gov/Archives/edgar/data/<cik>/<18 digitos>/<fichero>
    -> <10 digitos>-<2>-<6>

Alcance deliberadamente minimo:

* SOLO accession_number. ``form`` NO se infiere (ni de la URL ni del titulo).
* Solo si la clave falta o esta vacia; nunca pisa un valor existente.
* Solo URLs sec.gov con la estructura exacta; si la Company tiene CIK y no
  coincide con el de la URL, se descarta.
* Un tenant por ejecucion (``--tenant-id`` obligatorio).
* Dry-run por defecto. ``--confirm`` exige ``--backup`` y lo escribe ANTES de
  tocar nada. ``--restore`` devuelve la metadata previa, y solo en filas cuya
  accession sigue siendo la que puso el backfill.
* ``--restore`` REEMPLAZA la metadata entera por la copia previa guardada: si
  tras el backfill se escribio otra clave en esa fila (sin tocar accession),
  se pierde. Es una reversion al estado exacto previo, no un borrado de la clave.
* ``--backup`` no se sobrescribe: un segundo ``--confirm`` con la misma ruta
  falla antes de tocar nada (usar una ruta distinta por pasada).

    python scripts/backfill_document_accession.py --tenant-id 2
    python scripts/backfill_document_accession.py --tenant-id 2 --confirm --backup /tmp/acc_t2.json
    python scripts/backfill_document_accession.py --tenant-id 2 --restore /tmp/acc_t2.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company, Document  # noqa: E402

_EDGAR_URL = re.compile(r"^https://(?:www\.)?sec\.gov/Archives/edgar/data/(\d{1,10})/(\d{18})/[^/?#]+$")


def accession_from_url(url: str | None) -> tuple[str, str] | None:
    """(cik sin ceros, accession 10-2-6) o None si la URL no es inequivoca."""
    match = _EDGAR_URL.match((url or "").strip())
    if match is None:
        return None
    cik, digits = match.groups()
    return cik.lstrip("0") or "0", f"{digits[:10]}-{digits[10:12]}-{digits[12:]}"


def select_candidates(db, tenant_id: int, *, limit: int | None = None) -> tuple[list[dict], list[dict]]:
    stmt = (
        select(Document, Company.cik)
        .join(Company, Company.id == Document.company_id)
        .where(Document.tenant_id == tenant_id, Document.source_type == "SEC")
        .order_by(Document.id)
    )
    candidates: list[dict] = []
    skipped: list[dict] = []
    for document, company_cik in db.execute(stmt).all():
        metadata = dict(document.metadata_ or {})
        if str(metadata.get("accession_number") or "").strip():
            continue
        parsed = accession_from_url(document.source_url)
        if parsed is None:
            skipped.append(
                {"document_id": int(document.id), "reason": "URL no es un documento EDGAR inequivoco"}
            )
            continue
        url_cik, accession = parsed
        if str(company_cik or "").strip() and str(company_cik).strip().lstrip("0") != url_cik:
            skipped.append(
                {"document_id": int(document.id), "reason": "CIK de la URL distinto al de la empresa"}
            )
            continue
        if limit is not None and len(candidates) >= max(limit, 0):
            break
        candidates.append(
            {
                "document_id": int(document.id),
                "tenant_id": int(tenant_id),
                "accession_number": accession,
                "previous_metadata": metadata,
            }
        )
    return candidates, skipped


def apply_candidates(db, candidates: list[dict]) -> int:
    changed = 0
    for item in candidates:
        document = db.get(Document, item["document_id"])
        if document is None or document.tenant_id != item["tenant_id"]:
            continue
        metadata = dict(document.metadata_ or {})
        if str(metadata.get("accession_number") or "").strip():
            continue
        metadata["accession_number"] = item["accession_number"]
        document.metadata_ = metadata
        changed += 1
    if changed:
        db.commit()
    return changed


def restore_backup(db, tenant_id: int, items: list[dict]) -> int:
    restored = 0
    for item in items:
        if int(item["tenant_id"]) != tenant_id:
            continue
        document = db.get(Document, item["document_id"])
        if document is None or document.tenant_id != tenant_id:
            continue
        if (document.metadata_ or {}).get("accession_number") != item["accession_number"]:
            continue
        document.metadata_ = dict(item["previous_metadata"])
        restored += 1
    if restored:
        db.commit()
    return restored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--confirm", action="store_true", help="Escribe; sin esto solo lista")
    parser.add_argument("--backup", help="Ruta JSON del backup (obligatoria con --confirm)")
    parser.add_argument("--restore", help="Restaura desde un backup JSON")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    if args.confirm and not args.backup:
        parser.error("--confirm exige --backup")
    if args.confirm and Path(args.backup).exists():
        parser.error("--backup ya existe: no se sobrescribe (perderia el restore de la pasada anterior)")

    db = SessionLocal()
    try:
        if args.restore:
            items = json.loads(Path(args.restore).read_text(encoding="utf-8"))["items"]
            print(json.dumps({"restored": restore_backup(db, args.tenant_id, items)}))
            return
        candidates, skipped = select_candidates(db, args.tenant_id, limit=args.limit)
        changed = 0
        if args.confirm:
            with open(args.backup, "x", encoding="utf-8") as handle:
                handle.write(
                    json.dumps({"tenant_id": args.tenant_id, "items": candidates}, ensure_ascii=False)
                )
            changed = apply_candidates(db, candidates)
        print(
            json.dumps(
                {
                    "dry_run": not args.confirm,
                    "tenant_id": args.tenant_id,
                    "candidates": len(candidates),
                    "filled": changed,
                    "skipped": skipped,
                    "sample": [
                        {k: v for k, v in c.items() if k != "previous_metadata"} for c in candidates[:20]
                    ],
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
