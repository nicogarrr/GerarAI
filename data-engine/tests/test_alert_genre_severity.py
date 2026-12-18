"""Género editorial y evidencia: la severidad no se infla sin hecho.

Auditoría 2026-12-16 (sesión real, alertas 4,5/10): 63 eventos
críticos/altos y 2.201 hechos abiertos; artículos de opinión o listas
clasificados como críticos. Causa: la materialidad suma familias de
keywords del texto (earnings+dividend+contract = 9) y un término
negativo lo convertía en crítica sin filing, guidance ni evento
corporativo. Opinión/lista degrada a baja, rumor a alta como mucho, y
solo una fuente primaria enlazada (filing) corrobora.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_backlog import is_archive_candidate
from app.services.alert_triage import TriageRow, effective_severity, triage
from app.services.news_relevance import opinion_list_rumor_reason

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _row(row_id: int, headline: str, **kw) -> TriageRow:
    base = dict(
        id=row_id, severity="critical", status="open",
        alert_type="news_potential_invalidation",
        title="Revisión necesaria: cambio de tesis",
        company_id=100 + row_id, ticker=f"T{row_id}", headline=headline,
        source_url=f"https://example.com/{row_id}",
        event_date=NOW - timedelta(hours=3),
        triggered_at=NOW - timedelta(hours=2),
        created_at=NOW - timedelta(hours=2),
        impact_direction="negative",
    )
    base.update(kw)
    return TriageRow(**base)


def test_clasificador_genero_opinion_lista_rumor_vs_hecho():
    assert opinion_list_rumor_reason(
        "Opinion: Nvidia is overvalued after its earnings run")[0] == "opinion"
    assert opinion_list_rumor_reason(
        "Why I sold Brookfield despite the dividend")[0] == "opinion"
    assert opinion_list_rumor_reason(
        "7 dividend stocks paying monthly income")[0] == "list"
    assert opinion_list_rumor_reason(
        "Las 5 acciones que pagan dividendo cada mes")[0] == "list"
    assert opinion_list_rumor_reason(
        "Apple reportedly considering acquiring Perplexity")[0] == "rumor"
    assert opinion_list_rumor_reason(
        "Según fuentes, Telefónica podría estar considerando vender "
        "su filial")[0] == "rumor"
    # Hecho duro: ningún patrón de género.
    assert opinion_list_rumor_reason(
        "Brookfield cuts guidance and warns on profit") is None
    assert opinion_list_rumor_reason(
        "Nvidia files 8-K disclosing CFO resignation") is None
    assert opinion_list_rumor_reason(
        "Santander presenta resultados y recorta previsiones") is None
    # Nota de analista: género propio (techo como el rumor), no hecho.
    assert opinion_list_rumor_reason(
        "UBS upgrades Brookfield, price target raised")[0] == "analyst"


def test_opinion_y_lista_nunca_critica_ni_alta():
    rows = triage([
        _row(1, "Opinion: Nvidia is overvalued after its earnings run"),
        _row(2, "7 dividend stocks paying monthly income"),
        _row(3, "Why I sold Brookfield despite the dividend and contract wins"),
        # Hecho material adverso con fuente: sigue crítica.
        _row(4, "Brookfield cuts guidance and warns on profit"),
        # Filing enlazado corrobora: el género no capa la evidencia primaria.
        _row(5, "Opinion: Nvidia is overvalued", event_form="8-K"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "low"
    assert by_id[2] == "low"
    assert by_id[3] == "low"
    assert by_id[4] == "critical"
    assert by_id[5] == "critical"


def test_nota_de_analista_nunca_critica_y_veredicto_opinion_baja():
    # Opinión profesional (downgrade/precio objetivo) no es hecho de la
    # empresa: como mucho alta, igual que el rumor. El hecho duro en el
    # mismo titular rescata la crítica.
    assert effective_severity(_row(
        1, "UBS downgrades Nvidia to sell, price target cut"), NOW) == "high"
    assert effective_severity(_row(
        2, "Santander recorta el precio objetivo de Telefónica"), NOW) == "high"
    assert effective_severity(_row(
        3, "Nvidia cuts guidance and warns on profit; UBS downgrades to sell"),
        NOW) == "critical"
    for i, headline in enumerate([
        "The Bull Case for Rocket Lab Stock",
        "AST SpaceMobile Stock Is Still a Buy",
        "Don't Buy Lyft Stock Before Earnings",
        "Why Hims & Hers Stock Could Double From Here",
        "El caso bajista de Telefónica en bolsa",
    ], start=10):
        assert opinion_list_rumor_reason(headline) is not None, headline
        assert effective_severity(_row(i, headline), NOW) == "low", headline


def test_rumor_como_mucho_alta_hasta_confirmacion():
    row = _row(1, "Apple reportedly considering acquiring Perplexity")
    assert effective_severity(row, NOW) == "high"
    confirmed = _row(
        2, "Apple confirms acquisition of Perplexity in 8-K filing",
        event_form="8-K",
    )
    assert effective_severity(confirmed, NOW) == "critical"


def test_opinion_vieja_es_archivable_en_bloque():
    at = NOW - timedelta(days=45)
    row = _row(
        1, "Opinion: Nvidia is overvalued after its earnings run",
        alert_type="tracked_news", severity="medium",
        event_date=at, triggered_at=at, created_at=at,
    )
    row.effective_severity = effective_severity(row, NOW)
    assert row.effective_severity in ("low", "info")
    assert is_archive_candidate(row, NOW)


def test_identidad_evidencia_regla_mismo_hecho_misma_huella():
    from app.services.alert_rule_service import (
        evidence_identity_for_observation,
    )

    cond = {"operator": ">", "value": 200}
    same_close = {"kind": "market_price", "market_price_id": 42,
                  "date": "2026-12-15"}
    assert evidence_identity_for_observation(same_close, cond) == \
        evidence_identity_for_observation(dict(same_close), cond)
    # Cierre nuevo = evidencia nueva; umbral editado = decisión nueva.
    assert evidence_identity_for_observation(
        {**same_close, "market_price_id": 43}, cond
    ) != evidence_identity_for_observation(same_close, cond)
    assert evidence_identity_for_observation(
        same_close, {"operator": ">", "value": 210}
    ) != evidence_identity_for_observation(same_close, cond)
    assert evidence_identity_for_observation(
        {"kind": "news_event", "news_event_id": 7}, cond) == "news:7"
    assert evidence_identity_for_observation(
        {"kind": "unsupported_target"}, cond) is None


def test_formas_editoriales_que_escapaban_nunca_critica_ni_alta():
    # Auditoría 2026-12-16 12:08: opinión/lista crítica/alta en bandeja
    # (RKLB, ASTS, LYFT, MITK, DOX, HIMS, BAC, MSTR, NVO) con formas que
    # el clasificador no cubría. General, no por ticker.
    headlines = [
        "Is Rocket Lab Stock a Buy Now?",
        "Should You Buy AST SpaceMobile Stock Before Earnings?",
        "Lyft Stock: Buy, Sell, or Hold?",
        "Better Buy: Hims & Hers vs. Novo Nordisk",
        "Prediction: MicroStrategy Stock Will Double by 2030",
        "3 Reasons to Buy Bank of America Stock",
        "Forget Novo Nordisk, Buy This Dividend Stock Instead",
        "If You'd Invested $1,000 in Mitek Systems 5 Years Ago",
        "The Smartest Space Stock to Buy Right Now",
        "Why Hims & Hers Stock Is Plunging Today",
        "Top 5 Dividend Stocks to Buy This Month",
        "¿Es momento de comprar acciones de Novo Nordisk?",
    ]
    for i, headline in enumerate(headlines, start=1):
        assert opinion_list_rumor_reason(headline) is not None, headline
        row = _row(i, headline)
        assert effective_severity(row, NOW) == "low", headline
    # Hecho duro con las mismas empresas: sigue crítica.
    for headline in [
        "Rocket Lab cuts guidance and warns on profit",
        "Bank of America files 8-K disclosing CFO resignation",
        "Novo Nordisk presenta resultados y recorta previsiones",
    ]:
        assert opinion_list_rumor_reason(headline) is None, headline
        assert effective_severity(_row(99, headline), NOW) == "critical", headline
