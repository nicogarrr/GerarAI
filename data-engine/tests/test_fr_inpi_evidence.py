"""Contrato aislado del conjunto ratios_inpi_bce. Cifras sintéticas y sin red."""

from datetime import UTC, datetime

import httpx
import pytest

from app.services.connectors.fr_inpi import API, FLAG, TTL, Amount, InpiClient, Result, _delay

SIREN = "775670417"
MODIFIED = "2024-09-15T09:28:24.585000+00:00"
META = {
    "dataset_id": "ratios_inpi_bce",
    "metas": {"default": {
        "publisher": "DGE", "modified": MODIFIED, "license": "Licence Ouverte v2.0 (Etalab)",
    }},
}
ROW = {
    "siren": SIREN, "date_cloture_exercice": "2023-12-31", "type_bilan": "K",
    "confidentiality": "Public", "chiffre_d_affaires": 123, "resultat_net": -12,
}


@pytest.fixture
def feed(monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    calls = []
    tick = [0.0]
    replies = [httpx.Response(200, json=META)]

    def handler(request):
        calls.append(request)
        return replies.pop(0)

    client = InpiClient(transport=httpx.MockTransport(handler), clock=lambda: tick[0])
    return client, calls, replies, tick


def rows(*items):
    return httpx.Response(200, json={"total_count": len(items), "results": list(items)})


def test_deshabilitado_o_siren_incorrecto_sin_red(feed, monkeypatch):
    client, calls, _, _ = feed
    for siren in ["MC.PA", "775670418", "000000000", "7756704170", "77567041'"]:
        assert client.latest(siren) == Result("invalid_siren")
    monkeypatch.delenv(FLAG)
    assert client.latest(SIREN) == Result("disabled")
    assert calls == []


def test_solo_consolidado_publico_con_fecha_fuente_y_cache(feed, monkeypatch):
    client, calls, replies, tick = feed
    replies.append(rows(ROW, {**ROW, "date_cloture_exercice": "2022-12-31"}))
    result = client.latest(SIREN)
    assert result.status == "reported"
    evidence = result.evidence
    assert evidence is not None
    assert evidence.siren == SIREN and evidence.type_bilan == "K"
    assert evidence.period_end.isoformat() == "2023-12-31"
    assert evidence.dataset_modified.isoformat() == MODIFIED
    assert "INPI" in evidence.source and "Etalab" in evidence.license
    assert evidence.revenue == Amount(123, "reported")
    assert evidence.net_income == Amount(-12, "reported")
    assert str(calls[0].url) == API and evidence.url == str(calls[1].url)
    params = calls[1].url.params
    assert params["where"] == "siren = '775670417' and type_bilan = 'K' and confidentiality = 'Public'"
    assert params["order_by"] == "date_cloture_exercice DESC" and params["limit"] == "2"
    assert client.latest(SIREN) == result and len(calls) == 2
    monkeypatch.delenv(FLAG)
    assert client.latest(SIREN) == Result("disabled")  # ni siquiera la caché
    monkeypatch.setenv(FLAG, "true")
    tick[0] += TTL
    replies.append(httpx.Response(503))
    assert client.latest(SIREN) == Result("unavailable", retry_after_seconds=30)


def test_cero_original_sin_certificar_no_es_nulo_ni_ausente(feed):
    client, _, replies, _ = feed
    row = {**ROW, "resultat_net": 0}
    del row["chiffre_d_affaires"]
    replies.append(rows(row))
    evidence = client.latest(SIREN).evidence
    assert evidence is not None
    assert evidence.revenue == Amount(None, "missing")
    assert evidence.net_income == Amount(0, "unverified_zero")


def test_sin_importes_no_sustituye_por_cierre_anterior(feed):
    client, _, replies, _ = feed
    replies.append(rows(
        {**ROW, "chiffre_d_affaires": None, "resultat_net": None},
        {**ROW, "date_cloture_exercice": "2022-12-31"},
    ))
    result = client.latest(SIREN)
    assert result.status == "no_data" and result.evidence is not None
    assert result.evidence.revenue == Amount(None, "null")


def test_sin_filas_cache_negativa_separada_de_error(feed):
    client, calls, replies, tick = feed
    replies.append(rows())
    assert client.latest(SIREN) == client.latest(SIREN) == Result("no_data")
    assert len(calls) == 2
    tick[0] += 900
    replies.extend([httpx.Response(200, json=META), rows(ROW)])
    assert client.latest(SIREN).status == "reported" and len(calls) == 4


@pytest.mark.parametrize("change", [
    {"siren": "632012100"}, {"type_bilan": "C"}, {"type_bilan": "S"}, {"confidentiality": "Confidential"},
    {"date_cloture_exercice": "2025-01-01"}, {"resultat_net": False}, {"chiffre_d_affaires": "123"},
])
def test_identidad_perimetro_publicidad_periodo_y_tipo_estrictos(feed, change):
    client, _, replies, _ = feed
    replies.append(rows({**ROW, **change}))
    assert client.latest(SIREN) == Result("invalid_data")


def test_dos_cierres_iguales_no_se_resuelven_por_orden(feed):
    client, _, replies, _ = feed
    replies.append(rows(ROW, {**ROW, "resultat_net": 567}))
    assert client.latest(SIREN) == Result("invalid_data")


@pytest.mark.parametrize("change", [{"license": ""}, {"modified": None}, {"publisher": "other"}])
def test_no_servir_sin_procedencia_y_licencia(feed, change):
    client, calls, replies, _ = feed
    meta = {**META["metas"]["default"], **change}
    replies[0] = httpx.Response(200, json={**META, "metas": {"default": meta}})
    assert client.latest(SIREN) == Result("invalid_data") and len(calls) == 1


def test_429_no_es_vacio_y_retroceso_entre_empresas(feed):
    client, calls, replies, tick = feed
    replies.append(httpx.Response(429, headers={"Retry-After": "75"}))
    assert client.latest(SIREN) == Result("rate_limited", retry_after_seconds=75)
    tick[0] += 74
    assert client.latest("632012100") == Result("rate_limited", retry_after_seconds=1)
    assert len(calls) == 2
    tick[0] += 1
    replies.append(httpx.Response(502))
    assert client.latest(SIREN) == Result("unavailable", retry_after_seconds=60)
    assert len(calls) == 3


def test_reset_utc_del_portal():
    headers = httpx.Headers({"X-RateLimit-Reset": "2026-12-14 00:00:00+00:00"})
    assert _delay(headers, datetime(2026, 12, 13, 23, 45, tzinfo=UTC)) == 900


@pytest.mark.parametrize("error", [httpx.ReadTimeout("sin red"), ImportError("transporte de proxy ausente")])
def test_sin_transporte_no_equivale_a_sin_filas(feed, monkeypatch, error):
    client, calls, _, _ = feed

    def offline(*args, **kwargs):
        raise error

    monkeypatch.setattr(httpx, "Client", offline)
    assert client.latest(SIREN) == Result("unavailable", retry_after_seconds=30)
    assert not calls
