"""Barrido automático de descubrimiento de completitud (tras flag apagado).

Orden de Nicolás 2026-12-12: «No puedo estar pendiente yo de esto, debe ser
así con todas las empresas». Caso dorado ASTS: los huecos de la v8 (Brasil,
JV de Japón, sede de Barcelona y última noticia del handoff de AT&T) deben
descubrirse solos desde las fuentes ya ingeridas, con cita por hecho; lo
que no consta en lo ingerido es hueco declarado con dónde se buscó. Segunda
empresa (Inditex) como caso distinto: el barrido es genérico, sin plantilla
por ticker. Sin fuentes ingeridas no hay barrido que valga: la puerta
rotula «borrador incompleto». Con el flag apagado, memo y prompt idénticos.
"""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import (
    Catalyst,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    DocumentChunk,
    KnowledgeChunk,
    KnowledgeDocument,
    NewsEvent,
    Portfolio,
    Position,
    SourceAudit,
    ThesisSection,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
)
from app.models.entities import FundamentalModelVersion
from app.services import thesis_deep_narrative, thesis_discovery_sweep, thesis_memo
from app.services.thesis_completeness import evaluate_thesis_completeness
from app.services.thesis_discovery_sweep import (
    discovery_sweep_block,
    run_discovery_sweep,
)
from app.services.thesis_memo import build_memo_markdown

TABLES = [
    Company.__table__, ThesisVersion.__table__, ThesisSection.__table__,
    Claim.__table__, ClaimEvidence.__table__, SourceAudit.__table__,
    FundamentalModelVersion.__table__, Portfolio.__table__,
    Position.__table__, Document.__table__, DocumentChunk.__table__,
    NewsEvent.__table__, KnowledgeDocument.__table__,
    KnowledgeChunk.__table__, ThesisWatchItem.__table__,
    ThesisWatchEvent.__table__, Catalyst.__table__,
]

COMPLETE_MARKDOWN = """# Tesis

## 4. Últimos resultados
Ventas y beneficio del último ejercicio, con fuente oficial.

## 5. Histórico financiero
Serie de cinco ejercicios de ventas y márgenes.

## 6. Flujo de caja libre
FCF e inversión por ejercicio.

## 7. Balance
Caja neta y deuda por ejercicio.

## 11. Riesgos
Riesgos de divisa, consumo y ejecución.

## 18. Qué vigilar
Hitos: resultados, apertura de tiendas y cuello de capacidad.
"""


def _db(company_kwargs, *, markdown=COMPLETE_MARKDOWN):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=TABLES)
    db = Session(engine)
    db.info["tenant_id"] = 1
    defaults = {
        "exchange": "NASDAQ", "currency": "USD", "sector": "Comunicaciones",
        "industry": "Satélites", "company_type": "pre_revenue",
        "valuation_model": "scenarios", "special_sources": [],
        "special_risks": [], "factor_tags": [],
    }
    company = Company(**{**defaults, **company_kwargs})
    db.add(company)
    db.flush()
    thesis = ThesisVersion(
        company_id=company.id, version=9, status="published", rating="hold",
        thesis_markdown=markdown,
        executive_summary="Resumen.", hypothesis="Hipotesis.",
        catalysts=[{"label": "Resultados", "date": "2027-03-10"}],
        invalidation_criteria=["Sin servicio comercial en 2027."],
        scenario_probabilities={"bear": 0.25, "base": 0.5, "bull": 0.25},
        bear_value=Decimal("10"), base_value=Decimal("20"),
        bull_value=Decimal("30"), expected_value=Decimal("20"),
        current_price=Decimal("24"), margin_of_safety=Decimal("-0.2"),
        data_confidence_score=80, source_coverage_score=80,
        red_team_score=70, valuation_risk_score=65,
        input_fingerprint="huella-asts",
    )
    thesis.created_at = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    thesis.updated_at = thesis.created_at
    db.add(thesis)
    db.flush()
    db.add(FundamentalModelVersion(
        company_id=company.id, version=1, engine_version="t",
        algorithm_version="t", framework_key="scenarios", horizon_years=5,
        status="ok", publishable=True, input_fingerprint="huella-asts",
        forecast_fingerprint="f", market_snapshot_fingerprint="m",
        valuation_snapshot_fingerprint="v",
    ))
    claim = Claim(company_id=company.id, thesis_version_id=thesis.id,
                  statement="Afirmación con fuente.", claim_type="thesis")
    db.add(claim)
    db.flush()
    db.add(ClaimEvidence(
        claim_id=claim.id, source_url="https://example.com/fuente",
        source_tier="primary", summary="Nota oficial",
        quote="Cita exacta registrada.",
    ))
    portfolio = Portfolio(name="Principal", base_currency="EUR")
    db.add(portfolio)
    db.flush()
    db.add(Position(
        portfolio_id=portfolio.id, company_id=company.id,
        quantity=Decimal("279"), average_cost=Decimal("20"),
        market_price=Decimal("24"), market_value=Decimal("6696"),
        currency="USD", base_currency="EUR",
        market_value_native=Decimal("6696"),
        market_value_base=Decimal("6200"),
        unrealized_pnl_base=Decimal("600"),
        as_of=date(2026, 12, 11),
    ))
    db.commit()
    return db, company, thesis


def _document(db, company, *, title, source_type, url, published, text):
    document = Document(
        company_id=company.id, title=title, source_type=source_type,
        source_url=url, published_at=published, metadata_={},
    )
    db.add(document)
    db.flush()
    db.add(DocumentChunk(
        document_id=document.id, chunk_index=0, text=text, metadata_={},
    ))
    db.commit()
    return document


def _asts_db():
    """ASTS dorado: fuentes ingeridas con los hechos que la v8 omitió.

    Textos de fixture redactados a partir de las fuentes primarias del
    barrido v9 (10-K, Vodafone, Rakuten/SEC, Business Wire, AT&T); el test
    prueba el descubrimiento sobre lo ingerido, no la veracidad externa.
    """
    db, company, thesis = _db(
        {"ticker": "ASTS", "name": "AST SpaceMobile"}
    )
    _document(
        db, company,
        title="AST SpaceMobile Form 10-K FY2025",
        source_type="sec_filing",
        url="https://www.sec.gov/Archives/edgar/data/1780312/000178031226000006/asts-20251231.htm",
        published=datetime(2026, 3, 2, tzinfo=UTC),
        text=(
            "Our principal executive offices are located at Midland "
            "International Air and Space Port in Midland, Texas. "
            "We operate manufacturing facilities in Midland and Homestead "
            "and engineering centers in Spain and Israel. "
            "Our wholly owned subsidiary in Chile holds a concession "
            "published in November 2026."
        ),
    )
    _document(
        db, company,
        title="Vodafone and AST SpaceMobile create European provider",
        source_type="press_release",
        url="https://www.vodafone.com/news/newsroom/corporate-and-financial/vodafone-and-ast-space-mobile-sign-agreement-to-create-european-direct-to-device-satellite-service-provider",
        published=datetime(2025, 3, 3, tzinfo=UTC),
        text=(
            "The joint venture with Vodafone, SatCo, will be headquartered "
            "in Luxembourg and distribute the service to European operators. "
            "AST SpaceMobile announced the recent opening of 5,600 square "
            "meters of manufacturing and office space in Barcelona, Spain."
        ),
    )
    _document(
        db, company,
        title="Rakuten AST joint venture in Japan (SEC 8-K Exhibit 99.1)",
        source_type="sec_filing",
        url="https://www.sec.gov/Archives/edgar/data/1780312/000149315226050865/ex99-1.htm",
        published=datetime(2026, 11, 9, tzinfo=UTC),
        text=(
            "Rakuten Group and AST SpaceMobile agreed to form a joint "
            "venture in Japan, Rakuten AST, Inc., with voting rights of "
            "51% for Rakuten Group and 49% for the AST subsidiary in Japan. "
            "The joint venture with Rakuten targets domestic operations "
            "in Japan by the end of March 2029."
        ),
    )
    _document(
        db, company,
        title="AST SpaceMobile advances Brazil expansion with Anatel approval",
        source_type="press_release",
        url="https://www.businesswire.com/news/home/20261026540919/en/AST-SpaceMobile-Advances-Brazil-Expansion",
        published=datetime(2026, 10, 26, tzinfo=UTC),
        text=(
            "Anatel authorized S-band spectrum in Brazil and AST "
            "SpaceMobile signed a commercial agreement with four regional "
            "operators in Brazil, with four planned gateways in Brazil."
        ),
    )
    # RAG de conocimiento por ticker: también se barre.
    knowledge = KnowledgeDocument(
        title="Nota de sector satelital", document_type="report",
        source_url="https://example.com/nota-sector",
        publication_date=date(2026, 11, 20), ticker="ASTS", metadata_={},
    )
    db.add(knowledge)
    db.flush()
    db.add(KnowledgeChunk(
        knowledge_document_id=knowledge.id, chunk_index=0,
        content=(
            "AST SpaceMobile mantiene un laboratorio en Málaga, España, "
            "con Vodafone y la Universidad de Málaga."
        ),
        metadata_={},
    ))
    db.add(NewsEvent(
        company_id=company.id,
        date=datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
        title=(
            "AT&T logra el primer handoff VoLTE entre red terrestre y "
            "satélite de AST SpaceMobile sin cortar la llamada"
        ),
        source="AT&T",
        url="https://about.att.com/blogs/2026/ast-volte-call.html",
        summary=(
            "Llamadas VoLTE nativas pasaron de la red terrestre de AT&T "
            "a un BlueBird y volvieron a la red terrestre sin cortarse."
        ),
        event_type="technology", materiality_score=9,
        impact_direction="positive", affected_thesis=True,
        metadata_={},
    ))
    db.add(NewsEvent(
        company_id=company.id,
        date=datetime(2026, 11, 9, 12, 0, tzinfo=UTC),
        title="AST SpaceMobile presenta resultados del tercer trimestre",
        source="Business Wire", url="https://example.com/q3",
        summary="Ingresos y caja del trimestre.",
        event_type="earnings", materiality_score=7, metadata_={},
    ))
    db.commit()
    return db, company, thesis


def test_asts_dorado_descubre_brasil_japon_barcelona_jv_y_handoff():
    db, company, _thesis = _asts_db()
    sweep = run_discovery_sweep(db, company)
    assert sweep.executed
    assert sweep.total_scanned > 0
    assert sweep.gaps == ()

    geography = sweep.findings_for("geography")
    geo_text = " ".join(f.quote for f in geography)
    assert "Barcelona" in geo_text  # sede/oficina que la v8 omitió
    assert "Midland" in geo_text
    assert any(f.is_headquarters for f in geography)
    assert any("Barcelona" in f.places for f in geography)
    assert any("España" in f.places or "Spain" in f.places for f in geography)

    agreements = sweep.findings_for("agreements_jv")
    agr_text = " ".join(f.quote for f in agreements)
    assert "Brazil" in agr_text  # Brasil: acuerdo + gateways, no oficina
    assert "Japan" in agr_text  # JV de Japón
    assert any(f.is_joint_venture for f in agreements)
    japan_jv = [f for f in agreements if f.is_joint_venture and "Japan" in f.quote]
    assert japan_jv and all(f.source_url for f in japan_jv)
    assert any("Rakuten" in " ".join(f.partners) for f in agreements)
    assert any("Vodafone" in " ".join(f.partners) for f in agreements)

    latest = sweep.findings_for("latest_news")
    assert latest, "sin últimas noticias descubiertas"
    # La más reciente relevante primero: el handoff de AT&T (10-dic-2026).
    assert "handoff" in latest[0].quote
    assert latest[0].published_at == "2026-12-10"
    assert latest[0].source_url == "https://about.att.com/blogs/2026/ast-volte-call.html"

    # Cada hecho lleva cita literal y procedencia; nada sin fuente.
    for finding in sweep.findings:
        assert finding.quote
        assert finding.source_title
    structured = sweep.to_dict()
    assert structured["ticker"] == "ASTS"
    assert structured["findings"]
    assert discovery_sweep_block(sweep).present


def test_segunda_empresa_inditex_barrido_generico_y_hueco_declarado():
    db, company, _thesis = _db(
        {"ticker": "ITX.MC", "name": "Inditex", "exchange": "BME",
         "currency": "EUR", "sector": "Consumo", "industry": "Textil",
         "company_type": "standard", "valuation_model": "multiples"}
    )
    _document(
        db, company,
        title="Inditex informe anual",
        source_type="cnmv_filing",
        url="https://example.com/inditex-informe-anual",
        published=datetime(2026, 3, 12, tzinfo=UTC),
        text=(
            "La sede central de Inditex está en Arteixo, España. "
            "El grupo opera filiales en México y en Estados Unidos y "
            "centros de distribución con instalaciones en España."
        ),
    )
    db.add(NewsEvent(
        company_id=company.id,
        date=datetime(2026, 12, 3, 8, 0, tzinfo=UTC),
        title="Inditex presenta resultados de los nueve primeros meses",
        source="CNMV", url="https://example.com/inditex-resultados",
        summary="Ventas y beneficio neto del periodo.",
        event_type="earnings", materiality_score=8, metadata_={},
    ))
    db.commit()

    sweep = run_discovery_sweep(db, company)
    geography = sweep.findings_for("geography")
    assert any("Arteixo" in f.quote and f.is_headquarters for f in geography)
    assert any("México" in f.places for f in geography)
    assert sweep.findings_for("latest_news")
    # Sin acuerdos/JV en lo ingerido: hueco declarado con dónde se buscó,
    # nunca un acuerdo inventado para rellenar la categoría.
    assert [g.category for g in sweep.gaps] == ["agreements_jv"]
    gap = sweep.gaps[0]
    assert "documentos/filings ingeridos" in gap.searched_es
    assert "noticias ingeridas" in gap.searched_es
    # Buscado y no encontrado se declara; el bloque no bloquea por eso,
    # pero el hueco viaja en el detalle y en los metadatos.
    block = discovery_sweep_block(sweep)
    assert block.present
    assert "huecos declarados tras buscar" in block.detail_es
    assert sweep.to_metadata()["gaps"] == ["agreements_jv"]


def test_sin_fuentes_ingeridas_la_puerta_rotula_borrador_incompleto(monkeypatch):
    monkeypatch.setattr(thesis_memo, "discovery_sweep_enabled", lambda: True)
    monkeypatch.setattr(thesis_memo, "professional_standard_enabled", lambda: False)
    db, company, thesis = _db({"ticker": "ASTS", "name": "AST SpaceMobile"})
    # La evidencia de la afirmación de la fixture sí es fuente ingerida;
    # se retira para dejar la empresa sin nada barrido.
    db.query(ClaimEvidence).delete()
    db.commit()

    report = evaluate_thesis_completeness(
        db, company, thesis, include_position=True, discovery=True
    )
    assert not report.complete
    # Sin evidencia tampoco cierra el bloque de fuentes (#8390).
    assert [b.key for b in report.missing] == ["sources", "discovery_sweep"]

    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    assert "BORRADOR INCOMPLETO" in memo
    assert "Barrido automático de completitud" in memo
    assert "Hueco declarado" in memo
    assert "no se presenta como informe profesional completo" in memo
    raw = memo.split("<!-- gerarai-pdf:", 1)[1].split(" -->", 1)[0]
    meta = json.loads(raw)
    assert meta["completeness"]["complete"] is False
    assert meta["completeness"]["missing"] == ["sources", "discovery_sweep"]
    assert meta["completeness"]["discovery_sweep"]["executed"] is True
    assert meta["completeness"]["discovery_sweep"]["gaps"] == [
        "geography", "agreements_jv", "latest_news",
    ]


def test_con_barrido_el_memo_integra_hechos_con_cita(monkeypatch):
    monkeypatch.setattr(thesis_memo, "discovery_sweep_enabled", lambda: True)
    monkeypatch.setattr(thesis_memo, "professional_standard_enabled", lambda: False)
    db, company, thesis = _asts_db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    assert "## Barrido automático de completitud" in memo
    assert "Barcelona" in memo
    assert "Brazil" in memo
    assert "Rakuten" in memo
    assert "handoff" in memo
    assert "2026-12-10" in memo
    assert "Hueco declarado" not in memo
    assert "BORRADOR INCOMPLETO" not in memo
    raw = memo.split("<!-- gerarai-pdf:", 1)[1].split(" -->", 1)[0]
    meta = json.loads(raw)
    assert meta["completeness"]["discovery_sweep"]["gaps"] == []
    assert meta["completeness"]["discovery_sweep"]["findings"]["geography"] >= 2


def test_flag_apagado_memo_y_prompt_identicos(monkeypatch):
    monkeypatch.setattr(
        thesis_discovery_sweep, "get_settings",
        lambda: SimpleNamespace(thesis_discovery_sweep_enabled=False),
    )
    assert thesis_discovery_sweep.discovery_sweep_enabled() is False
    monkeypatch.setattr(thesis_memo, "discovery_sweep_enabled", lambda: False)
    monkeypatch.setattr(thesis_memo, "professional_standard_enabled", lambda: False)
    monkeypatch.setattr(thesis_memo, "completeness_gate_enabled", lambda: False)
    db, company, thesis = _asts_db()
    memo = build_memo_markdown(
        db, company, thesis, include_position=True, pdf_metadata=True
    )
    assert "Barrido automático de completitud" not in memo
    assert "discovery_sweep" not in memo
    assert "Completitud del informe" not in memo

    facts = [{"id": "fA", "texto": "Hecho.", "fuente": "Fuente."}]
    request = thesis_deep_narrative._build_request(facts)
    assert "BARRIDO AUTOMÁTICO DE COMPLETITUD" not in request.messages[0].content


def test_flag_encendido_prompt_del_generador_exige_barrido(monkeypatch):
    monkeypatch.setattr(
        thesis_deep_narrative, "discovery_sweep_enabled", lambda: True
    )
    facts = [{"id": "fA", "texto": "Hecho.", "fuente": "Fuente."}]
    request = thesis_deep_narrative._build_request(facts)
    system = request.messages[0].content
    assert "BARRIDO AUTOMÁTICO DE COMPLETITUD" in system
    assert "joint ventures y acuerdos por país y socio" in system
    assert "hueco concreto en lo_que_no_sabemos" in system
