"""Contexto de mercado autenticado.

El snapshot del régimen es de solo lectura persistida; la respuesta compone
además ``macro_context`` (fuentes oficiales en vivo, cacheadas, con cache
negativa corta cuando caen) en la lectura, sin tocar cómputo ni checksum.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.async_bridge import run_from_any_context
from app.services.macro_evidence import build_macro_evidence_pack, macro_context_block
from app.services.market_snapshot_service import latest_snapshot

router = APIRouter()


@router.get("/regime")
def regime(db: Session = Depends(get_db)) -> dict:
    # Handler síncrono: FastAPI lo corre en su threadpool, así que ni
    # latest_snapshot (SQLAlchemy síncrono) ni el pack macro (que puentea
    # su propio loop con run_from_any_context) pisan el event loop.
    payload = latest_snapshot(db)
    # Contexto macro oficial citado JUNTO al snapshot: composición en la
    # lectura, sin tocar el cómputo ni el checksum del régimen. Fail-closed:
    # si las fuentes no responden, el bloque lo declara (nunca se esconde).
    try:
        pack = run_from_any_context(build_macro_evidence_pack())
    except Exception:  # noqa: BLE001 - el régimen nunca rompe por el contexto
        pack = {"status": "unavailable", "sources": [], "disclaimer": None}
    payload["macro_context"] = macro_context_block(pack)
    return payload
