"""Predecesores de CIK DECLARADOS: ticker -> CIK historico que conserva los 10-K.

Tras una reorganizacion (holding nueva) el SEC reasigna el ticker a un CIK sin
10-K y los informes siguen bajo el CIK antiguo. Este mapa es explicito y
verificado a mano contra data.sec.gov; no se infiere por nombre ni se usa fuera
de la lectura del 10-K. Cada entrada lleva fuente y fecha de verificacion.
Ampliarlo exige comprobar en el SEC que el CIK nuevo no tiene 10-K y que el
antiguo si, y el cambio de companies.cik en la base sigue siendo decision del
propietario.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CikPredecessor:
    cik: str
    name: str
    source_url: str
    verified_on: str
    note: str


PREDECESSOR_CIKS: dict[str, CikPredecessor] = {
    "XOM": CikPredecessor(
        cik="0000034088",
        name="EXXON MOBIL CORP",
        source_url="https://data.sec.gov/submissions/CIK0000034088.json",
        verified_on="2026-12-07",
        note="El ticker XOM apunta a 0002115436 (ExxonMobil Holdings Corp, sin 10-K); "
        "el ultimo 10-K (2026-02-18, 0000034088-26-000045) esta bajo 0000034088.",
    ),
}


def predecessor_cik(ticker: str) -> CikPredecessor | None:
    return PREDECESSOR_CIKS.get((ticker or "").strip().upper())
