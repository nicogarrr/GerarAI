"""Ingesta incremental de presentaciones FCC desde la API oficial del ECFS.

Fuente: ``https://ecfsapi.fcc.gov/filings`` (la API JSON que consume la web
publica del ECFS; sin clave. La API documentada con clave gratuita de
api.data.gov es ``publicapi.fcc.gov/ecfs/filings``).

Mapeo ticker -> nombre legal del filer, explicito y declarado. La FCC indexa
por nombre de la empresa que firma, no por ticker: si el ticker no esta
mapeado, ese ticker NO se ingiere y el hueco se declara en la respuesta del
tool del cerebro (nunca se adivina el nombre).

Idempotencia: ``dedupe_key`` = sha256(tenant | source | submission_id); una
re-ingesta del mismo documento no duplica la fila.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.fcc_filing import FccFiling

ECFS_BASE_URL = "https://ecfsapi.fcc.gov/filings"
ECFS_FILING_URL = "https://www.fcc.gov/ecfs/filing/"
DEFAULT_TIMEOUT = 30

# Mapeo explicito ticker -> nombre legal del filer en la FCC. Anadir una
# entrada exige verificar el nombre exacto en ecfsapi; un ticker sin entrada
# se declara como hueco, nunca se adivina.
TICKER_FILER_MAP: dict[str, str] = {
    "ASTS": "AST & Science, LLC",
}

# Tipos de presentacion que son una decision de la FCC. Todo lo demas
# (comment, ex parte, errata, petition...) se presenta como
# «presentacion, no aprobacion».
_DECISION_MARKERS = ("ORDER", "DECISION", "AUTHORIZATION")


def _dedupe_key(tenant_id: int | None, source: str, submission_id: str) -> str:
    base = f"{tenant_id}|{source}|{submission_id}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def _is_decision_type(filing_type: str | None) -> bool:
    if not filing_type:
        return False
    upper = filing_type.upper()
    return any(marker in upper for marker in _DECISION_MARKERS)


def _parse_date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _filing_type_of(item: dict) -> str | None:
    st = item.get("submissiontype")
    if isinstance(st, dict):
        desc = st.get("description")
        if isinstance(desc, str) and desc.strip():
            return desc.strip()
    return None


def _proceeding_of(item: dict) -> str | None:
    proceedings = item.get("proceedings")
    if isinstance(proceedings, list) and proceedings:
        name = (proceedings[0] or {}).get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def _title_of(item: dict) -> str | None:
    documents = item.get("documents")
    if isinstance(documents, list) and documents:
        description = (documents[0] or {}).get("description")
        if isinstance(description, str) and description.strip():
            return description.strip()
    return None


def _filer_name_of(item: dict) -> str | None:
    filers = item.get("filers")
    if isinstance(filers, list) and filers:
        name = (filers[0] or {}).get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


async def _get_json(client: httpx.AsyncClient, params: dict[str, str]) -> dict:
    response = await client.get(ECFS_BASE_URL, params=params)
    response.raise_for_status()
    return response.json()


async def fetch_ecfs_filings(
    client: httpx.AsyncClient,
    filer_name: str,
    since: datetime | None,
) -> list[dict]:
    """Lee del ECFS las presentaciones del filer, mas recientes primero.

    ``since`` acota la consulta por fecha de diseminacion (incremental);
    sin ``since`` trae la primera pagina completa.
    """
    query = f'filers.name:("{filer_name}")'
    if since is not None:
        query += f" AND date_disseminated:[{since.date().isoformat()} TO *]"
    payload = await _get_json(
        client,
        {
            "q": query,
            "limit": "100",
            "sort": "date_disseminated,DESC",
        },
    )
    items = payload.get("filing")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def filing_url(submission_id: str) -> str:
    return f"{ECFS_FILING_URL}{submission_id}"


async def sync_tenant_filings(
    db: Session,
    tenant_id: int | None,
    client: httpx.AsyncClient,
) -> dict[str, Any]:
    """Ingesta incremental de todos los tickers mapeados.

    Devuelve un resumen por ticker (nuevas filas, total guardado, fecha del
    ultimo documento) y la lista de tickers declarados sin mapeo. Los
    errores de la fuente se propagan: nunca se silencia un fallo de ingesta.
    """
    summary: dict[str, Any] = {"por_ticker": {}}
    for ticker, filer_name in TICKER_FILER_MAP.items():
        last = db.scalar(
            select(func.max(FccFiling.date_received)).where(
                FccFiling.tenant_id == tenant_id,
                FccFiling.ticker == ticker,
            )
        )
        items = await fetch_ecfs_filings(client, filer_name, last)
        created = 0
        for item in items:
            submission_id = item.get("id_submission")
            if not isinstance(submission_id, str) or not submission_id.strip():
                continue
            submission_id = submission_id.strip()
            key = _dedupe_key(tenant_id, "ecfs", submission_id)
            exists = db.scalar(
                select(FccFiling.id).where(
                    FccFiling.tenant_id == tenant_id,
                    FccFiling.dedupe_key == key,
                )
            )
            if exists is not None:
                continue
            filing_type = _filing_type_of(item)
            row = FccFiling(
                company_id=None,
                ticker=ticker,
                source="ecfs",
                submission_id=submission_id,
                filer_name=_filer_name_of(item),
                title=_title_of(item),
                filing_type=filing_type,
                proceeding=_proceeding_of(item),
                file_number=(item.get("file_number") or None),
                date_received=_parse_date(item.get("date_received")),
                url=filing_url(submission_id),
                is_decision=_is_decision_type(filing_type),
                raw=item,
                dedupe_key=key,
            )
            if tenant_id is not None:
                row.tenant_id = tenant_id
            db.add(row)
            created += 1
        if created:
            db.flush()
        total = db.scalar(
            select(func.count(FccFiling.id)).where(
                FccFiling.tenant_id == tenant_id,
                FccFiling.ticker == ticker,
            )
        )
        latest = db.scalar(
            select(func.max(FccFiling.date_received)).where(
                FccFiling.tenant_id == tenant_id,
                FccFiling.ticker == ticker,
            )
        )
        summary["por_ticker"][ticker] = {
            "nuevas": created,
            "total": int(total or 0),
            "ultimo_documento": latest.date().isoformat() if isinstance(latest, datetime) else None,
        }
    return summary
