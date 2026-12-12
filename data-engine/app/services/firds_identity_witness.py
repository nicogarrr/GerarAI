"""Testigo de identidad: mapas revisados contra ESMA FIRDS.

Contrasta ISIN/MIC/venue (y LEI/CFI cuando el mapa lo declara) de los
listados UE de ``cnmv_mapping`` (ES) y ``esef_issuer_mapping`` (NL/IE)
contra el snapshot FIRDS. Regla de veracidad: una discrepancia se marca
«en revisión» con su motivo en español y NO se corrige el mapa en
silencio; corregir una fila sigue siendo una revisión humana contra el
registro del regulador, como exige el contrato de ambos mapas.

Esto caza la métrica crítica nº 18 (alias europeo erróneo, ADR tomado
por ordinaria): ISIN ausente en FIRDS, sin venue activo, sin el venue
esperado, LEI distinto del declarado o CFI que no es de acción
ordinaria (p. ej. ED = depositary receipt, deuda o fondo).

Sin red ni scheduler aquí: recibe el snapshot ya descargado por
``connectors.esma_firds`` (trabajo de fondo, nunca petición de usuario)
y devuelve el informe. Cablearlo a un job y a una superficie visible es
el paso de activación, tras el flag del conector.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.services import cnmv_mapping, esef_issuer_mapping
from app.services.connectors.esma_firds import ATTRIBUTION, FirdsRecord, FirdsSnapshot

# MIC de los mercados regulados españoles (operating BMEX y segmentos de
# las cuatro bolsas). El alias .MC del mapa promete cotización en España,
# no una bolsa concreta: vale cualquiera de estos venues activo.
SPANISH_VENUE_MICS = frozenset({"BMEX", "XMAD", "XBAR", "XVAL", "XBIL"})


@dataclass(frozen=True)
class ExpectedListing:
    ticker: str
    isin: str
    lei: str | None  # None cuando el mapa no declara LEI (CNMV): no se exige
    expected_mics: frozenset[str]
    origen_mapa: str


def expected_listings() -> tuple[ExpectedListing, ...]:
    listings = [
        ExpectedListing(
            ticker=issuer.ticker,
            isin=issuer.isin,
            lei=None,
            expected_mics=SPANISH_VENUE_MICS,
            origen_mapa="cnmv_mapping",
        )
        for issuer in cnmv_mapping.REVIEWED_ISSUERS
    ]
    listings += [
        ExpectedListing(issuer.ticker, issuer.isin, issuer.lei, frozenset({"XAMS"}), "esef_issuer_mapping NL")
        for issuer in esef_issuer_mapping.REVIEWED_ISSUERS_NL
    ]
    listings += [
        # Euronext Dublin (XMSM; XDUB es el MIC histórico). La secundaria
        # de Londres no está en FIRDS (Reino Unido fuera de la UE).
        ExpectedListing(issuer.ticker, issuer.isin, issuer.lei, frozenset({"XMSM", "XDUB"}), "esef_issuer_mapping IE")
        for issuer in esef_issuer_mapping.REVIEWED_ISSUERS_IE
    ]
    return tuple(listings)


def apply_records(records: Iterable[FirdsRecord]) -> dict[tuple[str, str], FirdsRecord]:
    """Estado (ISIN, MIC) tras aplicar full y deltas en orden.

    new/modified sustituyen, terminated marca terminación (conserva el
    registro con su fecha) y cancelled retira el venue. Un delta sobre
    un venue que el full no traía se incorpora tal cual: el testigo no
    esconde registros por no haberlos visto en el snapshot.
    """
    state: dict[tuple[str, str], FirdsRecord] = {}
    for record in records:
        key = (record.isin, record.mic)
        if record.kind == "cancelled":
            state.pop(key, None)
        else:
            state[key] = record
    return state


def _is_active(record: FirdsRecord, as_of: str | None) -> bool:
    if record.kind == "terminated" and record.termination_date is None:
        return False
    if record.termination_date is None:
        return True
    return as_of is not None and record.termination_date >= as_of


def compare_listing(
    expected: ExpectedListing,
    records: Iterable[FirdsRecord],
    *,
    as_of: str | None,
) -> dict[str, Any]:
    """Un listado contra sus registros FIRDS; discrepancias, nunca arreglo."""
    mine = [r for r in records if r.isin == expected.isin]
    discrepancias: list[dict[str, str]] = []

    def flag(codigo: str, mensaje: str) -> None:
        discrepancias.append({"codigo": codigo, "mensaje": mensaje})

    active = [r for r in mine if _is_active(r, as_of)]
    active_mics = sorted({r.mic for r in active})
    leis = sorted({r.lei for r in mine if r.lei})
    cfis = sorted({r.cfi for r in mine if r.cfi})

    if not mine:
        flag(
            "isin_ausente_en_firds",
            f"FIRDS no trae ningún registro para el ISIN {expected.isin} de {expected.ticker}: "
            "o dejó de cotizar en la UE o el ISIN del mapa es erróneo.",
        )
    elif not active:
        flag(
            "sin_venue_activo",
            f"FIRDS solo trae venues terminados para {expected.ticker} ({expected.isin}): "
            "el listado ya no está activo en ningún venue UE.",
        )
    elif not expected.expected_mics.intersection(active_mics):
        flag(
            "venue_esperado_ausente",
            f"{expected.ticker} ({expected.isin}) no cotiza activamente en el venue esperado "
            f"({', '.join(sorted(expected.expected_mics))}); venues activos en FIRDS: "
            f"{', '.join(active_mics)}.",
        )

    if len(leis) > 1:
        flag(
            "lei_multiple",
            f"FIRDS atribuye varios LEI al ISIN {expected.isin}: {', '.join(leis)}.",
        )
    if expected.lei is not None and mine:
        if not leis:
            flag(
                "lei_ausente_en_firds",
                f"FIRDS no declara LEI para {expected.isin} y el mapa espera {expected.lei}.",
            )
        elif leis != [expected.lei]:
            flag(
                "lei_distinto",
                f"El LEI de FIRDS para {expected.isin} ({', '.join(leis)}) no coincide con el "
                f"declarado en el mapa ({expected.lei}).",
            )

    for cfi in cfis:
        if not cfi.startswith("E"):
            flag(
                "cfi_no_es_accion",
                f"El CFI de FIRDS para {expected.isin} es {cfi}, no de acción: puede ser deuda, "
                "fondo u otra clase distinta de la ordinaria esperada.",
            )
        elif cfi[1] == "D":
            flag(
                "cfi_depositary_receipt",
                f"El CFI de FIRDS para {expected.isin} es {cfi} (depositary receipt): "
                "posible ADR/DR tomado por acción ordinaria.",
            )

    return {
        "ticker": expected.ticker,
        "isin": expected.isin,
        "origen_mapa": expected.origen_mapa,
        "estado": "en_revision" if discrepancias else "ok",
        "discrepancias": discrepancias,
        "venues_activos": active_mics,
        "lei_firds": leis,
        "cfi_firds": cfis,
    }


def witness_report(
    snapshot: FirdsSnapshot,
    listings: Iterable[ExpectedListing] | None = None,
) -> dict[str, Any]:
    """Informe completo del testigo; el mapa no se toca, solo se marca."""
    expected = tuple(listings) if listings is not None else expected_listings()
    state = apply_records(snapshot.records)
    current = list(state.values())
    entries = [compare_listing(item, current, as_of=snapshot.as_of) for item in expected]
    en_revision = [e for e in entries if e["estado"] == "en_revision"]
    return {
        "fuente": "ESMA FIRDS",
        "atribucion": ATTRIBUTION,
        "as_of": snapshot.as_of,
        "ficheros": list(snapshot.files),
        "total": len(entries),
        "ok": len(entries) - len(en_revision),
        "en_revision": len(en_revision),
        "listados": entries,
    }
