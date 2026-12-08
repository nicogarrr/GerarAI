"""Read-only, authenticated market context from persisted snapshots."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.macro_evidence import build_macro_evidence_pack, macro_context_block
from app.services.market_snapshot_service import latest_snapshot

router = APIRouter()


@router.get("/regime")
async def regime(db: Session = Depends(get_db)) -> dict:
    payload = latest_snapshot(db)
    # Contexto macro oficial citado JUNTO al snapshot: composición en la
    # lectura, sin tocar el cómputo ni el checksum del régimen. Fail-closed:
    # si las fuentes no responden, el bloque lo declara (nunca se esconde).
    try:
        pack = await build_macro_evidence_pack()
    except Exception:  # noqa: BLE001 - el régimen nunca rompe por el contexto
        pack = {"status": "unavailable", "sources": [], "disclaimer": None}
    payload["macro_context"] = macro_context_block(pack)
    return payload
