"""Diferencial de la regla de proximidad financiera para tickers-palabra.

Corpus de la PR #6788 (auditor reproducible): 20 titulares tipo mercado y 25
de basura (con numeros desnudos incluidos, NO-FAV A2). Evalua las reglas
ACTUALES del checkout y verifica las tasas fijadas en la PR:

  legit vinculados: 15/20  (los 5 que quedan fuera son misses de la ventana
                            de 3 palabras: ancla a distancia 4-6; ver abajo)
  basura vinculada:  0/25

Historico medido al escribir la PR: con las reglas de #6784 (sin ampliar),
6/20 legit y 0/25 basura.

Uso: python scripts/news_finance_words_differential.py (sale 1 si cambia).
"""

from __future__ import annotations

import sys
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from app.services.news_service import _ticker_evidence  # noqa: E402

# Misses documentados de la ventana de proximidad (ancla a distancia 4-6):
EXPECTED_LEGIT_MISS = {
    "SITE rises on strong quarter",
    "GOLF soars on record results",
    "SNOW sube tras unos resultados record",
    "TEAM beats rivals in cloud, stock rises",
    "JAZZ rises after drug approval lifts shares",
}

NAMES = {
    "SNOW": "Snowflake Inc.", "SHOP": "Shopify Inc.", "COST": "Costco Wholesale Corp",
    "SITE": "SiteOne Landscape Supply, Inc.", "HOME": "Home Group Inc",
    "TEAM": "Atlassian Corp", "ROCK": "Gibraltar Industries", "BILL": "BILL Holdings, Inc.",
    "ALTO": "Alto Ingredients, Inc.", "JAZZ": "Jazz Pharmaceuticals", "POOL": "Pool Corp",
    "POST": "Post Holdings", "TREE": "LendingTree", "WING": "Wingstop Inc",
    "FARM": "Farmer Bros", "MIND": "MIND Technology", "LINE": "Lineage Inc",
    "GOLF": "Acushnet Holdings", "LOAN": "Manhattan Bridge Capital", "UNIT": "Uniti Group",
    "BALL": "Ball Corporation",
}

LEGIT = [
    ("SNOW", "SNOW jumps after results"),
    ("SHOP", "SHOP up 8% premarket"),
    ("COST", "COST JUMPS 5% AS COMP SALES BEAT"),
    ("SITE", "SITE rises on strong quarter"),
    ("ROCK", "ROCK surges after profit beat"),
    ("POOL", "POOL falls as results disappoint"),
    ("POST", "POST gains in premarket"),
    ("TREE", "TREE drops after revenue miss"),
    ("WING", "WING rallies on earnings"),
    ("FARM", "FARM SLUMPS AS PROFITS FALL"),
    ("MIND", "MIND shares rally"),
    ("GOLF", "GOLF soars on record results"),
    ("LOAN", "LOAN plunges after guidance cut"),
    ("UNIT", "UNIT tumbles on downgrade"),
    ("LINE", "LINE slides premarket"),
    ("SNOW", "SNOW sube tras unos resultados record"),
    ("SHOP", "SHOP cae un 5% en bolsa"),
    ("BILL", "BILL Holdings reports earnings"),
    ("TEAM", "TEAM beats rivals in cloud, stock rises"),
    ("JAZZ", "JAZZ rises after drug approval lifts shares"),
]

JUNK = [
    ("SITE", "DISA URANIUM TO REPURPOSE LISBON VALLEY MILL SITE FOR FIRST NEW U.S. CONVENTIONAL URANIUM MILL"),
    ("SNOW", "HEAVY SNOW EXPECTED ACROSS THE MIDWEST THIS WEEKEND"),
    ("ALTO", "ALTO DESEMPLEO EN LA REGION DURANTE EL TERCER TRIMESTRE"),
    ("BILL", "BILL CLINTON SPEAKS AT THE CONVENTION TONIGHT"),
    ("HOME", "HOME PRICES FALL IN OCTOBER AS SALES SLOW"),
    ("SITE", "THE SITE COSTS RISE AT THE MINE"),
    ("TEAM", "TEAM BEATS RIVALS IN CHAMPIONSHIP FINAL"),
    ("JAZZ", "JAZZ FESTIVAL DRAWS RECORD CROWDS"),
    ("ROCK", "ROCK FALLS FROM CLIFF AND INJURES HIKER"),
    ("POOL", "POOL CLOSES EARLY AFTER CHEMICAL SCARE"),
    ("WING", "WING OF THE MUSEUM OPENS TO PUBLIC"),
    ("LINE", "LINE FORMS EARLY FOR CONCERT TICKETS"),
    ("GOLF", "GOLF TOURNAMENT POSTPONED BY RAIN"),
    ("FARM", "FARM SUBSIDIES RISE IN NEW BILL"),
    ("POST", "POST OFFICE WORKERS RALLY FOR WAGES"),
    ("TREE", "TREE FALLS ON POWER LINE DURING STORM"),
    ("MIND", "MIND YOUR MANNERS AT THE TABLE"),
    ("UNIT", "UNIT OF THE ARMY DEPLOYS OVERSEAS"),
    ("COST", "COST OF LIVING RISES AGAIN IN NOVEMBER"),
    ("SHOP", "SHOP LOCAL CAMPAIGN GAINS MOMENTUM"),
    ("TREE", "TREE FALLS ON 2 HOMES"),
    ("BALL", "BALL DROPS AT 12:00 DURING CEREMONY"),
    ("SNOW", "SNOW FALLS ACROSS 12 STATES"),
    ("COST", "COST OF 2 DAILY MEALS RISES"),
    ("HOME", "HOME SALES DROP 12 PERCENT IN A YEAR"),
]

def main() -> int:
    bad = 0
    linked = 0
    for ticker, headline in LEGIT:
        got = _ticker_evidence(ticker, NAMES[ticker], headline)
        if got:
            linked += 1
        expected = headline not in EXPECTED_LEGIT_MISS
        if got != expected:
            print(("FALLO legit" if expected else "FALLO legit (miss documentado ahora vincula)"),
                  ticker, "|", headline)
            bad += 1
    for ticker, headline in JUNK:
        if _ticker_evidence(ticker, NAMES[ticker], headline):
            print("FALLO basura vincula:", ticker, "|", headline)
            bad += 1
    print(f"legit vinculados: {linked}/{len(LEGIT)} (esperados {len(LEGIT) - len(EXPECTED_LEGIT_MISS)})")
    print(f"basura vinculada: 0/{len(JUNK)} esperado")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
