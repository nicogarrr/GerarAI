"""Los logs de fallo de Finnhub NUNCA llevan la URL: incluiria ?token=<clave>.

str(exc) de un httpx.HTTPStatusError lleva la URL completa; la clave de
Finnhub viaja en el query param `token`. El log debe decir el TIPO de error,
nunca la excepcion cruda (mismo patron documentado en connectors/ibkr.py).
"""

import logging

import httpx

from app.services.company_enrichment_service import CompanyEnrichmentService

TOKEN = "token-secreto-de-test-123"


class _Settings:
    finnhub_api_key = TOKEN


class _ClientQueFalla:
    """Cada GET levanta el HTTPStatusError real de httpx: su str lleva la URL."""

    def get(self, url, params=None):
        query = "&".join(f"{k}={v}" for k, v in (params or {}).items())
        full_url = f"{url}?{query}"
        request = httpx.Request("GET", full_url)
        response = httpx.Response(401, request=request)
        raise httpx.HTTPStatusError(
            f"Client error '401 Unauthorized' for url '{full_url}'",
            request=request,
            response=response,
        )


def test_log_de_fallo_profile2_no_filtra_el_token(caplog):
    service = CompanyEnrichmentService(settings=_Settings(), client=_ClientQueFalla())
    with caplog.at_level(logging.WARNING, logger="app.services.company_enrichment_service"):
        assert service._finnhub_profile("AAPL") is None
    salida = "\n".join(record.getMessage() for record in caplog.records)
    assert TOKEN not in salida
    assert "finnhub.io" not in salida  # ni siquiera la URL sin la clave
    assert "HTTPStatusError" in salida  # el tipo si, para diagnostico


def test_log_de_fallo_search_no_filtra_el_token(caplog):
    service = CompanyEnrichmentService(settings=_Settings(), client=_ClientQueFalla())
    with caplog.at_level(logging.WARNING, logger="app.services.company_enrichment_service"):
        assert service._finnhub_search("AAPL") is None
    salida = "\n".join(record.getMessage() for record in caplog.records)
    assert TOKEN not in salida
    assert "finnhub.io" not in salida
    assert "HTTPStatusError" in salida


def test_log_de_fallo_backfill_no_filtra_el_token(caplog):
    """Hermana del anterior: el backfill de perfiles logueaba el exc crudo."""
    from app.services.finnhub_profile_backfill import FinnhubProfileBackfill

    class _Pacer:
        def wait_sync(self):
            return None

    backfill = FinnhubProfileBackfill(settings=_Settings(), client=_ClientQueFalla(), pacer=_Pacer())
    with caplog.at_level(logging.WARNING, logger="app.services.finnhub_profile_backfill"):
        assert backfill._get("https://finnhub.io/api/v1/stock/profile2", "AAPL") is None
    salida = "\n".join(record.getMessage() for record in caplog.records)
    assert TOKEN not in salida
    assert "token=" not in salida
    assert "HTTPStatusError" in salida
