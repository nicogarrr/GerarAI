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
