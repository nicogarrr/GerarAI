"""Rendimiento del lote de /recomendaciones (2026-12-13).

Producción: 57 tickers tardaban 10,8-47,9 s porque cada ticker repetía
embedding + ensure de colección + query_points del RAG (4,09 s de 6,12 s
en caliente para 48 empresas), el valor justo de una en una y las
lecturas comunes (cartera, catalizadores, DCA). Estos tests fijan el
contrato del arreglo: una sola pasada batch del RAG, ensure cacheado por
cliente, contexto compartido en build_inputs y conteos insider/alertas
con el mismo resultado que antes.
"""

from types import SimpleNamespace

import pytest


@pytest.fixture()
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.entities import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    yield session
    session.close()


def _company(db, ticker):
    from app.models.entities import Company

    company = Company(
        ticker=ticker,
        name=ticker,
        exchange="NYSE",
        currency="USD",
        company_type="listed",
        valuation_model="dcf",
    )
    db.add(company)
    db.flush()
    return company


def _point(title, score):
    return SimpleNamespace(
        payload={"title": title, "text": title, "source_type": "thesis"},
        score=score,
        id=title,
    )


def _fake_index(monkeypatch):
    from app.services.rag import RAGIndex

    idx = RAGIndex.__new__(RAGIndex)
    idx._query_text = lambda q: q
    idx._hybrid_wanted = lambda hybrid: False
    idx._reranker_model = lambda: ""
    idx._collection = lambda: "portfolio_research_documents"
    idx._query_filter = lambda ticker, tenant, entity, include_public=False: None
    idx._meets_min_score = lambda score: score >= 0.5
    idx._setting = lambda name, default: default
    RAGIndex._query_vector_cache.clear()
    return idx


def test_search_many_is_one_batch_call(monkeypatch):
    idx = _fake_index(monkeypatch)
    calls = {"embed": 0, "ensure": 0, "batch": 0, "single": 0}

    def embed(texts):
        calls["embed"] += 1
        assert texts == ["AAPL", "MSFT"]
        return [[0.1], [0.2]]

    class FakeClient:
        def query_batch_points(self, collection_name, requests):
            calls["batch"] += 1
            assert len(requests) == 2
            return [
                SimpleNamespace(points=[_point("a", 0.9), _point("baja", 0.1)]),
                SimpleNamespace(points=[_point("m", 0.8)]),
            ]

        def query_points(self, **kwargs):  # pragma: no cover - no debe usarse
            calls["single"] += 1
            raise AssertionError("search_many no debe llamar query_points por ticker")

    idx._dense_vectors = embed
    idx.client = lambda: FakeClient()
    idx._ensure_collection = lambda client: calls.__setitem__("ensure", calls["ensure"] + 1)

    out = idx.search_many([("AAPL", "AAPL"), ("MSFT", "MSFT")], limit=3, tenant_id=7)

    assert calls == {"embed": 1, "ensure": 1, "batch": 1, "single": 0}
    # Segunda carga: vectores de ticker cacheados, no se re-embebe.
    idx.search_many([("AAPL", "AAPL"), ("MSFT", "MSFT")], limit=3, tenant_id=7)
    assert calls["embed"] == 1 and calls["batch"] == 2
    assert [hit["title"] for hit in out[0]] == ["a"]  # min_score aplicado
    assert [hit["title"] for hit in out[1]] == ["m"]


def test_search_many_without_tenant_and_hybrid_fallback(monkeypatch):
    idx = _fake_index(monkeypatch)
    assert idx.search_many([("AAPL", "AAPL")], tenant_id=None) == [[]]
    assert idx.search_many([], tenant_id=7) == []

    idx._hybrid_wanted = lambda hybrid: True
    seen = []
    idx.search = lambda q, ticker=None, limit=5, tenant_id=None: seen.append((q, ticker)) or [{"title": q}]
    out = idx.search_many([("AAPL", "AAPL"), ("MSFT", "MSFT")], limit=3, tenant_id=7)
    assert seen == [("AAPL", "AAPL"), ("MSFT", "MSFT")]
    assert [hits[0]["title"] for hits in out] == ["AAPL", "MSFT"]


def test_ensure_collection_is_cached_per_client(monkeypatch):
    from app.services.rag import RAGIndex

    RAGIndex._ensured.clear()
    idx = RAGIndex.__new__(RAGIndex)
    idx._collection = lambda: "portfolio_research_documents"
    idx._hybrid_wanted = lambda hybrid: False

    class FakeClient:
        def __init__(self):
            self.collections_calls = 0

        def get_collections(self):
            self.collections_calls += 1
            return SimpleNamespace(
                collections=[SimpleNamespace(name="portfolio_research_documents")]
            )

        def get_collection(self, name):
            return SimpleNamespace(
                payload_schema={
                    "tenant_id": object(),
                    "ticker": object(),
                    "entity_type": object(),
                    "public_shared": object(),
                }
            )

    client = FakeClient()
    idx._ensure_collection(client)
    idx._ensure_collection(client)
    assert client.collections_calls == 1

    other = FakeClient()  # cliente nuevo: re-asegura
    idx._ensure_collection(other)
    assert other.collections_calls == 1
    RAGIndex._ensured.clear()


def test_build_inputs_consumes_shared_batch_context(db, monkeypatch):
    from app.services.recommendation_engine import build_inputs

    monkeypatch.setenv("CAVAAI_ENABLE_VECTOR_CHAT", "1")
    company = _company(db, "ACME")
    db.commit()
    db.info["tenant_id"] = 7
    shared = {
        "fair_values": {int(company.id): {"fair_value": 120.0, "as_of": "2026-12-01"}},
        "portfolio_summary": {
            "positions": [{"ticker": "ACME", "value": 250.0}],
            "total_value": 1000.0,
        },
        "pending_actions": [],
        "dividend_records": {},
        "dca_levels": {},
        "rag_hits": {
            "ACME": [{"title": "Tesis ACME", "source_type": "thesis", "text": "x"}]
        },
    }
    inp = build_inputs(db, company, shared=shared)
    assert inp.fair_value == {"fair_value": 120.0, "as_of": "2026-12-01"}
    assert inp.held is True
    assert inp.portfolio_weight_pct == 25.0
    assert [source.detail for source in inp.rag_sources] == ["Tesis ACME"]


def test_insider_counts_and_alert_filter_keep_semantics(db):
    from app.models.entities import InsiderTransaction, ResearchAlert
    from app.services.recommendation_engine import build_inputs

    company = _company(db, "ACME")

    def insider(i, code, derivative=False):
        return InsiderTransaction(
            fingerprint=f"fp-{i}",
            filing_id=f"filing-{i}",
            accession_number=f"acc-{i}",
            form="4",
            issuer_ticker="ACME",
            acquired_disposed=code,
            is_derivative=derivative,
        )

    db.add_all(
        [
            insider(1, "A"),
            insider(2, "a"),
            insider(3, "D"),
            insider(4, "A", derivative=True),  # derivado: fuera
            insider(5, None),
        ]
    )
    db.add_all(
        [
            ResearchAlert(
                company_id=company.id,
                status="active",
                alert_type="price",
                title="Entrada ACME",
                message="x",
                fingerprint="al-1",
            ),
            ResearchAlert(
                company_id=company.id,
                status="resolved",
                alert_type="price",
                title="Vieja",
                message="x",
                fingerprint="al-2",
            ),
        ]
    )
    db.commit()

    inp = build_inputs(db, company)
    assert inp.insider_buys == 2
    assert inp.insider_sells == 1
    assert inp.entry_alerts == ["Entrada ACME"]


def test_recommend_for_companies_returns_every_ticker(db, monkeypatch):
    from app.services.recommendation_engine import recommend_for_companies

    monkeypatch.delenv("CAVAAI_ENABLE_VECTOR_CHAT", raising=False)
    companies = [_company(db, "ACME"), _company(db, "BETA")]
    db.commit()
    out = recommend_for_companies(db, companies)
    assert list(out) == ["ACME", "BETA"]
    assert all(rec.verdict == "sin_base" for rec in out.values())
