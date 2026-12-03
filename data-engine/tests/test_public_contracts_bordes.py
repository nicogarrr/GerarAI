"""Bordes de contratos publicos: etiquetas, fechas, idiomas, HTTP, paginacion y merge."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest

from app.services import public_contracts_service as pc

TODAY = date(2026, 12, 2)


def _contract(**over):
    base = dict(
        source="usaspending",
        external_id="X-1",
        matched_name="Acme Robotics",
        counterparty="Department of Defense",
        title="Robotica de defensa",
        event_date=date(2027, 1, 15),
        event_kind="contract_end",
        url="https://example.test/a",
        match_basis="exact",
    )
    base.update(over)
    return pc.PublicContract(**base)


def _client_with(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _usa_row(award_id: str) -> dict:
    return {
        "Award ID": award_id,
        "generated_internal_id": f"CONT_AWD_{award_id}",
        "Recipient Name": "Acme Robotics Inc",
        "Description": "Robotica de defensa",
        "Awarding Agency": "Department of Defense",
        "Period of Performance Current End Date": "2027-03-01",
    }


def test_as_catalyst_tender_deadline_uses_closing_label():
    item = _contract(event_kind="tender_deadline").as_catalyst()
    assert item["label"].startswith("Cierre de licitación pública: Robotica de defensa")
    assert item["event_kind"] == "tender_deadline"


def test_as_catalyst_falls_back_title_and_never_repeats_counterparty():
    # Sin titulo usa el counterparty como titulo, sin repetirlo entre parentesis.
    item = _contract(title="").as_catalyst()
    assert item["label"] == "Fin de contrato público (posible renovación): Department of Defense"
    # Counterparty ya presente en el titulo: no se anade otra vez.
    item = _contract(title="Robotica para Department of Defense").as_catalyst()
    assert item["label"].count("Department of Defense") == 1
    # Sin titulo ni counterparty cae al external_id.
    item = _contract(title="", counterparty="").as_catalyst()
    assert item["label"] == "Fin de contrato público (posible renovación): X-1"


def test_parse_iso_date_rejects_invalid_calendar_dates():
    assert pc.parse_iso_date("2026-13-99") is None
    assert pc.parse_iso_date("2026-02-30") is None
    assert pc.parse_iso_date("2026-12-03T23:59:00") == date(2026, 12, 3)
    assert pc.parse_iso_date(20261203) is None


def test_localized_text_prefers_eng_and_flattens_fallback():
    # eng gana aunque el dict ponga spa primero: el orden de preferencia manda.
    assert pc._localized_text({"spa": ["titulo"], "eng": ["title"]}) == "title"
    # Sin idioma preferido, aplana lo que haya.
    assert pc._localized_text({"FRA": ["titre"]}) == "titre"
    assert pc._localized_text(" ya es texto ") == "ya es texto"
    assert pc._localized_text(42) == ""


def test_dedupe_keeps_first_of_same_catalyst_id():
    a = _contract(external_id="DUP", title="uno")
    b = _contract(external_id="DUP", title="dos", event_date=date(2027, 2, 1))
    c = _contract(external_id="OTRO")
    assert [x.title for x in pc._dedupe([a, b, c])] == ["uno", "Robotica de defensa"]


def test_field_finds_any_alias_and_normalizes_keys():
    assert pc._field({"recipient_name": "Acme"}, "Recipient Name", "recipient_name") == "Acme"
    row = {"Award ID": "A-9"}
    assert pc._field(row, "generated_internal_id", "Award ID", "award_id") == "A-9"
    assert pc._field({"otra": 1}, "Recipient Name", "recipient_name") is None


def test_usaspending_single_agency_and_title_falls_back_to_award_id():
    row = {
        "Recipient Name": "Acme Robotics Inc",
        "generated_internal_id": "G-1",
        "Award ID": "AW-77",
        "Description": "",
        "Awarding Agency": "NASA",
        "Period of Performance Current End Date": "2027-03-01",
    }
    (item,) = pc.parse_usaspending({"results": [row]}, company_name="Acme Robotics Inc", today=TODAY)
    # Sin subagencia no hay separador colgando.
    assert item.counterparty == "NASA"
    # Description vacia cae al Award ID.
    assert item.title == "AW-77"


def test_usaspending_rejects_non_mapping_row():
    with pytest.raises(pc.PublicContractsError):
        pc.parse_usaspending({"results": ["no-soy-fila"]}, company_name="Acme", today=TODAY)


def test_ted_detail_url_prefers_html_direct_then_html_then_fallback():
    notice = {"links": {"html": {"ENG": "https://ted.europa.eu/n/1/html"}}}
    assert pc._ted_detail_url(notice, "PUB-1") == "https://ted.europa.eu/n/1/html"
    notice = {"links": {"xml": {"SPA": "https://ted.europa.eu/n/1/xml"}}}
    assert pc._ted_detail_url(notice, "PUB-1") == "https://ted.europa.eu/n/1/xml"
    assert pc._ted_detail_url({}, "PUB-1") == "https://ted.europa.eu/en/notice/PUB-1"


def test_ted_schema_drift_fails_closed():
    with pytest.raises(pc.PublicContractsError):
        pc.parse_ted({"notices": "no-es-lista"}, company_name="Acme", today=TODAY)
    with pytest.raises(pc.PublicContractsError):
        pc.parse_ted({"notices": ["no-es-aviso"]}, company_name="Acme", today=TODAY)


def test_contracts_finder_schema_drift_and_non_mapping_item():
    with pytest.raises(pc.PublicContractsError):
        pc.parse_contracts_finder({"noticeList": "no"}, company_name="Acme", today=TODAY)
    with pytest.raises(pc.PublicContractsError):
        pc.parse_contracts_finder({"noticeList": ["hit"]}, company_name="Acme", today=TODAY)
    # Un item que no es Mapping se salta, no rompe la lista.
    out = pc.parse_contracts_finder(
        {"noticeList": [{"item": None}]}, company_name="Acme", today=TODAY
    )
    assert out == []


def test_contracts_finder_needs_internal_id_for_canonical_url():
    hit = {
        "item": {
            "noticeIdentifier": "CF-9",
            "awardedSupplier": "Acme Robotics",
            "end": "2027-01-01",
            "title": "X",
            "organisationName": "Org",
        }
    }
    # Sin id interno no hay URL canonica: se descarta.
    assert (
        pc.parse_contracts_finder({"noticeList": [hit]}, company_name="Acme Robotics", today=TODAY)
        == []
    )
    hit["item"]["id"] = "uuid-1"
    (item,) = pc.parse_contracts_finder(
        {"noticeList": [hit]}, company_name="Acme Robotics", today=TODAY
    )
    assert item.external_id == "CF-9"
    assert item.url == f"https://www.contractsfinder.service.gov.uk/Notice/uuid-1"


def test_request_json_wraps_network_and_status_errors():
    def boom(request):
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(pc.PublicContractsError, match="error de red"):
        pc._request_json(_client_with(boom), "GET", "https://x.test", source="s1")
    with pytest.raises(pc.PublicContractsError, match="s1: HTTP 503"):
        pc._request_json(
            _client_with(lambda r: httpx.Response(503, json={})), "GET", "https://x.test", source="s1"
        )


def test_request_json_rejects_invalid_and_non_mapping_json():
    with pytest.raises(pc.PublicContractsError, match="JSON invalido"):
        pc._request_json(
            _client_with(lambda r: httpx.Response(200, content=b"no-json")),
            "GET",
            "https://x.test",
            source="s1",
        )
    with pytest.raises(pc.PublicContractsError, match="JSON inesperada"):
        pc._request_json(
            _client_with(lambda r: httpx.Response(200, json=["lista"])),
            "GET",
            "https://x.test",
            source="s1",
        )


def test_request_json_rejects_oversized_responses(monkeypatch):
    monkeypatch.setattr(pc, "MAX_RESPONSE_BYTES", 5)
    with pytest.raises(pc.PublicContractsError, match="demasiado grande"):
        pc._request_json(
            _client_with(lambda r: httpx.Response(200, json={"a": "b"})),
            "GET",
            "https://x.test",
            source="s1",
        )


def test_http_client_owns_and_closes_only_its_own(monkeypatch):
    # Ambos clientes se crean antes de parchear: el parche es global al modulo httpx.
    created = _client_with(lambda r: httpx.Response(200, json={}))
    lent = _client_with(lambda r: httpx.Response(200, json={}))
    monkeypatch.setattr(pc.httpx, "Client", lambda **kwargs: created)
    with pc._http_client(None) as http:
        assert http is created
        assert not created.is_closed
    # El cliente propio se cierra al salir.
    assert created.is_closed
    # Uno prestado no se cierra.
    with pc._http_client(lent) as http:
        assert http is lent
    assert not lent.is_closed
    lent.close()


def test_usaspending_paginates_until_hasnext_false_and_dedupes_across_pages():
    calls = []
    page1 = {"results": [_usa_row("A-1")], "page_metadata": {"hasNext": True}}
    page2 = {"results": [_usa_row("A-1"), _usa_row("A-2")], "page_metadata": {"hasNext": False}}

    def handler(request):
        calls.append(json.loads(request.content)["page"])
        return httpx.Response(200, json=page1 if len(calls) == 1 else page2)

    out = pc.fetch_usaspending("Acme Robotics Inc", today=TODAY, client=_client_with(handler))
    assert calls == [1, 2]
    # A-1 llega en ambas paginas y solo entra una vez.
    assert [c.external_id for c in out] == ["CONT_AWD_A-1", "CONT_AWD_A-2"]


def test_usaspending_stops_without_page_metadata_and_on_bad_inputs():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"results": [_usa_row("A-1")]})

    out = pc.fetch_usaspending("Acme Robotics Inc", today=TODAY, client=_client_with(handler))
    assert len(out) == 1 and calls == [1]
    # max_pages < 1 o termino vacio: ni siquiera se hace la peticion.
    assert pc.fetch_usaspending("Acme Robotics Inc", today=TODAY, max_pages=0) == []
    calls.clear()
    assert pc.fetch_usaspending("", today=TODAY, client=_client_with(handler)) == []
    assert calls == []


def test_fetch_ted_empty_term_makes_no_request(monkeypatch):
    monkeypatch.setattr(pc, "ted_enabled", lambda: True)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"notices": []})

    assert pc.fetch_ted("", today=TODAY, client=_client_with(handler)) == []
    # Termino vacio: ni una llamada, y nunca a la red real.
    assert calls == []


def test_fetch_contracts_dispatches_and_rejects_unknown_source(monkeypatch):
    def fake(company, *, today, client=None):
        return [company]

    monkeypatch.setattr(pc, "fetch_usaspending", fake)
    monkeypatch.setattr(pc, "fetch_ted", fake)
    monkeypatch.setattr(pc, "fetch_contracts_finder", fake)
    assert pc.fetch_contracts("usaspending", "Acme", today=TODAY) == ["Acme"]
    assert pc.fetch_contracts("ted", "Acme", today=TODAY) == ["Acme"]
    assert pc.fetch_contracts("contracts_finder", "Acme", today=TODAY) == ["Acme"]
    with pytest.raises(ValueError, match="desconocida"):
        pc.fetch_contracts("sec", "Acme", today=TODAY)


def test_catalyst_keys_use_id_and_raw_fallback():
    assert pc._catalyst_keys(
        {"public_contract_id": "ted:9", "date": "d", "label": "l", "url": "u"}
    ) == {"id:ted:9", "raw:d|l|u"}
    assert pc._catalyst_keys({"date": "", "label": "", "url": ""}) == set()
    assert pc._catalyst_keys({"date": "2027-01-01", "label": "X", "url": ""}) == {
        "raw:2027-01-01|X|"
    }


def test_merge_skips_contract_already_present_by_public_contract_id():
    existing = [
        {
            "source": "usaspending",
            "public_contract_id": "usaspending:X-1",
            "date": "2027-01-15",
            "label": "viejo",
            "url": "https://example.test/a",
        }
    ]
    merged, added = pc.merge_contract_catalysts(existing, [_contract()], today=TODAY)
    assert added == []
    assert merged == existing


def test_merge_drops_duplicates_inside_existing():
    dup = {
        "source": "ted",
        "public_contract_id": "ted:P-1",
        "date": "2027-01-15",
        "label": "L",
        "url": "https://example.test/a",
    }
    merged, _ = pc.merge_contract_catalysts([dup, dict(dup)], [], today=TODAY)
    assert merged == [dup]


def test_as_catalyst_without_any_text_uses_bare_prefix():
    item = _contract(title="", counterparty="", external_id="").as_catalyst()
    assert item["label"] == "Fin de contrato público (posible renovación)"


def test_company_match_basis_rejects_empty_core_names():
    assert pc.company_match_basis("", "Acme Robotics") is None
    assert pc.company_match_basis("Acme Robotics", "") is None


def test_parse_iso_date_without_date_pattern_returns_none():
    assert pc.parse_iso_date("sin fecha aqui") is None
    assert pc.parse_iso_date("") is None


def test_usaspending_row_without_external_id_is_skipped():
    row = {
        "Recipient Name": "Acme Robotics Inc",
        "Description": "X",
        "Period of Performance Current End Date": "2027-03-01",
    }
    assert (
        pc.parse_usaspending({"results": [row]}, company_name="Acme Robotics Inc", today=TODAY)
        == []
    )


def test_ted_detail_url_flattens_non_preferred_language_and_skips_unknown_sections():
    # Seccion conocida sin idioma preferido: aplana lo que haya.
    notice = {"links": {"htmlDirect": {"fra": ["https://ted.europa.eu/n/1/fr"]}}}
    assert pc._ted_detail_url(notice, "PUB-1") == "https://ted.europa.eu/n/1/fr"
    # Solo secciones desconocidas: URL de reserva con el numero de publicacion.
    notice = {"links": {"otra": {"eng": "https://ted.europa.eu/n/1/otra"}}}
    assert pc._ted_detail_url(notice, "PUB-1") == "https://ted.europa.eu/en/notice/PUB-1"


def test_ted_notice_without_publication_number_is_skipped():
    notice = {
        "winner-name": {"eng": ["Acme Robotics"]},
        "contract-duration-end-date-lot": ["2027-01-01"],
        "buyer-name": {"eng": ["Ministerio"]},
        "notice-title": {"eng": "Plataforma"},
    }
    assert pc.parse_ted({"notices": [notice]}, company_name="Acme Robotics", today=TODAY) == []


def test_usaspending_stops_at_max_pages_even_with_hasnext_true():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(
            200, json={"results": [_usa_row(f"A-{len(calls)}")], "page_metadata": {"hasNext": True}}
        )

    out = pc.fetch_usaspending(
        "Acme Robotics Inc", today=TODAY, client=_client_with(handler), max_pages=2
    )
    assert calls == [1, 1]
    assert [c.external_id for c in out] == ["CONT_AWD_A-1", "CONT_AWD_A-2"]


def test_fetch_contracts_finder_hits_api_and_empty_term_short_circuits():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"noticeList": []})

    out = pc.fetch_contracts_finder("Acme Robotics Inc", today=TODAY, client=_client_with(handler))
    assert out == []
    criteria = captured["body"]["searchCriteria"]
    assert criteria["keyword"] == "acme robotics"
    assert criteria["statuses"] == ["Awarded"]
    assert captured["body"]["size"] == 100
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"noticeList": []})

    assert pc.fetch_contracts_finder("", today=TODAY, client=_client_with(handler)) == []
    assert calls == []


def test_as_catalyst_appends_counterparty_when_not_in_title():
    item = _contract(title="Robotica militar", counterparty="NASA").as_catalyst()
    assert item["label"] == "Fin de contrato público (posible renovación): Robotica militar (NASA)"


def test_ted_detail_url_prefers_html_direct_over_xml():
    notice = {
        "links": {
            "xml": {"ENG": "https://ted.europa.eu/n/1/xml"},
            "htmlDirect": {"ENG": "https://ted.europa.eu/n/1/html"},
        }
    }
    assert pc._ted_detail_url(notice, "PUB-1") == "https://ted.europa.eu/n/1/html"


def test_merge_purges_own_entry_with_missing_or_invalid_date():
    sin_fecha = {"source": "ted", "public_contract_id": "ted:1", "label": "L1", "url": "u1"}
    mala = {"source": "ted", "public_contract_id": "ted:2", "date": "no-es-fecha",
            "label": "L2", "url": "u2"}
    merged, _ = pc.merge_contract_catalysts([sin_fecha, mala], [], today=TODAY)
    assert merged == []


def test_merge_purges_own_entry_expiring_today_but_keeps_other_sources():
    hoy = {
        "source": "usaspending", "public_contract_id": "usaspending:H",
        "date": TODAY.isoformat(), "label": "L", "url": "u",
    }
    ajena_vieja = {"source": "manual", "date": "2020-01-01", "label": "A", "url": "u3"}
    merged, _ = pc.merge_contract_catalysts([hoy, ajena_vieja], [], today=TODAY)
    # La propia que vence hoy se purga; la de otra fuente se conserva siempre.
    assert merged == [ajena_vieja]


def test_merge_ignores_contract_ending_today_and_adds_future():
    hoy_c = _contract(external_id="HOY", event_date=TODAY)
    futuro = _contract(external_id="FUT", event_date=date(2027, 1, 15))
    merged, added = pc.merge_contract_catalysts([], [hoy_c, futuro], today=TODAY)
    assert added == [futuro]
    assert len(merged) == 1


def test_ted_enabled_only_with_explicit_1(monkeypatch):
    monkeypatch.setenv(pc.TED_ENABLED_ENV, "0")
    assert pc.ted_enabled() is False
    monkeypatch.setenv(pc.TED_ENABLED_ENV, " 1 ")
    assert pc.ted_enabled() is True
    monkeypatch.setenv(pc.TED_ENABLED_ENV, "true")
    assert pc.ted_enabled() is False


def test_request_json_rejects_404_not_only_5xx():
    with pytest.raises(pc.PublicContractsError, match="HTTP 404"):
        pc._request_json(
            _client_with(lambda r: httpx.Response(404, json={"results": []})),
            "GET",
            "https://x.test",
            source="s1",
        )


def test_fetch_contracts_dispatches_each_source_to_its_fetch(monkeypatch):
    monkeypatch.setattr(pc, "fetch_usaspending", lambda c, *, today, client=None: ["usa"])
    monkeypatch.setattr(pc, "fetch_ted", lambda c, *, today, client=None: ["ted"])
    monkeypatch.setattr(pc, "fetch_contracts_finder", lambda c, *, today, client=None: ["cf"])
    assert pc.fetch_contracts("usaspending", "A", today=TODAY) == ["usa"]
    assert pc.fetch_contracts("ted", "A", today=TODAY) == ["ted"]
    assert pc.fetch_contracts("contracts_finder", "A", today=TODAY) == ["cf"]


def test_usaspending_joins_agency_and_subagency_with_separator():
    row = {
        "Recipient Name": "Acme Robotics Inc",
        "generated_internal_id": "G-1",
        "Award ID": "AW-1",
        "Description": "X",
        "Awarding Agency": "Department of Defense",
        "Awarding Sub Agency": "Department of the Army",
        "Period of Performance Current End Date": "2027-03-01",
    }
    (item,) = pc.parse_usaspending({"results": [row]}, company_name="Acme Robotics Inc", today=TODAY)
    assert item.counterparty == "Department of Defense / Department of the Army"


def test_ted_first_matching_winner_wins():
    notice = {
        "publication-number": "555-2026",
        "winner-name": {"eng": ["ACME Robotics EU", "ACME Robotics Inc"]},
        "buyer-name": {"eng": ["Ministerio"]},
        "notice-title": {"eng": "Plataforma"},
        "contract-duration-end-date-lot": ["2027-01-01"],
        "links": {},
    }
    (item,) = pc.parse_ted({"notices": [notice]}, company_name="Acme Robotics Inc", today=TODAY)
    # El primer ganador que casa es el que cuenta, aunque uno posterior case mejor.
    assert item.matched_name == "ACME Robotics EU"
    assert item.match_basis == "prefix"


def test_flatten_text_accepts_tuples_and_sets():
    assert pc._flatten_text(("a", "b")) == ["a", "b"]
    assert sorted(pc._flatten_text({"x", "y"})) == ["x", "y"]
    assert pc._flatten_text(("uno", ("dos", ["tres"]))) == ["uno", "dos", "tres"]
