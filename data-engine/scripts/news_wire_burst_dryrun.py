"""Medicion de la regla de rafaga multilingüe (PR-E) sobre datos reales — SOLO LECTURA.

Contexto: NO-FAV A5 (3-dic-2026) pidio medir en prod los falsos positivos
de la regla «misma empresa + misma fuente + mismo minuto de publicacion»:
grupos que fusionaria cuyos titulares NO comparten ni un token distintivo
ni son la misma historia (traducciones reales de agencia se esperan; lo que
se busca son fusiones de historias DISTINTAS).

    python scripts/news_wire_burst_dryrun.py               # ultimos 30 dias
    python scripts/news_wire_burst_dryrun.py --days 90
    python scripts/news_wire_burst_dryrun.py --json out.json

Aplica EXACTAMENTE las guardas del codigo (_wire_burst_key): empresa
atribuida, date_source == "source" en ambos extremos, nunca carril macro,
fuentes SEC/manual/seed/test/dummy/placeholder excluidas (normalizado).

Por cada grupo (>=2 eventos con la misma clave) clasifica:

  MISMA-HISTORIA    alguna pareja comparte >=1 token distintivo (>=7 chars,
                    fuera del vocabulario financiero generico y de la
                    empresa) o titulares literales: evidencia de duplicado
                    real (mismo idioma reescrito).
  MULTILINGUE       ninguna pareja comparte token distintivo: o son
                    traducciones (el caso Jazz: correcto fusionar) o
                    historias distintas en rafaga (falso positivo). Se
                    muestran TODOS los titulares de muestra para juicio
                    humano — el script no distingue traduccion de historia
                    distinta sin traducir.

Nada se escribe en la base de datos.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from sqlalchemy import select  # noqa: E402

from app.models.entities import Company, NewsEvent  # noqa: E402
from app.services.news_headline_translation import original_headline  # noqa: E402
from app.services.news_story_cluster import (  # noqa: E402
    _company_tokens,
    _wire_burst_key,
    distinctive,
    exact_key,
    signature,
)

BATCH = 5000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30, help="ventana hacia atras (defecto 30)")
    parser.add_argument("--json", dest="json_path", help="volcado de grupos")
    parser.add_argument("--samples", type=int, default=20, help="grupos MULTILINGUE a mostrar")
    args = parser.parse_args()

    from app.core.database import SessionLocal

    cutoff = datetime.now(UTC) - timedelta(days=args.days)
    db = SessionLocal()
    try:
        companies = {c.id: c for c in db.execute(select(Company)).scalars().all()}
        groups: dict[tuple, list[NewsEvent]] = defaultdict(list)
        last_id = 0
        scanned = 0
        while True:
            stmt = (
                select(NewsEvent)
                .where(
                    NewsEvent.id > last_id,
                    NewsEvent.company_id.is_not(None),
                    NewsEvent.date >= cutoff,
                )
                .order_by(NewsEvent.id)
                .limit(BATCH)
            )
            rows = db.execute(stmt).scalars().all()
            if not rows:
                break
            scanned += len(rows)
            last_id = rows[-1].id
            for event in rows:
                company = companies.get(event.company_id)
                if company is None:
                    continue
                key = _wire_burst_key(event, company)
                if key is not None:
                    groups[key].append(event)
            if len(rows) < BATCH:
                break

        same_story = 0
        multilingual = 0
        multi_samples: list[dict] = []
        total_absorbed = 0
        for key, events in groups.items():
            if len(events) < 2:
                continue
            total_absorbed += len(events) - 1
            company = companies[key[0]]
            ctokens = _company_tokens(company.ticker, company)
            sigs = [signature(original_headline(e), ctokens) for e in events]
            keys = [exact_key(original_headline(e)) for e in events]
            shared = any(
                keys[i] == keys[j] or distinctive(sigs[i] & sigs[j])
                for i in range(len(events))
                for j in range(i + 1, len(events))
            )
            if shared:
                same_story += 1
            else:
                multilingual += 1
                if len(multi_samples) < args.samples:
                    multi_samples.append({
                        "company": company.ticker,
                        "source": key[1],
                        "minute": key[2].isoformat(),
                        "titles": [original_headline(e)[:120] for e in events],
                    })

        print(f"eventos escaneados (con empresa, {args.days}d): {scanned}")
        print(f"grupos que fusionaria la regla: {same_story + multilingual}")
        print(f"  MISMA-HISTORIA (token distintivo compartido o literal): {same_story}")
        print(f"  MULTILINGUE-O-FALSO-POSITIVO (0 tokens distintivos compartidos): {multilingual}")
        print(f"  filas que quedarian absorbidas como cobertura: {total_absorbed}")
        print()
        print("Muestras MULTILINGUE-O-FALSO-POSITIVO (juicio humano: traduccion = OK fusionar):")
        for sample in multi_samples:
            print(f"- {sample['company']} | {sample['source']} | {sample['minute']}")
            for title in sample["titles"]:
                print(f"    {title}")
        if args.json_path:
            Path(args.json_path).write_text(json.dumps({
                "scanned": scanned,
                "groups": same_story + multilingual,
                "same_story": same_story,
                "multilingual_or_fp": multilingual,
                "absorbed": total_absorbed,
                "samples": multi_samples,
            }, ensure_ascii=False, indent=2))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
