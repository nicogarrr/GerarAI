"""Re-evaluacion de vinculos legacy de noticias (carriles gdelt/rss) — DRY-RUN.

SOLO LECTURA en modo por defecto. Contexto: QA movil prod 3-dic-2026 —
filas vinculadas a empresas por el ticker del feed sin que el texto la citara
(27/30 bajo BRK.B, SITE por la palabra «site»). Las reglas nuevas
(#6778, #6784, #6788) exigen cita explicita de la empresa en el texto para
carriles no autoritativos. Este script mide cuantas filas YA persistidas
dejarian de citar bajo esas reglas.

    python scripts/news_legacy_relink_dryrun.py                 # dry-run completo
    python scripts/news_legacy_relink_dryrun.py --ticker META   # un solo carril
    python scripts/news_legacy_relink_dryrun.py --json out.json # volcado por carril

REQUISITO: ejecutar con el codigo de main que YA incluya #6778, #6784,
#6788 y la PR de marcas con punto (Amazon.com -> Amazon). Con codigo
anterior el recuento sale inflado o desviado. Compruébalo con:

    python -c "from app.services.news_service import _COMMON_WORD_TICKERS; print(len(_COMMON_WORD_TICKERS))"
    # debe imprimir 70

Tres cubos por fila (criterio conservador: retirar legitimos es peor que no
limpiar):

  STAY    el titular cita a la empresa con las reglas nuevas
          (company_mentioned sobre title).
  REVIEW  el titular no cita pero el resumen (sin el prefijo de ticker que
          la ingesta antepone) si: probable cita en el cuerpo original, que
          no se persiste. NO se desvinculan sin revision.
  UNLINK  ni titular ni resumen citan: candidata a company_id=NULL.

NUNCA se borra la fila: la reparacion (NO incluida aqui, pendiente de
decision del owner tras el dry-run) es poner company_id=NULL via codigo;
la noticia permanece en el corpus.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from sqlalchemy import select  # noqa: E402

from app.models.entities import Company, NewsEvent  # noqa: E402
from app.services.news_service import _ticker_evidence_level  # noqa: E402
from app.services.ticker_news_lane import company_mentioned  # noqa: E402

NON_TRUSTED_CONNECTORS = ("gdelt", "rss")
BATCH = 2000


def _strip_ticker_prefix(ticker: str, text: str) -> str:
    """Quita el «TICKER » que la ingesta antepone al texto como contexto."""
    return re.sub(rf"^\s*{re.escape(ticker)}\b", "", text or "", count=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticker", help="solo este carril")
    parser.add_argument("--json", dest="json_path", help="volcado por carril")
    parser.add_argument("--samples", type=int, default=5, help="muestras UNLINK por carril")
    args = parser.parse_args()

    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        counts: dict[str, dict[str, int]] = defaultdict(lambda: {"stay": 0, "review": 0, "unlink": 0})
        samples: dict[str, list[dict]] = defaultdict(list)
        last_id = 0
        total = 0
        while True:
            stmt = (
                select(NewsEvent.id, NewsEvent.title, NewsEvent.summary, NewsEvent.company_id)
                .where(
                    NewsEvent.id > last_id,
                    NewsEvent.company_id.is_not(None),
                    NewsEvent.metadata_["connector"].astext.in_(NON_TRUSTED_CONNECTORS),
                )
                .order_by(NewsEvent.id)
                .limit(BATCH)
            )
            rows = db.execute(stmt).all()
            if not rows:
                break
            company_ids = {r.company_id for r in rows}
            companies = {
                c.id: c
                for c in db.execute(
                    select(Company).where(Company.id.in_(company_ids))
                ).scalars()
            }
            for rid, title, summary, cid in rows:
                company = companies.get(cid)
                if company is None:
                    continue
                ticker = company.ticker or "?"
                if args.ticker and ticker != args.ticker:
                    continue
                total += 1
                if company_mentioned(company, title or "", _ticker_evidence_level):
                    counts[ticker]["stay"] += 1
                elif company_mentioned(
                    company, _strip_ticker_prefix(ticker, summary or ""), _ticker_evidence_level
                ):
                    counts[ticker]["review"] += 1
                else:
                    counts[ticker]["unlink"] += 1
                    if len(samples[ticker]) < args.samples:
                        samples[ticker].append({"id": rid, "title": (title or "")[:120]})
            last_id = rows[-1].id

        print(f"filas evaluadas: {total}")
        print(f"{'ticker':<10} {'STAY':>8} {'REVIEW':>8} {'UNLINK':>8} {'%unlink':>8}")
        for ticker in sorted(counts, key=lambda t: -counts[t]["unlink"]):
            c = counts[ticker]
            n = c["stay"] + c["review"] + c["unlink"]
            pct = 100 * c["unlink"] / n if n else 0
            print(f"{ticker:<10} {c['stay']:>8} {c['review']:>8} {c['unlink']:>8} {pct:>7.0f}%")
            for s in samples.get(ticker, []):
                print(f"    unlink #{s['id']}: {s['title']}")

        if args.json_path:
            Path(args.json_path).write_text(
                json.dumps({"counts": counts, "samples": samples}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
