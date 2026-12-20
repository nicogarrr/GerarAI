"""Biblioteca (re-test 2cf76501): relevancia sin duplicados XBRL.

La sopa de conceptos XBRL repetía los términos como nombres de etiqueta,
el mismo fragmento reingerido salía fila a fila y un solo filing copaba
la primera página. Reglas generales, sin hardcode a un ticker.
"""

from app.services.universal_search_service import (
    SearchCandidate,
    _diversify_ranked,
    _lexical_score,
)


def _chunk(entity_id: int, text: str, document_id: int, title: str = "Filing") -> SearchCandidate:
    return SearchCandidate(
        key=f"document_chunk:{entity_id}",
        entity_type="document_chunk",
        entity_id=entity_id,
        title=title,
        text=text,
        metadata={"document_id": document_id},
    )


def test_lexical_no_casa_subcadenas_ni_camelcase_xbrl():
    # «bn» dentro de «abnormal» y «revenue» dentro del concepto
    # CamelCase no son menciones de la consulta.
    assert _lexical_score("bn", _chunk(1, "Abnormal items were disclosed.", 1)) == 0.0
    assert _lexical_score(
        "revenue",
        _chunk(2, "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax 100", 1),
    ) == 0.0
    # Palabra real y plural sí casan; el guión bajo de la métrica separa.
    assert _lexical_score("revenue", _chunk(3, "Revenues grew.", 1)) > 0
    assert _lexical_score(
        "capital", _chunk(4, "return_on_invested_capital 0.18", 1)) > 0


def test_sopa_xbrl_puntua_bajo_el_texto_narrativo():
    narrative = _chunk(
        1, "Revenue grew as revenue from subscriptions rose; revenue guidance "
        "was raised for the year.", 1)
    xbrl = _chunk(
        2, " ".join(
            f'<us-gaap:Revenues contextRef="c{i}" unitRef="usd" decimals="-6">'
            f"{100 + i}</us-gaap:Revenues>" for i in range(12)), 2,
        title="SEC XBRL instance - BN")
    assert _lexical_score("revenue", narrative) > _lexical_score("revenue", xbrl)
    # Penalizada, no excluida: si es la única evidencia sigue saliendo.
    assert _lexical_score("revenue", xbrl) > 0


def test_duplicados_exactos_una_sola_copia_y_diversidad_por_documento():
    ranked = [(1.0 - i * 0.01, _chunk(i, f"Capital allocation note {i}.", 7))
              for i in range(8)]
    # Copia reingerida del fragmento 0 en otro documento y otro documento
    # con un fragmento algo peor que los del filing dominante.
    ranked.append((0.90, _chunk(99, "Capital allocation note 0.", 8)))
    ranked.append((0.85, _chunk(100, "Capital allocation in the letter.", 9)))
    ranked.sort(key=lambda pair: pair[0], reverse=True)

    diversified = _diversify_ranked(ranked)
    ids = [item.entity_id for _, item in diversified]
    assert 99 not in ids  # duplicado exacto: solo la mejor copia
    assert len(ids) == 9  # el resto no se pierde: total/paginación honestos
    # La primera página mezcla documentos: el fragmento del otro
    # documento entra antes que el cuarto del filing dominante.
    assert ids.index(100) < ids.index(3)
    assert ids[:3] == [0, 1, 2]


def test_casi_duplicados_cabecera_truncado_y_cifras_una_sola_copia():
    base = (
        "Capital allocation remains disciplined as operating cash flow "
        "funds reinvestment in the portfolio while leverage stays below "
        "the target range through the cycle and liquidity is preserved "
        "for opportunistic acquisitions when pricing becomes attractive."
    )
    ranked = [
        (1.0, _chunk(1, base, 7)),
        # Misma evidencia con cabecera/pie de página de la reingesta.
        (0.99, _chunk(2, f"Page 42 Annual report {base} See notes.", 8)),
        # Copia truncada contenida en la completa.
        (0.98, _chunk(3, " ".join(base.split()[:30]), 9)),
        # Solo cambian las cifras (instancia XBRL actualizada).
        (0.97, _chunk(4, base.replace("disciplined", "disciplined 2026"), 10)),
        # Evidencia distinta sobre el mismo tema: se conserva.
        (0.96, _chunk(
            5,
            "Dividend policy targets a payout ratio linked to "
            "distributable earnings per share with annual growth "
            "funded by contracted cash flows from regulated assets.",
            11)),
        # Fragmentos cortos parecidos no se borran por casi-duplicado.
        (0.95, _chunk(6, "Capital allocation note.", 12)),
        (0.94, _chunk(7, "Capital allocation note today.", 13)),
    ]
    ids = [item.entity_id for _, item in _diversify_ranked(ranked)]
    assert ids == [1, 5, 6, 7]


def test_busqueda_preserva_dos_ejercicios_fiscales_en_paginas_distintas():
    from types import SimpleNamespace
    from typing import cast
    from unittest.mock import patch

    from sqlalchemy.orm import Session

    from app.services.universal_search_service import UniversalSearchService

    base = (
        "Revenue for fiscal year {year} was {value} when the company "
        "reported annual operating results and discussed how its established "
        "capital allocation policy supports long term investment decisions."
    )
    candidates = [
        _chunk(1, base.format(year=2025, value=100), 7),
        _chunk(2, base.format(year=2026, value=160), 8),
        _chunk(3, f"Page 32 {base.format(year=2026, value=160)} See notes.", 9),
    ]
    db = cast(Session, SimpleNamespace(info={"tenant_id": "test"}, bind=None))
    service = UniversalSearchService()
    with patch.object(service, "_candidates", return_value=candidates):
        first = service.search(db, "revenue", limit=1, include_vector=False)
        second = service.search(db, "revenue", limit=1, offset=1, include_vector=False)
    assert first["total"] == second["total"] == 2
    assert {first["results"][0]["entity_id"], second["results"][0]["entity_id"]} == {1, 2}


def test_nivel_entidad_y_lexico_antes_que_solo_semantico():
    """Diversificar no devuelve el ruido vectorial a la primera página:
    entidad (ticker exacto) > léxico > solo semántico, aunque el
    semántico traiga mejor puntuación de fusión."""
    semantico = _chunk(1, "Tema parecido sin el término buscado.", 1)
    lexico = _chunk(2, "ACME citada en el texto del sector.", 2)
    entidad = _chunk(3, "La compañía firma contratos.", 3)
    entidad.ticker = "ACME"
    tiers = {1: 0, 2: 1, 3: 2}
    ranked = [(0.99, semantico), (0.50, lexico), (0.10, entidad)]
    ids = [
        item.entity_id
        for _score, item in _diversify_ranked(
            ranked, tier_of=lambda item: tiers[item.entity_id],
        )
    ]
    assert ids == [3, 2, 1]
