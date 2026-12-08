"""EV-5014: URLs .aspx/.xml encoladas como documentos.

El sufijo de la URL no dice el formato del contenido: un .aspx que sirve
HTML se ingiere como .html (no se pierde), y lo que no es un documento
soportado (.xml de XBRL) se salta con reason=skipped_unsupported en vez de
reventar con ValueError y reintentarse en vano en el worker.
"""
from __future__ import annotations

import asyncio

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


def _patched_fetch(monkeypatch, content_type):
    async def fake_fetch(url, max_bytes, timeout):
        return b"<html><body>contenido suficiente para el documento</body></html>", content_type, url

    monkeypatch.setattr(
        "app.services.feed_ingestion_service.fetch_public_url_async", fake_fetch
    )


def _patched_ingest(monkeypatch, captured):
    def fake_ingest(self, db, **kwargs):
        captured.update(kwargs)
        return {"status": "ok", "ticker": kwargs.get("ticker")}

    monkeypatch.setattr(
        "app.services.document_ingestion_service.DocumentIngestionService.ingest_bytes",
        fake_ingest,
    )


def test_aspx_que_sirve_html_se_ingiere_como_html(monkeypatch):
    """El .aspx con Content-Type HTML NO se pierde: entra como .html."""
    captured: dict = {}
    _patched_fetch(monkeypatch, "text/html; charset=utf-8")
    _patched_ingest(monkeypatch, captured)

    result = _run(
        FeedIngestionService().ingest_document_url(
            _FakeDB(),
            ticker="ACME",
            title="Resultados 2025",
            url="https://ir.example.com/investors/results.aspx",
            source_type="IR",
        )
    )
    assert result["status"] == "ok"
    assert captured["filename"] == "results.html"
    assert captured["content_type"].startswith("text/html")


def test_aspx_que_sirve_pdf_se_ingiere_como_pdf(monkeypatch):
    captured: dict = {}
    _patched_fetch(monkeypatch, "application/pdf")
    _patched_ingest(monkeypatch, captured)

    result = _run(
        FeedIngestionService().ingest_document_url(
            _FakeDB(),
            ticker="ACME",
            title="Informe anual",
            url="https://ir.example.com/download/report.aspx",
            source_type="IR",
        )
    )
    assert result["status"] == "ok"
    assert captured["filename"] == "report.pdf"


def test_xml_no_soportado_se_salta_con_motivo_sin_reventar(monkeypatch):
    """El .xml (XBRL, feeds) se salta registrado; ingest_bytes nunca se llama."""
    _patched_fetch(monkeypatch, "application/xml")

    def forbidden_ingest(self, db, **kwargs):
        raise AssertionError("ingirio un XML no soportado")

    monkeypatch.setattr(
        "app.services.document_ingestion_service.DocumentIngestionService.ingest_bytes",
        forbidden_ingest,
    )
    result = _run(
        FeedIngestionService().ingest_document_url(
            _FakeDB(),
            ticker="ACME",
            title="FilingSummary",
            url="https://sec-feed.example.com/xbrl/FilingSummary.xml",
            source_type="SEC",
        )
    )
    assert result["status"] == "skipped"
    assert result["reason"] == "skipped_unsupported"
    assert result["extension"] == ".xml"
    assert result["ticker"] == "ACME"


def test_sufijo_soportado_no_cambia_por_content_type(monkeypatch):
    """Un .htm servido como octet-stream sigue siendo .htm (comportamiento previo)."""
    captured: dict = {}
    _patched_fetch(monkeypatch, "application/octet-stream")
    _patched_ingest(monkeypatch, captured)

    result = _run(
        FeedIngestionService().ingest_document_url(
            _FakeDB(),
            ticker="ACME",
            title="Filing",
            url="https://sec-feed.example.com/filings/main.htm",
            source_type="SEC",
        )
    )
    assert result["status"] == "ok"
    assert captured["filename"] == "main.htm"
