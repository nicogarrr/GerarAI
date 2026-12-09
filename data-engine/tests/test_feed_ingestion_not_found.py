"""EV-5015 (firma #5005): 404 al descargar un documento encolado.

Una empresa con el redirect IR roto (Squarespace manda /news a un host AWS
en /press-releases que responde 404) hacia reventar con HTTPStatusError y el
worker process_document lo reintentaba, inflando error_events con ruido.
Un 404 en la descarga se salta con reason=skipped_not_found y queda
registrado; el resto de errores HTTP sigue propagando (comportamiento
previo).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services.feed_ingestion_service import FeedIngestionService


class _FakeDB:
    def __init__(self):
        self.info: dict = {}

    def scalar(self, statement):
        return None

    def commit(self):
        pass

    def rollback(self):
        pass


def _run(coro):
    return asyncio.run(coro)


def _http_status_error(url, status_code):
    request = httpx.Request("GET", url)
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(
        f"Client error '{status_code}' for url '{url}'",
        request=request,
        response=response,
    )


def _patched_fetch_error(monkeypatch, error):
    async def fake_fetch(url, max_bytes, timeout):
        raise error

    monkeypatch.setattr("app.services.feed_ingestion_service.fetch_public_url_async", fake_fetch)


def test_404_en_la_descarga_se_salta_registrado_sin_reventar(monkeypatch, caplog):
    """El 404 del /press-releases roto se salta; ingest_bytes nunca se llama."""
    url = "https://cdn-aws.example.com/press-releases"
    _patched_fetch_error(monkeypatch, _http_status_error(url, 404))

    def forbidden_ingest(self, db, **kwargs):
        raise AssertionError("ingirio un documento que no existe (404)")

    monkeypatch.setattr(
        "app.services.document_ingestion_service.DocumentIngestionService.ingest_bytes",
        forbidden_ingest,
    )
    with caplog.at_level("INFO", logger="app.services.feed_ingestion_service"):
        result = _run(
            FeedIngestionService().ingest_document_url(
                _FakeDB(),
                ticker="ACME",
                title="Noticias",
                url=url,
                source_type="IR",
            )
        )
    assert result["status"] == "skipped"
    assert result["reason"] == "skipped_not_found"
    assert result["status_code"] == 404
    assert result["ticker"] == "ACME"
    assert "404 al descargar" in caplog.text


def test_error_http_que_no_es_404_sigue_propagando(monkeypatch):
    """Un 500 sigue reventando: no se traga errores reales (mutante rojo)."""
    url = "https://ir.example.com/investors/news"
    _patched_fetch_error(monkeypatch, _http_status_error(url, 500))

    with pytest.raises(httpx.HTTPStatusError):
        _run(
            FeedIngestionService().ingest_document_url(
                _FakeDB(),
                ticker="ACME",
                title="Noticias",
                url=url,
                source_type="IR",
            )
        )


def test_404_en_cliente_sec_tambien_se_salta(monkeypatch):
    """La misma guarda cubre el camino SEC (filing_document)."""
    url = "https://www.sec.gov/Archives/edgar/data/1/filing.htm"

    class FakeSECClient:
        async def filing_document(self, url):
            raise _http_status_error(url, 404)

    monkeypatch.setattr("app.services.feed_ingestion_service.SECClient", FakeSECClient)
    result = _run(
        FeedIngestionService().ingest_document_url(
            _FakeDB(),
            ticker="ACME",
            title="10-K",
            url=url,
            source_type="SEC",
        )
    )
    assert result["status"] == "skipped"
    assert result["reason"] == "skipped_not_found"
