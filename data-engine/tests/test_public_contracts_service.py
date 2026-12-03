"""Contratos publicos: parsers puros, HTTP simulado y deduplicacion de catalizadores."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import httpx
import pytest

from app.services import public_contracts_service as pc

TODAY = date(2026, 12, 2)


def _client(payload: dict, status: int = 200, captured: dict | None = None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if captured is not None:
            captured["url"] = str(request.url)
            captured["body"] = json.loads(request.content)
        return httpx.Response(status, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _usa_row(
    recipient: str,
    *,
    current: str | None = None,
    potential: str | None = None,
    end: str | None = None,
    award_id: str = "A-1",
) -> dict:
    return {
        "Award ID": award_id,
        "generated_internal_id": f"CONT_AWD_{award_id}",
        "Recipient Name": recipient,
        "Description": "Robotica de defensa",
        "Awarding Agency": "Department of Defense",
        "Awarding Sub Agency": "Department of the Army",
        "Period of Performance Current End Date": current,
        "Period of Performance Potential End Date": potential,
        "End Date": end,
    }


def _ted_notice(
    winner: str,
    *,
    contract_end: str | None = None,
    deadline: str | None = None,
    deadline_request: str | None = None,
    deadline_date: str | None = None,
    publication: str = "123-2026",
) -> dict:
    return {
        "publication-number": publication,
        "notice-type": "can-standard",
        "winner-name": {"eng": [winner]},
        "buyer-name": {"eng": ["Ministerio de Defensa"]},
        "notice-title": {"eng": "Plataforma de robotica"},
        "contract-duration-end-date-lot": [contract_end] if contract_end else None,
        "deadline-receipt-tender-date-lot": [deadline] if deadline else None,
        "deadline-receipt-request": [deadline_request] if deadline_request else None,
        "deadline-date-lot": [deadline_date] if deadline_date else None,
        "links": {"htmlDirect": {"ENG": f"https://ted.europa.eu/en/notice/{publication}/html"}},
    }


def _cf_notice(
    supplier: str,
    *,
    end: str | None = None,
    notice_id: str = "notice-uuid",
) -> dict:
    return {
        "noticeList": [
            {
                "item": {
                    "id": notice_id,
                    "noticeIdentifier": "CF-1",
                    "title": "Robotica policial",
                    "awardedSupplier": supplier,
                    "organisationName": "Police Authority",
                    "end": end,
                }
            }
        ]
    }


def test_company_match_rejects_ambiguous_one_word_brands():
    assert pc.company_match_basis("Apple Inc", "Apple Hospitality REIT Inc") is None
    assert pc.company_match_basis("Acme Robotics Inc", "Acme Logistics Inc") is None
    assert pc.company_match_basis("Acme Robotics Inc", "ACME ROBOTICS INC.") == "exact"
    assert pc.company_match_basis("Acme Robotics Inc", "ACME ROBOTICS UK LTD") == "prefix"


def test_usaspending_future_period_enters_and_body_is_bounded():
    payload = {
        "results": [
            _usa_row(
                "ACME ROBOTICS INC.",
                current=(TODAY + timedelta(days=30)).isoformat(),
                potential=(TODAY + timedelta(days=90)).isoformat(),
                end=(TODAY + timedelta(days=30)).isoformat(),
            )
        ],
        "page_metadata": {"hasNext": False},
    }
    captured: dict = {}
    with _client(payload, captured=captured) as client:
        events = pc.fetch_contracts(
            "usaspending", "Acme Robotics Inc", today=TODAY, client=client
        )

    assert len(events) == 1
    assert events[0].event_date == TODAY + timedelta(days=30)
    assert events[0].match_basis == "exact"
    assert events[0].catalyst_id == "usaspending:CONT_AWD_A-1"
    body = captured["body"]
    assert body["filters"]["recipient_search_text"] == ["acme robotics"]
    assert body["filters"]["award_type_codes"] == ["A", "B", "C", "D"]
    assert "Period of Performance Current End Date" in body["fields"]
    assert captured["url"] == pc.USASPENDING_URL


def test_usaspending_uses_potential_end_when_current_period_already_ended():
    payload = {
        "results": [
            _usa_row(
                "ACME ROBOTICS INC.",
                current=(TODAY - timedelta(days=20)).isoformat(),
                potential=(TODAY + timedelta(days=120)).isoformat(),
                end=(TODAY - timedelta(days=20)).isoformat(),
            )
        ]
    }
    events = pc.parse_usaspending(payload, company_name="Acme Robotics Inc", today=TODAY)
    assert [item.event_date for item in events] == [TODAY + timedelta(days=120)]


def test_usaspending_past_event_and_today_do_not_enter():
    payload = {
        "results": [
            _usa_row("ACME ROBOTICS INC.", end=(TODAY - timedelta(days=1)).isoformat()),
            _usa_row("ACME ROBOTICS INC.", end=TODAY.isoformat(), award_id="A-2"),
            _usa_row("ACME LOGISTICS INC.", end=(TODAY + timedelta(days=30)).isoformat(), award_id="A-3"),
        ]
    }
    assert pc.parse_usaspending(payload, company_name="Acme Robotics Inc", today=TODAY) == []


def test_usaspending_empty_response_invents_nothing():
    assert pc.parse_usaspending({"results": []}, company_name="Acme Robotics Inc", today=TODAY) == []


def test_usaspending_schema_drift_and_http_error_fail_closed():
    with pytest.raises(pc.PublicContractsError, match="results"):
        pc.parse_usaspending({}, company_name="Acme Robotics Inc", today=TODAY)
    with _client({"detail": "unavailable"}, status=503) as client:
        with pytest.raises(pc.PublicContractsError, match="HTTP 503"):
            pc.fetch_contracts("usaspending", "Acme Robotics Inc", today=TODAY, client=client)


def test_ted_future_contract_end_enters_and_ambiguous_winner_does_not():
    payload = {
        "notices": [
            _ted_notice(
                "ACME ROBOTICS UK LTD",
                contract_end=(TODAY + timedelta(days=60)).isoformat(),
            ),
            _ted_notice(
                "ACME LOGISTICS LTD",
                contract_end=(TODAY + timedelta(days=60)).isoformat(),
                publication="124-2026",
            ),
            _ted_notice(
                "ACME ROBOTICS UK LTD",
                contract_end=(TODAY - timedelta(days=60)).isoformat(),
                publication="125-2026",
            ),
        ]
    }
    events = pc.parse_ted(payload, company_name="Acme Robotics Inc", today=TODAY)
    assert len(events) == 1
    assert events[0].source == "ted"
    assert events[0].event_date == TODAY + timedelta(days=60)
    assert events[0].match_basis == "prefix"
    assert events[0].counterparty == "Ministerio de Defensa"
    assert events[0].url.endswith("/123-2026/html")


def test_ted_deadline_solo_no_produce_catalizador():
    """#6380: deadline-receipt-* ya no es fecha de evento TED. Un aviso con
    solo deadline futuro (sin fin de contrato) NO genera catalizador; si se
    reintroduce cualquier deadline-* como fecha, este test lo caza."""
    payload = {
        "notices": [
            _ted_notice(
                "ACME ROBOTICS UK LTD",
                deadline=(TODAY + timedelta(days=30)).isoformat(),
                deadline_request=(TODAY + timedelta(days=31)).isoformat(),
                deadline_date=(TODAY + timedelta(days=32)).isoformat(),
            ),
        ]
    }
    assert pc.parse_ted(payload, company_name="Acme Robotics Inc", today=TODAY) == []


def test_ted_connector_is_off_by_default(monkeypatch):
    monkeypatch.delenv(pc.TED_ENABLED_ENV, raising=False)
    with pytest.raises(pc.PublicContractsError, match="apagado"):
        pc.fetch_ted("Acme Robotics Inc", today=TODAY)


def test_ted_empty_response_and_request_shape(monkeypatch):
    monkeypatch.setenv(pc.TED_ENABLED_ENV, "1")
    captured: dict = {}
    with _client({"notices": []}, captured=captured) as client:
        assert pc.fetch_contracts("ted", "Acme Robotics Inc", today=TODAY, client=client) == []
    assert "winner-name" in captured["body"]["query"]
    assert "publication-date >=" in captured["body"]["query"]


def test_contracts_finder_future_end_enters_and_past_does_not():
    future = _cf_notice(
        "ACME ROBOTICS UK LTD", end=(TODAY + timedelta(days=45)).isoformat() + "T00:00:00+01:00"
    )
    past = _cf_notice(
        "ACME ROBOTICS UK LTD",
        end=(TODAY - timedelta(days=45)).isoformat() + "T00:00:00+01:00",
        notice_id="notice-past",
    )
    ambiguous = _cf_notice(
        "ACME FACILITIES LTD",
        end=(TODAY + timedelta(days=45)).isoformat() + "T00:00:00+01:00",
        notice_id="notice-ambiguous",
    )
    events = pc.parse_contracts_finder(future, company_name="Acme Robotics Inc", today=TODAY)
    assert len(events) == 1
    assert events[0].event_date == TODAY + timedelta(days=45)
    assert events[0].url == f"{pc.CONTRACTS_FINDER_NOTICE_URL}notice-uuid"
    assert pc.parse_contracts_finder(past, company_name="Acme Robotics Inc", today=TODAY) == []
    assert pc.parse_contracts_finder(ambiguous, company_name="Acme Robotics Inc", today=TODAY) == []


def test_contracts_finder_empty_response_invents_nothing():
    assert pc.parse_contracts_finder(
        {"noticeList": []}, company_name="Acme Robotics Inc", today=TODAY
    ) == []


def test_merge_deduplicates_events_and_preserves_other_sources():
    event = pc.PublicContract(
        source="usaspending",
        external_id="CONT_AWD_A-1",
        matched_name="ACME ROBOTICS INC.",
        counterparty="Department of Defense",
        title="Robotica de defensa",
        event_date=TODAY + timedelta(days=30),
        event_kind="contract_end",
        url="https://www.usaspending.gov/award/CONT_AWD_A-1",
        match_basis="exact",
    )
    existing = [{"label": "Proximos resultados", "source": "earnings_calendar", "date": "2027-01-01"}]

    merged, added = pc.merge_contract_catalysts(existing, [event, event], today=TODAY)
    assert len(added) == 1
    assert merged[0] == existing[0]
    assert merged[1]["public_contract_id"] == "usaspending:CONT_AWD_A-1"

    merged_again, added_again = pc.merge_contract_catalysts(merged, [event], today=TODAY)
    assert added_again == []
    assert merged_again == merged


def test_merge_removes_expired_own_events_and_skips_past_input():
    old = pc.PublicContract(
        source="contracts_finder",
        external_id="CF-OLD",
        matched_name="ACME ROBOTICS UK LTD",
        counterparty="Police Authority",
        title="Contrato antiguo",
        event_date=TODAY - timedelta(days=1),
        event_kind="contract_end",
        url="https://www.contractsfinder.service.gov.uk/Notice/old",
        match_basis="prefix",
    )
    future = replace(old, external_id="CF-NEW", event_date=TODAY + timedelta(days=10))
    merged, added = pc.merge_contract_catalysts(
        [old.as_catalyst()],
        [old, future],
        today=TODAY,
    )
    assert [item["public_contract_id"] for item in merged] == ["contracts_finder:CF-NEW"]
    assert [item.external_id for item in added] == ["CF-NEW"]


def test_merge_caps_new_events_and_keeps_non_mapping_entries():
    def event(external_id: str, days: int) -> pc.PublicContract:
        return pc.PublicContract(
            source="ted",
            external_id=external_id,
            matched_name="ACME ROBOTICS UK LTD",
            counterparty="Ministerio",
            title="Contrato",
            event_date=TODAY + timedelta(days=days),
            event_kind="contract_end",
            url=f"https://ted.europa.eu/en/notice/{external_id}",
            match_basis="prefix",
        )

    merged, added = pc.merge_contract_catalysts(
        ["texto heredado"],
        [event("late", 90), event("soon", 10), event("middle", 40)],
        today=TODAY,
        max_new=2,
    )
    assert merged[0] == "texto heredado"
    assert [item.external_id for item in added] == ["soon", "middle"]
    assert len(merged) == 3

def test_retryable_429_retries_once_without_sleeping_in_tests(monkeypatch):
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(pc.time, "sleep", lambda _seconds: None)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = pc._request_json(client, "POST", pc.USASPENDING_URL, source="test", body={})
    assert result == {"ok": True}
    assert len(calls) == 2


def test_non_retryable_400_fails_fast(monkeypatch):
    calls: list[int] = []

    def handler(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, json={"detail": "bad"})

    monkeypatch.setattr(pc.time, "sleep", lambda _seconds: None)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(pc.PublicContractsError, match="HTTP 400"):
            pc._request_json(client, "POST", pc.USASPENDING_URL, source="test", body={})
    assert len(calls) == 1
