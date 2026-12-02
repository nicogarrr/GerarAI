"""Fuentes gratuitas de catálisis clínica: parsers puros y HTTP simulado.

Cubre los criterios que no se pueden relajar sin inventar datos:

- un fin primario futuro entra; uno pasado no;
- un patrocinador distinto (aunque sea colaborador) no entra;
- una respuesta vacía no inventa filas y un esquema roto falla cerrado;
- openFDA exige fecha real y patrocinador exacto; el 404 es «sin datos»;
- los items 8-K se clasifican como eventos pasados, nunca como futuros;
- la mezcla con la tesis deduplica y elimina ensayos clínicos vencidos sin
  tocar el resto de catalizadores.
"""

from __future__ import annotations

from datetime import date, timedelta

import httpx
import pytest

from app.services import clinical_catalysts_service as cc

TODAY = date(2026, 6, 15)


def _study(
    *,
    nct: str = "NCT12345678",
    sponsor: str = "Pfizer",
    status: str = "RECRUITING",
    completion: str | None = "2027-06-01",
    completion_type: str = "ESTIMATED",
    collaborators: list[str] | None = None,
) -> dict:
    completion_struct = {"type": completion_type}
    if completion is not None:
        completion_struct["date"] = completion
    return {
        "protocolSection": {
            "identificationModule": {"nctId": nct, "briefTitle": "A phase 3 study in adults"},
            "statusModule": {
                "overallStatus": status,
                "primaryCompletionDateStruct": completion_struct,
            },
            "sponsorCollaboratorsModule": {
                "leadSponsor": {"name": sponsor},
                "collaborators": [{"name": name} for name in (collaborators or [])],
            },
            "conditionsModule": {"conditions": ["Oncology"]},
            "designModule": {"phases": ["PHASE3"]},
        }
    }


def _brand_payload(
    *,
    sponsor: str = "PFIZER",
    approved: str | None = None,
    status: str = "AP",
) -> dict:
    submission = {
        "submission_type": "ORIG",
        "submission_number": "1",
        "submission_status": status,
        "submission_class_code": "TYPE 1",
        "submission_class_code_description": "New Molecular Entity (NME)",
        "review_priority": "STANDARD",
    }
    if approved is not None:
        submission["submission_status_date"] = approved
    return {
        "results": [
            {
                "sponsor_name": sponsor,
                "application_number": "NDA020776",
                "products": [{"brand_name": "DAYPRO"}],
                "submissions": [submission],
            }
        ]
    }


def _submissions_payload() -> dict:
    filing_date = (TODAY - timedelta(days=10)).isoformat()
    return {
        "filings": {
            "recent": {
                "form": ["8-K", "8-K", "10-K", "8-K", "8-K"],
                "filingDate": [
                    filing_date,
                    filing_date,
                    filing_date,
                    (TODAY - timedelta(days=400)).isoformat(),
                    (TODAY + timedelta(days=1)).isoformat(),
                ],
                "items": ["1.01,9.01", "2.02", "2.02", "5.02", "5.02"],
                "accessionNumber": [
                    "0001-26-000001",
                    "0001-26-000002",
                    "0001-26-000003",
                    "0001-26-000004",
                    "0001-26-000005",
                ],
                "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm", "e.htm"],
                "reportDate": [filing_date, filing_date, filing_date, filing_date, filing_date],
            }
        }
    }


# ---------------------------------------------------------------------------
# ClinicalTrials.gov
# ---------------------------------------------------------------------------


def test_clinical_trial_future_primary_completion_enters():
    items = cc.parse_clinical_trials(
        {"studies": [_study()]}, "Pfizer Inc.", today=TODAY
    )
    assert len(items) == 1
    item = items[0]
    assert item["external_id"] == "NCT12345678"
    assert item["date"] == "2027-06-01"
    assert item["estimated"] is True
    assert item["future"] is True and item["past"] is False
    assert item["source"] == cc.SOURCE_CLINICALTRIALS


def test_clinical_trial_past_primary_completion_does_not_enter():
    items = cc.parse_clinical_trials(
        {"studies": [_study(completion=(TODAY - timedelta(days=1)).isoformat())]},
        "Pfizer Inc.",
        today=TODAY,
    )
    assert items == []


def test_clinical_trial_without_date_does_not_enter():
    items = cc.parse_clinical_trials(
        {"studies": [_study(completion=None)]}, "Pfizer Inc.", today=TODAY
    )
    assert items == []


def test_clinical_trial_different_lead_sponsor_does_not_enter_even_as_collaborator():
    items = cc.parse_clinical_trials(
        {
            "studies": [
                _study(
                    sponsor="Dana-Farber Cancer Institute",
                    collaborators=["Pfizer Inc."],
                )
            ]
        },
        "Pfizer Inc.",
        today=TODAY,
    )
    assert items == []


def test_clinical_trial_empty_response_does_not_invent():
    assert cc.parse_clinical_trials({"studies": []}, "Pfizer Inc.", today=TODAY) == []


def test_clinical_trial_schema_drift_fails_closed():
    with pytest.raises(cc.ClinicalCatalystsSourceError, match="studies"):
        cc.parse_clinical_trials({}, "Pfizer Inc.", today=TODAY)


def test_fetch_clinical_trials_uses_identifiable_ua_and_active_filter():
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.headers["User-Agent"].startswith("GerarAI/")
        assert "RECRUITING" in request.url.params["filter.overallStatus"]
        assert request.url.params["query.spons"] == "Pfizer Inc."
        return httpx.Response(200, json={"studies": [_study()]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items = cc.fetch_clinical_trials("Pfizer Inc.", client=client, today=TODAY)

    assert len(requests) == 1
    assert len(items) == 1


def test_fetch_clinical_trials_http_error_fails_closed():
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(500))
    ) as client:
        with pytest.raises(cc.ClinicalCatalystsSourceError, match="HTTP 500"):
            cc.fetch_clinical_trials("Pfizer Inc.", client=client, today=TODAY)


# ---------------------------------------------------------------------------
# openFDA
# ---------------------------------------------------------------------------


def test_openfda_approval_requires_real_date_and_exact_sponsor():
    payload = {
        "results": [
            *_brand_payload(sponsor="PFIZER", approved=TODAY.strftime("%Y%m%d"))["results"],
            *_brand_payload(sponsor="PFIZER", approved=None)["results"],
            *_brand_payload(sponsor="MERCK", approved=TODAY.strftime("%Y%m%d"))["results"],
        ]
    }
    items = cc.parse_openfda_approvals(payload, "Pfizer Inc.", today=TODAY)
    assert len(items) == 1
    item = items[0]
    assert item["date"] == TODAY.isoformat()
    assert item["past"] is True and item["future"] is False
    assert item["source"] == cc.SOURCE_OPENFDA


def test_openfda_empty_or_not_found_does_not_invent():
    assert cc.parse_openfda_approvals({}, "Pfizer Inc.", today=TODAY) == []
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})
        )
    ) as client:
        assert cc.fetch_openfda_approvals("Nadie Inc.", client=client, today=TODAY) == []


def test_openfda_http_error_fails_closed():
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(503))
    ) as client:
        with pytest.raises(cc.ClinicalCatalystsSourceError, match="HTTP 503"):
            cc.fetch_openfda_approvals("Pfizer Inc.", client=client, today=TODAY)


# ---------------------------------------------------------------------------
# SEC 8-K
# ---------------------------------------------------------------------------


def test_sec_8k_items_are_past_events_not_future_catalysts():
    items = cc.parse_sec_8k_events(
        _submissions_payload(), "320193", today=TODAY, recent_days=365
    )
    assert {item["item"] for item in items} == {"1.01", "2.02"}
    for item in items:
        assert item["date"] == (TODAY - timedelta(days=10)).isoformat()
        assert item["past"] is True
        assert item["future"] is False
        assert item["source"] == cc.SOURCE_SEC_8K
        assert "presentado el" in item["label"]


def test_sec_8k_schema_drift_fails_closed():
    with pytest.raises(cc.ClinicalCatalystsSourceError, match="filings.recent"):
        cc.parse_sec_8k_events({}, "320193", today=TODAY)


def test_fetch_sec_8k_uses_cik_url_and_throttle():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_submissions_payload())

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        items = cc.fetch_sec_8k_events(
            "320193",
            client=client,
            today=TODAY,
            throttle=lambda: None,
        )

    assert len(items) == 2
    assert "/submissions/CIK0000320193.json" in str(seen[0].url)
    assert seen[0].headers.get("User-Agent")


# ---------------------------------------------------------------------------
# Colector y mezcla
# ---------------------------------------------------------------------------


def test_collector_isolates_a_source_failure_without_inventing():
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "clinicaltrials.gov":
            return httpx.Response(200, json={"studies": [_study()]})
        if host == "api.fda.gov":
            return httpx.Response(503)
        if host == "data.sec.gov":
            return httpx.Response(200, json=_submissions_payload())
        raise AssertionError(f"host inesperado: {host}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        report = cc.collect_company_catalysts(
            "Pfizer Inc.",
            cik="320193",
            client=client,
            today=TODAY,
            throttle=lambda: None,
        )

    assert report["sources"][cc.SOURCE_CLINICALTRIALS] == "ok"
    assert report["sources"][cc.SOURCE_OPENFDA] == "error"
    assert report["sources"][cc.SOURCE_SEC_8K] == "ok"
    assert len(report["future_catalysts"]) == 1
    assert {item["source"] for item in report["past_events"]} == {cc.SOURCE_SEC_8K}
    assert len(report["past_events"]) == 2
    assert report["errors"][0]["source"] == cc.SOURCE_OPENFDA


def test_collector_redacts_every_source_error_payload():
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host in ("clinicaltrials.gov", "api.fda.gov", "data.sec.gov"):
            return httpx.Response(503)
        raise AssertionError(f"host inesperado: {host}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        report = cc.collect_company_catalysts(
            "Pfizer Inc.",
            cik="320193",
            client=client,
            today=TODAY,
            throttle=lambda: None,
        )

    assert set(report["sources"].values()) == {"error"}
    by_source = {entry["source"]: entry["error"] for entry in report["errors"]}
    assert set(by_source) == {cc.SOURCE_CLINICALTRIALS, cc.SOURCE_OPENFDA, cc.SOURCE_SEC_8K}
    # El payload publico lleva el tipo y el texto ya pasados por redact_secrets.
    for text in by_source.values():
        assert text.split(":", 1)[0].endswith("Error")
        assert len(text) <= 200


def test_collector_error_payload_redacts_secrets_and_truncates_per_source(monkeypatch):
    # Excepcion con URL larga y credencial en query, como las de httpx: cada
    # fuente debe redactar el secreto y cortar a 200 (sin el corte, >200).
    long_url = "https://api.example.com/v1/endpoint?api_key=sk-1234567890abcdef&" + "p=x&" * 40
    assert len(long_url) > 200

    def boom(*args, **kwargs):
        raise cc.ClinicalCatalystsError(f"fallo consultando {long_url}")

    monkeypatch.setattr(cc, "fetch_clinical_trials", boom)
    monkeypatch.setattr(cc, "fetch_openfda_approvals", boom)
    monkeypatch.setattr(cc, "fetch_sec_8k_events", boom)
    report = cc.collect_company_catalysts(
        "Pfizer Inc.", cik="320193", client=None, today=TODAY, throttle=lambda: None
    )
    by_source = {entry["source"]: entry["error"] for entry in report["errors"]}
    assert set(by_source) == {cc.SOURCE_CLINICALTRIALS, cc.SOURCE_OPENFDA, cc.SOURCE_SEC_8K}
    for text in by_source.values():
        assert "sk-1234567890abcdef" not in text
        assert "api_key=REDACTED" in text
        assert len(text) <= 200


def test_merge_replaces_stale_trials_keeps_other_catalysts_and_dedupes():
    existing = [
        {"source": "earnings_calendar", "label": "Próximos resultados", "date": "2026-07-01"},
        {
            "source": cc.SOURCE_CLINICALTRIALS,
            "external_id": "NCTOLD",
            "label": "Ensayo viejo",
            "date": "2026-01-01",
        },
    ]
    fresh = [
        {
            "source": cc.SOURCE_CLINICALTRIALS,
            "external_id": "NCTNEW",
            "label": "Ensayo nuevo",
            "date": "2027-01-01",
        },
        {
            "source": cc.SOURCE_CLINICALTRIALS,
            "external_id": "NCTNEW",
            "label": "Duplicado",
            "date": "2027-01-01",
        },
        {
            "source": cc.SOURCE_CLINICALTRIALS,
            "external_id": "NCTPAST",
            "label": "Ensayo pasado",
            "date": "2026-01-01",
        },
    ]
    after, added = cc.merge_clinical_trial_catalysts(
        existing, fresh, today=TODAY, max_new=3
    )
    assert [item["source"] for item in after] == [
        "earnings_calendar",
        cc.SOURCE_CLINICALTRIALS,
    ]
    assert after[1]["external_id"] == "NCTNEW"
    assert [item["external_id"] for item in added] == ["NCTNEW"]


def test_merge_never_writes_past_events_as_future_catalysts():
    past_event = {
        "source": cc.SOURCE_SEC_8K,
        "external_id": "acc:2.02",
        "label": "8-K 2.02 pasado",
        "date": (TODAY - timedelta(days=1)).isoformat(),
        "past": True,
        "future": False,
    }
    after, added = cc.merge_clinical_trial_catalysts(
        [], [past_event], today=TODAY, max_new=3
    )
    assert after == []
    assert added == []


def test_merge_preserves_legacy_string_catalysts():
    after, _ = cc.merge_clinical_trial_catalysts(
        ["Catalizador antiguo en texto"],
        [],
        today=TODAY,
        max_new=3,
    )
    assert after == ["Catalizador antiguo en texto"]


def test_sponsor_matches_is_exact_never_a_substring():
    # «Acme» es prefijo de «Acme Therapeutics», pero no son el mismo patrocinador.
    assert cc.sponsor_matches("Acme", "Acme Therapeutics") is False
    assert cc.sponsor_matches("Acme Therapeutics", "Acme") is False
    assert cc.sponsor_matches("Pfizer Inc.", "PFIZER") is True


def test_sponsor_matches_without_company_name_is_false():
    assert cc.sponsor_matches(None, None) is False
    assert cc.sponsor_matches("", "") is False
    assert cc.sponsor_matches(None, "Pfizer") is False
    assert cc.sponsor_matches("Pfizer", None) is False


def test_openfda_url_only_accepts_https_letters():
    insecure = {"application_docs": [{"url": "http://inseguro.example.com/carta.pdf", "type": "Letter"}]}
    url = cc._openfda_url("NDA020776", insecure)
    assert url.startswith("https://")
    assert "accessdata.fda.gov" in url
    secure = {"application_docs": [{"url": "https://www.accessdata.fda.gov/carta.pdf", "type": "Letter"}]}
    assert cc._openfda_url("NDA020776", secure) == "https://www.accessdata.fda.gov/carta.pdf"
