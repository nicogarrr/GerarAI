"""Humo HTTP: los candidatos de grafo llevan ticker enlazable a su ficha.

Ruta real GET /api/news/{id}/second-order con el servicio real sobre sqlite
sintetico: cada candidato del grafo con fila en Company lleva ``ticker`` en la
respuesta para que el cliente enlace /research/{ticker}; nunca se inventa un
ticker (sin fila, el label sigue disponible y la clave no aparece).
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import main
from app.core.database import get_db
from app.models import Company, NewsEvent, PeerRelationship, Schedule13DGFiling, Tenant
from app.models.entities import Base
from app.services import second_order_news_service as service
from app.services.knowledge_graph_service import KnowledgeGraphService


def _db() -> Session:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    db = Session(engine)
    db.add(Tenant(id=1, external_id="owner"))
    db.commit()
    db.info.update(tenant_id=1, user_id="owner")
    return db


def _company(db: Session, ticker: str, name: str, cik: str | None = None) -> Company:
    company = Company(
        ticker=ticker,
        name=name,
        exchange="NASDAQ",
        currency="USD",
        sector="Tech",
        industry="Software",
        cik=cik,
        company_type="mature",
        valuation_model="dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _peer(db: Session, company_id: int, peer_company_id: int) -> PeerRelationship:
    row = PeerRelationship(
        company_id=company_id,
        peer_company_id=peer_company_id,
        score=0.8,
        source="automatic",
        rationale=[],
        selected=True,
        selection_trace={},
    )
    db.add(row)
    db.flush()
    return row


def _filing(db: Session, accession: str, *, issuer_cik: str, filer_cik: str) -> Schedule13DGFiling:
    row = Schedule13DGFiling(
        tenant_id=1,
        accession_number=accession,
        form="SC 13D",
        is_amendment=False,
        issuer_cik=issuer_cik,
        issuer_ticker=None,
        issuer_name="Issuer",
        filer_cik=filer_cik,
        holder_name="Holder",
        aggregate_shares=1_000_000.0,
        percent_of_class=7.5,
        holders=[],
        securities_class_title="Common Stock",
        filing_date="2026-01-10",
        report_date="2025-12-31",
        source_url=f"https://sec.gov/{accession}",
        index_url="https://sec.gov/idx",
        parser_version="v1",
        status="ok",
    )
    db.add(row)
    db.flush()
    return row


def test_ruta_http_second_order_devuelve_ticker_en_candidatos_de_grafo() -> None:
    db = _db()
    try:
        issuer = _company(db, "ISS", "Issuer Co", cik="1750")
        holder = _company(db, "HLD", "Holder Co", cik="1067983")
        peer = _company(db, "PEER", "Peer Co", cik="999")
        _peer(db, issuer.id, peer.id)
        _filing(db, "0001", issuer_cik="1750", filer_cik="1067983")
        db.commit()
        KnowledgeGraphService().sync(db)
        # Evento posterior a las dos evidencias (filing 2026-01-10; sync hoy).
        event = NewsEvent(
            company_id=issuer.id,
            date=datetime(2027, 2, 1, tzinfo=UTC),
            title="Noticia del emisor",
            source="manual",
            summary="",
            metadata_={"date_source": "source"},
        )
        db.add(event)
        db.commit()

        main.app.dependency_overrides[get_db] = lambda: db
        try:
            client = TestClient(main.app, raise_server_exceptions=False)
            response = client.get(f"/api/news/{event.id}/second-order")
        finally:
            main.app.dependency_overrides.pop(get_db, None)

        assert response.status_code == 200, response.text[:400]
        graph = response.json()["graph"]
        assert graph["status"] == "ok"
        # Las dos listas llevan ticker enlazable: filings observados y
        # candidatos de descubrimiento.
        observed = {item["company_id"]: item for item in graph["observed_filings"]}
        discovery = {item["company_id"]: item for item in graph["discovery_candidates"]}
        assert holder.id in observed
        assert observed[holder.id]["ticker"] == "HLD"
        assert peer.id in discovery
        assert discovery[peer.id]["ticker"] == "PEER"
        # El resto del contrato queda intacto: label y path siguen presentes.
        assert observed[holder.id]["label"]
        assert discovery[peer.id]["label"]
        assert discovery[peer.id]["path"]
    finally:
        db.close()


def test_fallo_en_la_consulta_de_tickers_degrada_a_labels_sin_romper(monkeypatch) -> None:
    """Solo la consulta opcional de tickers falla: la respuesta se preserva.

    El grafo sigue en ok con sus candidatos y labels; simplemente no llevan
    la clave ticker (la ficha queda sin enlace, nunca se rompe el endpoint).
    """
    db = _db()
    try:
        issuer = _company(db, "ISS", "Issuer Co", cik="1750")
        peer = _company(db, "PEER", "Peer Co", cik="999")
        _peer(db, issuer.id, peer.id)
        db.commit()
        KnowledgeGraphService().sync(db)
        event = NewsEvent(
            company_id=issuer.id,
            date=datetime(2027, 2, 1, tzinfo=UTC),
            title="Noticia del emisor",
            source="manual",
            summary="",
            metadata_={"date_source": "source"},
        )
        db.add(event)
        db.commit()

        def _boom(_db, _graph):
            raise RuntimeError("consulta de tickers caída")

        monkeypatch.setattr(service, "_annotate_graph_tickers", _boom)
        result = service.analyze_second_order(db, event)

        graph = result["graph"]
        assert graph["status"] == "ok"
        discovery = {item["company_id"]: item for item in graph["discovery_candidates"]}
        assert peer.id in discovery
        assert "ticker" not in discovery[peer.id]
        # El label canónico del core es «TICKER · Nombre».
        assert discovery[peer.id]["label"] == "PEER · Peer Co"
        # Las hipótesis por palabra clave tampoco se ven afectadas.
        assert result["status"] in ("hipótesis_no_verificadas", "sin_datos")
    finally:
        db.close()
