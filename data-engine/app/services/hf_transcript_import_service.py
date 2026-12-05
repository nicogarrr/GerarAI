"""Importa transcripciones de llamadas de resultados desde un snapshot de terceros.

Fuente: dataset publico de Hugging Face ``kurry/sp500_earnings_transcripts``
(tarjeta: licencia MIT; ~685 emisores del S&P 500; ultima actualizacion
2025-05-21). Es un snapshot de terceros, NO una fuente primaria ni al dia, y la
licencia del texto original de las llamadas NO esta verificada: cada Document
lo deja anotado en ``metadata_``. Bajo demanda por ticker, idempotente por
(empresa, titulo), con ritmo suave (una peticion por segundo) y sin clave.
Un ticker fuera del dataset devuelve ``n/d`` con motivo; nada se inventa.

Coste de red: una pagina real de AAPL (100 llamadas de ~50 KB) pesa ~7,5 MB y una
peticion puede llegar a ~50 MB; hasta MAX_PAGES paginas por ticker. Solo bajo demanda.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Document, DocumentChunk, Transcript
from app.services.company_resolver import resolve_company

DATASET = "kurry/sp500_earnings_transcripts"
SOURCE_TYPE = "hf_kurry_snapshot"
FILTER_URL = "https://datasets-server.huggingface.co/filter"
DATASET_URL = "https://huggingface.co/datasets/kurry/sp500_earnings_transcripts"
SNAPSHOT_LAST_MODIFIED = "2025-05-21"
PAGE_LENGTH = 100
MAX_PAGES = 5
CHUNK_SIZE = 3500
LABEL = (
    "Snapshot de terceros hasta 2025-05, no fuente primaria. "
    "Licencia MIT declarada por el dataset; la del texto original no esta verificada."
)
_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def _page_url(symbol: str, offset: int) -> str:
    params = {
        "dataset": DATASET,
        "config": "default",
        "split": "train",
        "where": f"\"symbol\"='{symbol}'",
        "orderby": '"date" DESC',
        "offset": offset,
        "length": PAGE_LENGTH,
    }
    return f"{FILTER_URL}?{urlencode(params)}"


def fetch_rows(
    symbol: str,
    *,
    client: httpx.Client,
    sleep: Callable[[float], None] = time.sleep,
) -> list[tuple[str, dict[str, Any]]]:
    """(url_de_origen, fila) por llamada, mas recientes primero. Sin clave, 1 req/s."""
    rows: list[tuple[str, dict[str, Any]]] = []
    for page in range(MAX_PAGES):
        url = _page_url(symbol, page * PAGE_LENGTH)
        response = client.get(url, timeout=30)
        response.raise_for_status()
        payload = response.json()
        batch = payload.get("rows") or []
        rows.extend((url, item["row"]) for item in batch if isinstance(item.get("row"), dict))
        total = payload.get("num_rows_total") or 0
        if len(rows) >= total or not batch:
            break
        sleep(1.0)
    return rows


def _call_datetime(raw: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(raw)).replace(tzinfo=UTC)
    except ValueError:
        return None


class HfTranscriptImportService:
    def __init__(
        self,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client or httpx.Client()
        self.sleep = sleep

    def import_ticker(self, db: Session, ticker: str) -> dict[str, Any]:
        symbol = str(ticker or "").strip().upper()
        if not _TICKER_RE.match(symbol):
            raise ValueError(f"Invalid ticker: {ticker!r}")
        company = resolve_company(db, symbol)
        if company is None:
            raise ValueError(f"Unknown ticker: {ticker}")

        rows = fetch_rows(company.ticker.upper(), client=self.client, sleep=self.sleep)
        if not rows:
            return {
                "ticker": company.ticker,
                "status": "n/d",
                "reason": "Ticker fuera del dataset (S&P 500, snapshot hasta 2025-05).",
                "imported": 0,
                "already_imported": 0,
                "skipped_empty": 0,
                "label": LABEL,
            }

        # El dataset llega de mas reciente a mas antigua; se inserta en orden
        # CRONOLOGICO ascendente para que la llamada mas reciente reciba el id y el
        # created_at mas altos (los lectores de "ultima transcripcion" ordenan por ellos).
        rows = sorted(rows, key=lambda item: str(item[1].get("date") or ""))
        imported = already = empty = 0
        for origin_url, row in rows:
            text = str(row.get("content") or "").strip()
            call_at = _call_datetime(row.get("date"))
            year, quarter = row.get("year"), row.get("quarter")
            if not text or call_at is None or not year or not quarter:
                empty += 1  # sin texto, fecha o periodo no se guarda: origen y fecha son obligatorios
                continue
            title = f"{company.ticker} earnings call {call_at.date().isoformat()}"
            prior = db.scalar(
                select(Document.id).where(
                    Document.company_id == company.id,
                    Document.source_type == SOURCE_TYPE,
                    Document.title == title,
                    *tenant_filters(db, Document),
                ).limit(1)
            )
            if prior is not None:
                already += 1
                continue
            document = Document(
                company_id=company.id,
                title=title,
                source_type=SOURCE_TYPE,
                source_url=origin_url,
                checksum=hashlib.sha256(text.encode()).hexdigest(),
                published_at=call_at,
                metadata_={
                    "source_app": "huggingface_datasets_server",
                    "dataset": DATASET,
                    "dataset_url": DATASET_URL,
                    "snapshot_last_modified": SNAPSHOT_LAST_MODIFIED,
                    "call_date": call_at.date().isoformat(),
                    "fiscal_year": int(year),
                    "fiscal_quarter": int(quarter),
                    "license_declared": "MIT (tarjeta del dataset)",
                    "license_of_original_text_verified": False,
                    "primary_source": False,
                    "label": LABEL,
                },
            )
            db.add(document)
            db.flush()
            for index in range(0, len(text), CHUNK_SIZE):
                chunk = text[index : index + CHUNK_SIZE]
                db.add(
                    DocumentChunk(
                        document_id=document.id,
                        chunk_index=index // CHUNK_SIZE,
                        text=chunk,
                        token_count=max(1, len(chunk) // 4),
                        metadata_={"ticker": company.ticker, "source_type": SOURCE_TYPE},
                    )
                )
            db.add(
                Transcript(
                    company_id=company.id,
                    title=title,
                    period=f"{int(year)}Q{int(quarter)}",
                    source_id=document.id,
                    transcript_text=text,
                )
            )
            imported += 1
        db.commit()
        return {
            "ticker": company.ticker,
            "status": "ok" if (imported or already) else "n/d",
            "imported": imported,
            "already_imported": already,
            "skipped_empty": empty,
            "label": LABEL,
        }
