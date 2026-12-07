"""Cobertura de proxy_pay_facts sobre el universo con CIK. SOLO LECTURA, accion MANUAL.

Nunca se engancha a workers ni a cron, no escribe en base de datos ni en disco
(solo imprime el informe JSON). Lee, por empresa, el ``submissions`` de la SEC y
el DEF 14A mas reciente (2 peticiones), con el pacer compartido de la SEC MAS un
suelo propio de ``MIN_INTERVAL`` s entre peticiones (<= 5 peticiones/s en total).
User-Agent: el declarado en ``settings.sec_user_agent`` (con contacto).

    python scripts/proxy_pay_coverage_dryrun.py --tenant-id 2 --limit 100 --offset 0

El informe separa los huecos por motivo: ``sin_def14a`` (p. ej. emisores de 20-F/ESEF),
``sin_etiquetas_ecd``, ``sin_hechos_validos``, ``error:<Tipo>``; cuenta los hechos
descartados por motivo y las monedas vistas. ``def14a_antiguo`` marca un DEF 14A de
mas de ``MAX_AGE_DAYS`` (400, DECLARADO) dias; se parsea igualmente y se cuenta aparte.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.proxy_pay_facts import parse_proxy_pay  # noqa: E402

MIN_INTERVAL = 0.2  # s entre peticiones: <= 5/s
MAX_AGE_DAYS = 400  # DECLARADO, no medido
SUBMISSIONS = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"


def latest_def14a(submissions: dict, cik: str) -> tuple[str, str] | None:
    """(url, fecha de presentacion) del DEF 14A mas reciente en ``recent``, o None."""
    recent = (submissions.get("filings") or {}).get("recent") or {}
    rows = zip(
        recent.get("form") or [],
        recent.get("accessionNumber") or [],
        recent.get("primaryDocument") or [],
        recent.get("filingDate") or [],
        strict=False,
    )
    best: tuple[str, str] | None = None
    for form, acc, doc, filed in rows:
        if form == "DEF 14A" and doc and filed and (best is None or filed > best[1]):
            best = (ARCHIVE.format(cik=int(cik), acc=str(acc).replace("-", ""), doc=doc), filed)
    return best


def run(
    companies: list[tuple[str, str]],
    *,
    fetch_json: Callable[[str], dict],
    fetch_text: Callable[[str], str],
    today: date,
) -> dict:
    """``companies``: (ticker, cik). Devuelve el informe. Un emisor roto no corta el informe."""
    gaps: dict[str, list[str]] = {}
    discarded: dict[str, int] = {}
    currencies: dict[str, int] = {}
    with_ceo = old = 0
    by_ticker: dict[str, dict] = {}

    def gap(reason: str, ticker: str) -> None:
        gaps.setdefault(reason, []).append(ticker)
        by_ticker[ticker] = {"gap": reason}

    for ticker, cik in companies:
        try:
            found = latest_def14a(fetch_json(SUBMISSIONS.format(cik=str(int(cik)).zfill(10))), cik)
            if found is None:
                gap("sin_def14a", ticker)
                continue
            url, filed = found
            age = (today - date.fromisoformat(filed)).days
            res = parse_proxy_pay(fetch_text(url), source_url=url)
        except Exception as exc:  # noqa: BLE001
            gap(f"error:{type(exc).__name__}", ticker)
            continue
        for reason, n in res.discarded.items():
            discarded[reason] = discarded.get(reason, 0) + n
        for cur in {f.currency for f in res.facts}:
            currencies[cur] = currencies.get(cur, 0) + 1
        if res.gap:
            gap(res.gap, ticker)
            continue
        ceo = [f for f in res.facts if f.metric == "ceo_total"]
        if not ceo:
            gap("sin_ceo_total", ticker)
            continue
        with_ceo += 1
        is_old = age > MAX_AGE_DAYS
        old += is_old
        by_ticker[ticker] = {
            "filed": filed,
            "def14a_antiguo": is_old,
            "ceo_years": len({f.period_end for f in ceo}),
            "latest_period_end": max(f.period_end for f in ceo).isoformat(),
        }
    return {
        "ok": True,
        "dry_run": True,
        "examined": len(companies),
        "with_ceo_total": with_ceo,
        "def14a_antiguo": old,
        "gaps": {k: {"n": len(v), "tickers": v} for k, v in sorted(gaps.items())},
        "discarded_facts": discarded,
        "currencies": currencies,
        "by_ticker": by_ticker,
    }


def _make_fetchers() -> tuple[Callable[[str], dict], Callable[[str], str]]:
    from app.services import class_filer_eps_service as http
    from app.services.connectors import sec_pacing

    last = [0.0]

    def floor() -> None:
        wait = MIN_INTERVAL - (time.monotonic() - last[0])
        if wait > 0:
            time.sleep(wait)
        last[0] = time.monotonic()

    def fetch_json(url: str) -> dict:
        floor()
        sec_pacing.pacer.wait_sync()
        return http._fetch_json(url)

    def fetch_text(url: str) -> str:
        floor()
        sec_pacing.pacer.wait_sync()
        return http._fetch_bytes(url).decode("utf-8", "ignore")

    return fetch_json, fetch_text


def main() -> int:
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models import Company, Tenant

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    with SessionLocal() as db:
        if db.get(Tenant, args.tenant_id) is None:
            print(json.dumps({"ok": False, "error": "tenant no encontrado"}))
            return 1
        db.info["tenant_id"] = args.tenant_id
        rows = db.execute(
            select(Company.ticker, Company.cik)
            .where(Company.cik.is_not(None), Company.cik != "")
            .order_by(Company.ticker)
            .limit(args.limit)
            .offset(args.offset)
        ).all()
        db.rollback()
    fetch_json, fetch_text = _make_fetchers()
    report = run(
        [(t, c.strip()) for t, c in rows], fetch_json=fetch_json, fetch_text=fetch_text, today=date.today()
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
