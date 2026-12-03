"""Rellena Company.isin desde instrument_references con una regla conservadora.

El 720 y el país por ISIN necesitan el ISIN de la seguridad. La tabla
``instrument_references`` (seed de FinanceDatabase) ya trae ISIN para casi
17.000 tickers, pero ``companies.isin`` solo se rellenaba con el mapa revisado
a mano. Este backfill usa esa fuente ya ingerida, sin llamadas de red.

Regla: solo se copia un ISIN cuando su prefijo de país coincide con el país de
la bolsa de cotización de la Company Y su dígito de control Luhn es válido
(la misma ``_valid_isin`` de app.services.identity_dry_run). Así se evita el
error típico de los ADR: BBVA cotiza en NYSE pero su fila de referencia trae
el ISIN español de la acción ordinaria; con la regla de país se descarta.
SAN (ADR) trae ISIN US y sí entra. Las bolsas desconocidas, los ISIN de
longitud distinta de 12 y los de checksum inválido se quedan fuera, con
motivo.

Uso (dry-run por defecto):

    python scripts/backfill_company_isin.py
    python scripts/backfill_company_isin.py --confirm
    python scripts/backfill_company_isin.py --tickers AAT,JPM --confirm

Salida: JSON con candidatos, rellenados y descartes. No inventa: sin ISIN de
referencia o con país discordante, la Company sigue sin ISIN.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import or_, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models import Company  # noqa: E402
from app.models.entities import InstrumentReference  # noqa: E402
from app.services.identity_dry_run import _valid_isin  # noqa: E402

# País de la bolsa de cotización. Las claves son los valores que hoy hay en
# companies.exchange (verificado en producción); una bolsa desconocida no
# habilita el backfill.
LISTING_COUNTRY: dict[str, str] = {
    "NEW YORK STOCK EXCHANGE, INC.": "US",
    "NASDAQ NMS - GLOBAL MARKET": "US",
    "NASDAQ": "US",
    "NYSE": "US",
    "NYSE MKT LLC": "US",
    "NYSE ARCA": "US",
    "BATS EXCHANGE": "US",
    "OTC PINK": "US",
    "OTC MARKETS": "US",
    "BME": "ES",
    "BOLSA DE MADRID": "ES",
    "TORONTO STOCK EXCHANGE": "CA",
    "CANADIAN NATIONAL STOCK EXCHANGE": "CA",
    "LSE": "GB",
    "EURONEXT AMSTERDAM": "NL",
    "NYSE EURONEXT - EURONEXT AMSTERDAM": "NL",
    "ASX - ALL MARKETS": "AU",
    "HONG KONG EXCHANGES AND CLEARING LTD": "HK",
    "SWISS EXCHANGE": "CH",
    "OMX NORDIC EXCHANGE COPENHAGEN A/S": "DK",
}


def listing_country(exchange: str | None) -> str | None:
    return LISTING_COUNTRY.get((exchange or "").strip().upper())


def isin_country(isin: str | None) -> str | None:
    value = (isin or "").strip().upper()
    if len(value) != 12 or not value[:2].isalpha():
        return None
    return value[:2]


def select_candidates(
    db,
    *,
    tickers: set[str] | None = None,
    limit: int | None = None,
) -> tuple[list[dict], list[dict]]:
    """Candidatos seguros y descartes con motivo. No escribe."""
    stmt = (
        select(Company, InstrumentReference)
        .join(InstrumentReference, InstrumentReference.ticker_normalized == Company.ticker)
        .where(or_(Company.isin.is_(None), Company.isin == ""))
        .order_by(Company.ticker)
    )
    if tickers:
        stmt = stmt.where(Company.ticker.in_(sorted(tickers)))
    if limit is not None:
        stmt = stmt.limit(max(limit, 0))

    candidates: list[dict] = []
    skipped: list[dict] = []
    for company, reference in db.execute(stmt).all():
        ticker = str(company.ticker or "").upper()
        country = listing_country(company.exchange)
        reference_isin = (reference.isin or "").strip().upper()
        if not country:
            skipped.append({"ticker": ticker, "reason": "bolsa sin país verificado"})
            continue
        if not reference_isin:
            skipped.append({"ticker": ticker, "reason": "referencia sin ISIN"})
            continue
        if not _valid_isin(reference_isin):
            skipped.append(
                {
                    "ticker": ticker,
                    "reason": "ISIN con dígito de control inválido",
                    "isin": reference_isin,
                }
            )
            continue
        if isin_country(reference_isin) != country:
            skipped.append(
                {
                    "ticker": ticker,
                    "reason": "el ISIN no corresponde al país de la bolsa (posible ADR/ordinaria)",
                    "exchange": company.exchange,
                    "isin": reference_isin,
                }
            )
            continue
        candidates.append(
            {
                "company_id": int(company.id),
                "ticker": ticker,
                "isin": reference_isin,
                "exchange": company.exchange,
                "country": country,
                "reference_name": reference.name,
            }
        )
    return candidates, skipped


def apply_candidates(db, candidates: list[dict]) -> int:
    """Escribe los ISIN candidatos; devuelve cuántas Companies cambiaron."""
    changed = 0
    for item in candidates:
        company = db.get(Company, item["company_id"])
        if company is None or (company.isin or "").strip():
            continue
        company.isin = item["isin"]
        changed += 1
    if changed:
        db.commit()
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true", help="Escribe los ISIN; sin esto solo lista")
    parser.add_argument("--tickers", default="", help="Lista separada por comas; vacío = todas")
    parser.add_argument("--limit", type=int, default=None, help="Máximo de Companies a revisar")
    args = parser.parse_args()

    tickers = {t.strip().upper() for t in args.tickers.split(",") if t.strip()} or None
    db = SessionLocal()
    try:
        candidates, skipped = select_candidates(db, tickers=tickers, limit=args.limit)
        changed = apply_candidates(db, candidates) if args.confirm else 0
        print(
            json.dumps(
                {
                    "dry_run": not args.confirm,
                    "candidates": len(candidates),
                    "filled": changed,
                    "skipped": skipped,
                    "items": candidates,
                },
                ensure_ascii=False,
                indent=1,
            )
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
