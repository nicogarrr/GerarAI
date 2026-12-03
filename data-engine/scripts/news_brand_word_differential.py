"""Diferencial de la palabra-marca unica como cita (company_mentioned).

Corpus de la correccion de la PR #6793 (NO-FAV A2, auditor 3-dic-2026):
la primera version aceptaba cualquier palabra distintiva del nombre legal y
la sonda del auditor midio 11 falsos de 15 titulares genericos. La regla
corregida acepta solo el PRIMER token distintivo del nombre y solo si no es
palabra frecuente del ingles (FREQUENT_ENGLISH_WORDS) o excepcion de marca
sin otro significado (_BRAND_NAME_WORDS).

  legit vinculados: N/N (marca unipalabra de empresa real del catalogo)
  basura vinculada: 0/M (titulares genericos con nombres reales del
                     catalogo: American/General/First/United/Global/
                     Energy/Target/Morgan/Chase/Stores/Wholesale/Walt...)

«Apple pie recipe» y «Snowflake patterns on windows» vinculan: trade-off
aceptado por main/auditor (3-dic-2026), fijado aqui para que no desaparezca
sin querer ni se «arregle» cerrando la via de AAPL/SNOW.

Uso: python scripts/news_brand_word_differential.py (sale 1 si cambia).
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from app.services.news_service import _ticker_evidence  # noqa: E402
from app.services.ticker_news_lane import company_mentioned  # noqa: E402

# Marca unipalabra legitima (debe vincular): empresas reales cuyo primer
# token distintivo no es palabra comun o es excepcion de marca.
LEGIT = [
    ("TSLA", "Tesla Inc", "Tesla deliveries fall short"),
    ("NVDA", "NVIDIA Corporation", "Nvidia unveils new chip"),
    ("AMZN", "Amazon.com Inc", "Amazon orders 120 more Blue Origin launches"),
    ("AAPL", "Apple Inc", "Apple unveils a new laptop"),
    ("MSFT", "Microsoft Corporation", "Microsoft unveils new Copilot features"),
    ("NFLX", "Netflix, Inc.", "Netflix raises subscription prices"),
    ("BRK.B", "Berkshire Hathaway Inc.", "Berkshire buys back stock"),
    ("WMT", "Walmart Inc.", "Walmart opens new fulfillment center"),
    ("SNOW", "Snowflake Inc.", "Snowflake announces new data cloud features"),
    ("SPOT", "Spotify Technology S.A.", "Spotify expands podcast lineup"),
    ("CRM", "Salesforce, Inc.", "Salesforce unveils agent platform"),
    ("UBER", "Uber Technologies, Inc.", "Uber expands shuttle service"),
    ("VZ", "Verizon Communications Inc.", "Verizon outage hits users"),
    # Trade-off aceptado (fijado a proposito):
    ("AAPL", "Apple Inc", "Apple pie recipe"),
    ("SNOW", "Snowflake Inc.", "Snowflake patterns on windows"),
]

# Titulares genericos que NO deben vincular (sonda del auditor + variantes
# con nombres reales del catalogo). Ninguno cita a la empresa: la palabra
# comun del nombre esta usada en su sentido corriente.
JUNK = [
    ("AAL", "American Airlines Group Inc.", "American voters head to polls on Tuesday"),
    ("GM", "General Motors Company", "General strike hits ports"),
    ("FSLR", "First Solar, Inc.", "First quarter growth slows in Europe"),
    ("UAL", "United Airlines Holdings, Inc.", "United Nations warns on climate"),
    ("GPN", "Global Payments Inc.", "Global markets mixed as traders await data"),
    ("NEE", "NextEra Energy, Inc.", "Energy prices rise in Europe"),
    ("ET", "Energy Transfer LP", "Energy prices rise in Europe"),
    ("TGT", "Target Corporation", "Target date funds gain popularity"),
    ("MS", "Morgan Stanley", "Morgan Freeman narrates new film"),
    ("JPM", "JPMorgan Chase & Co.", "Chase the dream: a travel guide"),
    ("ROST", "Ross Stores, Inc.", "Stores close across the high street"),
    ("COST", "Costco Wholesale Corporation", "Wholesale prices drop"),
    ("DIS", "The Walt Disney Company", "Walt Whitman reading tonight"),
    ("F", "Ford Motor Company", "Ford unveils a new truck"),  # apellido: no exceptuado
    ("DAL", "Delta Air Lines, Inc.", "Delta variant spreads across regions"),
    ("ZM", "Zoom Communications, Inc.", "Zoom in on the photo for details"),
    ("ORCL", "Oracle Corporation", "Oracle of Delphi attracts tourists"),
    ("NKE", "NIKE, Inc.", "Nike was the goddess of victory"),
    ("MAR", "Marriott International, Inc.", "Marriott family history explored in new book"),
    ("HLT", "Hilton Worldwide Holdings Inc.", "Hilton heiress attends gala"),
    ("ADBE", "Adobe Inc.", "Adobe homes stay cool in the desert"),
    ("INTC", "Intel Corporation", "Intel gathered by agencies points to risks"),
    ("LUV", "Southwest Airlines Co.", "Southwest winds bring warm air"),
    ("BKNG", "Booking Holdings Inc.", "Booking early saves money on hotels"),
    ("CCL", "Carnival Corporation", "Carnival season draws crowds to Brazil"),
]


def main() -> int:
    legit_ok = 0
    for ticker, name, title in LEGIT:
        company = SimpleNamespace(ticker=ticker, name=name)
        if company_mentioned(company, title, _ticker_evidence):
            legit_ok += 1
        else:
            print(f"LEGIT NO VINCULADO: {ticker} | {title}")
    junk_ok = 0
    for ticker, name, title in JUNK:
        company = SimpleNamespace(ticker=ticker, name=name)
        if not company_mentioned(company, title, _ticker_evidence):
            junk_ok += 1
        else:
            print(f"BASURA VINCULADA: {ticker} | {title}")
    print(f"legit vinculados: {legit_ok}/{len(LEGIT)} (esperados {len(LEGIT)})")
    print(f"basura vinculada: {len(JUNK) - junk_ok}/{len(JUNK)} esperado 0")
    return 0 if legit_ok == len(LEGIT) and junk_ok == len(JUNK) else 1


if __name__ == "__main__":
    raise SystemExit(main())
