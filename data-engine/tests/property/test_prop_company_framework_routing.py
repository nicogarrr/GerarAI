"""Propiedad (#6782): el rutado de marcos NUNCA manda un semiconductor a software_ai.

El bug: NVDA (industria «Semiconductors», tag «ai») caia en el marco
software_ai y «Datos que faltan» pedia metricas SaaS (arpu, arr, cloud_cost)
que no aplican a un fabricante. El fix ruta industria semiconductor a
generic_fcf antes de mirar company_type/tags.

SOLO rutado: la propiedad no toca ni fija el contenido de FRAMEWORKS (kpis,
drivers, modulos), que es decision editorial. Lo que se exige:

1. Cualquier empresa cuya industria contiene «semiconductor» (cualquier
   capitalizacion, con decoraciones) y sin senales de rutado previas
   (ticker explicito, biotech/bank/insur/reit en tipo o industria...)
   resuelve a generic_fcf, NUNCA a software_ai, aunque lleve tag «ai» o
   company_type «software_ai» (la trampa NVDA).
2. El rutado nunca devuelve None ni una clave fuera de FRAMEWORKS para
   combinaciones arbitrarias de tipo/industria/tags.

Mutante que la rompe: borrar la regla `if "semiconductor" in industry` (el
bug original): con tag «ai» o tipo software_ai la propiedad 1 cae.
"""
from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.models import Company
from app.services.company_framework import FRAMEWORKS, resolve_company_framework

# Palabras que rutan ANTES que la regla de semiconductor en industry y que
# por tanto no puede tener la industria generada en la propiedad 1.
_EARLIER_INDUSTRY = (
    "insur", "broker", "reit", "telecom", "cable", "fitness", "gym", "leisure",
    "streaming", "subscription", "ecommerce", "e-commerce", "retail",
    "marketplace", "social", "advertising", "asset management", "bank",
)
_EXPLICIT_TICKERS = {
    "ASTS", "RKLB", "META", "PYPL", "UBER", "HIMS", "IBRX", "NAUT", "RXRX",
    "ABCL", "NFLX", "NBIS", "IREN", "BN", "BABA", "KKR", "CCJ", "FRPH",
}

semi_core = st.sampled_from(["semiconductor", "Semiconductor", "SEMICONDUCTOR", "Semiconductors", "SEMICONDUCTORS"])
semi_noise = st.from_regex(r"[a-z ]{0,12}", fullmatch=True).filter(
    lambda s: not any(word in s for word in _EARLIER_INDUSTRY)
)
semi_industry = st.builds(lambda pre, core, post: (pre + core + post).strip(), semi_noise, semi_core, semi_noise)

innocuous_ticker = st.from_regex(r"[A-Z]{3,5}", fullmatch=True).filter(lambda t: t not in _EXPLICIT_TICKERS)


def _company(ticker: str, industry: str, company_type: str, tags: list[str]) -> Company:
    return Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        sector="Technology", industry=industry, company_type=company_type,
        valuation_model="standard_dcf", special_sources=[], special_risks=[], factor_tags=tags,
    )


@given(
    ticker=innocuous_ticker,
    industry=semi_industry,
    company_type=st.sampled_from(["technology", "software_ai", "standard", ""]),
    tags=st.lists(st.sampled_from(["ai", "cloud", "growth", "semiconductor"]), max_size=3, unique=True),
)
def test_semiconductor_industry_never_routes_to_software_ai(ticker, industry, company_type, tags):
    framework = resolve_company_framework(_company(ticker, industry, company_type, tags))
    assert framework.key == "generic_fcf", (
        f"{ticker} industria={industry!r} tipo={company_type!r} tags={tags} -> {framework.key}"
    )


@given(
    ticker=innocuous_ticker,
    industry=st.from_regex(r"[a-z ]{0,30}", fullmatch=True),
    company_type=st.from_regex(r"[a-z_ ]{0,20}", fullmatch=True),
    tags=st.lists(st.from_regex(r"[a-z_]{1,12}", fullmatch=True), max_size=4, unique=True),
)
def test_routing_always_returns_a_known_framework(ticker, industry, company_type, tags):
    framework = resolve_company_framework(_company(ticker, industry, company_type, tags))
    assert framework is not None
    assert framework.key in FRAMEWORKS
