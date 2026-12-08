"""Asistente de la renta: pasos derivados de datos ya calculados (solo lectura)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import taxes
from app.core.database import Base, get_db
from app.models import TaxReport, Tenant
from app.services.tax_assistant_service import (
    ASSISTANT_DISCLAIMER,
    ATTENTION,
    BLOCKED,
    OK,
    PENDING,
    UNKNOWN,
    build_assistant,
    build_review_queue,
)


def _good_report(**over):
    report = {
        "realized": [{"ticker": "X"}],
        "dividends": [],
        "misc": [],
        "summary": {"incomplete_fx": False},
        "versioning": {"persisted": True, "stale": False},
        "filing": {
            "available": True,
            "casillas": {"available": True},
            "double_taxation": {"status": "calculada_con_tme_manual", "manual_review": []},
            "loss_compensation": {"manual_review": []},
        },
    }
    report.update(over)
    return report


GOOD_720 = {"categories": {"valores": {"exceeds": False}, "cuentas": {"exceeds": False}}}


def _by_id(result):
    return {s["id"]: s for s in result["steps"]}


def test_all_green_is_ok_with_disclaimer():
    r = build_assistant(2025, _good_report(), GOOD_720)
    assert r["overall"] == OK and r["fiscal_year"] == 2025
    assert r["disclaimer"] == ASSISTANT_DISCLAIMER
    assert {s["status"] for s in r["steps"]} == {OK}
    assert [s["id"] for s in r["steps"]] == [
        "datos", "informe_actualizado", "tipos_de_cambio", "casillas",
        "revision_manual", "tme_borrador", "modelo_720",
    ]


def test_no_activity_is_pending_and_dependent_steps_are_not_green():
    r = build_assistant(2025, _good_report(realized=[], dividends=[], misc=[]), GOOD_720)
    by = _by_id(r)
    assert by["datos"]["status"] == PENDING
    for step_id in ("tipos_de_cambio", "casillas", "revision_manual", "tme_borrador"):
        assert by[step_id]["status"] == PENDING, step_id
        assert by[step_id]["detail"] == "Sin operaciones que evaluar todavía."
    assert by["modelo_720"]["status"] == OK and by["informe_actualizado"]["status"] == OK


def test_no_activity_keeps_blocked_and_attention():
    filing = {"available": False, "reason": "divisa no EUR"}
    r = build_assistant(2025, _good_report(realized=[], dividends=[], misc=[], filing=filing, summary={"incomplete_fx": True}), GOOD_720)
    by = _by_id(r)
    assert by["casillas"]["status"] == BLOCKED and by["casillas"]["detail"] == "divisa no EUR"
    assert by["tipos_de_cambio"]["status"] == ATTENTION


def test_report_without_activity_lists_is_unknown_not_empty():
    report = _good_report()
    for key in ("realized", "dividends", "misc"):
        report.pop(key)
    r = build_assistant(2025, report, GOOD_720)
    by = _by_id(r)
    assert by["datos"]["status"] == UNKNOWN
    assert by["casillas"]["status"] == PENDING
    none_lists = build_assistant(2025, _good_report(realized=None, dividends="x", misc=None), GOOD_720)
    assert _by_id(none_lists)["datos"]["status"] == UNKNOWN


def test_one_published_empty_list_is_enough_to_say_no_operations():
    r = build_assistant(2025, {"realized": [], "summary": {}, "filing": {}}, None)
    assert _by_id(r)["datos"]["status"] == PENDING


def test_casillas_available_absent_is_blocked():
    filing = {"available": True, "casillas": {}, "double_taxation": {"manual_review": []}, "loss_compensation": {"manual_review": []}}
    r = build_assistant(2025, _good_report(filing=filing), GOOD_720)
    step = _by_id(r)["casillas"]
    assert step["status"] == BLOCKED and step["detail"] == "Casillas no disponibles para este ejercicio."
    no_casillas = build_assistant(2025, _good_report(filing={"available": True}), GOOD_720)
    assert _by_id(no_casillas)["casillas"]["status"] == BLOCKED


def test_stale_and_unsaved_report():
    stale = build_assistant(2025, _good_report(versioning={"persisted": True, "stale": True}), GOOD_720)
    assert _by_id(stale)["informe_actualizado"]["status"] == ATTENTION
    unsaved = build_assistant(2025, _good_report(versioning={"persisted": False, "stale": False}), GOOD_720)
    assert _by_id(unsaved)["informe_actualizado"]["status"] == PENDING


@pytest.mark.parametrize("value,status", [(True, ATTENTION), (False, OK), (None, UNKNOWN)])
def test_fx_step(value, status):
    summary = {} if value is None else {"incomplete_fx": value}
    r = build_assistant(2025, _good_report(summary=summary), GOOD_720)
    assert _by_id(r)["tipos_de_cambio"]["status"] == status


def test_casillas_blocked_keeps_reason_and_overall_blocked():
    filing = {"available": True, "casillas": {"available": False, "unavailable_reason": "solo Renta 2025"},
              "double_taxation": {"manual_review": []}, "loss_compensation": {"manual_review": []}}
    r = build_assistant(2024, _good_report(filing=filing), GOOD_720)
    step = _by_id(r)["casillas"]
    assert step["status"] == BLOCKED and step["detail"] == "solo Renta 2025"
    assert r["overall"] == BLOCKED
    off = build_assistant(2025, _good_report(filing={"available": False, "reason": "divisa no EUR"}), GOOD_720)
    assert _by_id(off)["casillas"] == {"id": "casillas", "status": BLOCKED, "code": "casillas.bloqueado", "detail": "divisa no EUR"}
    assert _by_id(off)["revision_manual"]["status"] == UNKNOWN
    assert "tme_borrador" not in _by_id(off)


def test_manual_review_counts_both_blocks():
    filing = _good_report()["filing"]
    filing["double_taxation"]["manual_review"] = [{"a": 1}, {"a": 2}]
    filing["intereses"] = {"manual_review": [{"date": "2025-03-01", "currency": "USD", "reason": "x"}]}
    r = build_assistant(2025, _good_report(filing=filing), GOOD_720)
    step = _by_id(r)["revision_manual"]
    assert step["status"] == ATTENTION and step["count"] == 3
    assert r["overall"] == ATTENTION


def test_manual_review_missing_lists_is_unknown_not_zero():
    filing = {"available": True, "casillas": {"available": True}, "double_taxation": {}, "loss_compensation": {}}
    r = build_assistant(2025, _good_report(filing=filing), GOOD_720)
    step = _by_id(r)["revision_manual"]
    assert step["status"] == UNKNOWN and "count" not in step


def test_tme_pending_step():
    filing = _good_report()["filing"]
    filing["double_taxation"]["status"] = "pendiente_tme"
    r = build_assistant(2025, _good_report(filing=filing), GOOD_720)
    assert _by_id(r)["tme_borrador"]["status"] == PENDING
    assert r["overall"] == PENDING


def test_modelo_720_states():
    over = build_assistant(2025, _good_report(), {"categories": {"valores": {"exceeds": True}, "cuentas": {"exceeds": False}}})
    s = _by_id(over)["modelo_720"]
    assert s["status"] == ATTENTION and s["categories"] == ["valores"]
    unk = build_assistant(2025, _good_report(), {"categories": {"valores": {"exceeds": None}, "cuentas": {"exceeds": False}}})
    s = _by_id(unk)["modelo_720"]
    assert s["status"] == UNKNOWN and s["categories"] == ["valores"]
    for bad in (None, {}, {"categories": {}}, {"categories": "x"}):
        assert _by_id(build_assistant(2025, _good_report(), bad))["modelo_720"]["status"] == UNKNOWN


def test_overall_precedence():
    # desconocido gana a pendiente; atencion gana a desconocido
    unk = build_assistant(2025, _good_report(), None)
    assert unk["overall"] == UNKNOWN
    att = build_assistant(2025, _good_report(summary={"incomplete_fx": True}), None)
    assert att["overall"] == ATTENTION


@pytest.fixture()
def env():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        t = Tenant(external_id="tax-assistant", name="t", metadata_={})
        s.add(t)
        s.commit()
        tenant_id = t.id

    def _db():
        with factory() as session:
            session.info["tenant_id"] = tenant_id
            yield session

    app = FastAPI()
    app.include_router(taxes.router, prefix="/taxes")
    app.dependency_overrides[get_db] = _db
    return TestClient(app, raise_server_exceptions=False), factory


def test_route_year_validation(env):
    client, _ = env
    for year in (1999, 2201):
        assert client.get(f"/taxes/assistant/{year}").status_code == 400


def test_route_maps_value_error_to_400(env, monkeypatch):
    client, _ = env

    class Boom:
        def get_report(self, *a, **k):
            raise ValueError("sin datos")

    monkeypatch.setattr(taxes, "TaxReportService", Boom)
    r = client.get("/taxes/assistant/2025")
    assert r.status_code == 400 and r.json()["detail"] == "sin datos"


def test_route_empty_tenant_is_read_only_and_not_green(env):
    client, factory = env
    r = client.get("/taxes/assistant/2025")
    assert r.status_code == 200, r.text
    body = r.json()
    steps = {s["id"]: s for s in body["steps"]}
    assert steps["datos"]["status"] == PENDING
    assert body["overall"] != OK
    assert body["disclaimer"] == ASSISTANT_DISCLAIMER
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(TaxReport)) == 0


def test_missing_versioning_is_unknown_not_ok():
    r = build_assistant(2025, _good_report(versioning={}), GOOD_720)
    assert _by_id(r)["informe_actualizado"]["status"] == UNKNOWN


def test_blocked_beats_attention_in_overall():
    filing = {"available": False, "reason": "x"}
    r = build_assistant(2025, _good_report(filing=filing, summary={"incomplete_fx": True}), GOOD_720)
    assert r["overall"] == BLOCKED


def test_tme_step_only_for_known_statuses():
    filing = _good_report()["filing"]
    filing["double_taxation"]["status"] = "otro"
    assert "tme_borrador" not in _by_id(build_assistant(2025, _good_report(filing=filing), GOOD_720))


def test_misc_only_counts_as_activity():
    r = build_assistant(2025, _good_report(realized=[], dividends=[], misc=[{"k": 1}]), GOOD_720)
    assert _by_id(r)["datos"]["status"] == OK
    assert _by_id(r)["casillas"]["status"] == OK


def test_unavailable_filing_never_counts_reviews():
    filing = {"available": False, "reason": "x", "double_taxation": {"manual_review": [{"a": 1}]}}
    r = build_assistant(2025, _good_report(filing=filing), GOOD_720)
    assert _by_id(r)["revision_manual"]["status"] == UNKNOWN


def test_route_two_tenants_do_not_see_each_other(env):
    client, factory = env
    from datetime import UTC, datetime

    with factory() as s:
        other = Tenant(external_id="tax-assistant-2", name="o", metadata_={})
        s.add(other)
        s.commit()
        other_id = other.id
        s.add(TaxReport(fiscal_year=2025, tenant_id=other_id, summary={"incomplete_fx": True}, dividends=[],
                        realized=[{"ticker": "SECRETO", "sales": []}], misc=[], generated_at=datetime.now(UTC)))
        s.commit()
    r = client.get("/taxes/assistant/2025")
    assert r.status_code == 200
    body = r.text
    assert "SECRETO" not in body
    steps = {s["id"]: s for s in r.json()["steps"]}
    assert steps["datos"]["status"] == PENDING


def test_non_list_values_never_count_as_activity():
    r = build_assistant(2025, {"realized": [], "dividends": "x", "misc": {"k": 1}, "summary": {}, "filing": {}}, None)
    assert _by_id(r)["datos"]["status"] == PENDING


def _flag_report(**summary):
    report = _good_report(summary={"incomplete_fx": False, **summary})
    return report


def test_queue_from_summary_flags_with_fixed_reasons_sorted():
    report = _flag_report(over_sell=["ZZZ", "AAA"], cancelled_lot=["BBB"], missing_fx=["CCC"], ambiguous_cash=["DDD"], cost_unknown=["EEE"])
    queue = build_review_queue(report, True)
    assert [(e["source"], e["kind"], e["ticker"]) for e in queue] == [
        ("ventas", "over_sell", "AAA"), ("ventas", "cancelled_lot", "BBB"), ("ventas", "cost_unknown", "EEE"),
        ("ventas", "over_sell", "ZZZ"), ("tipos_de_cambio", "missing_fx", "CCC"), ("caja", "ambiguous_cash", "DDD"),
    ]
    assert all(e["reason"] for e in queue)
    assert "coste cero" in queue[0]["reason"]


def test_queue_zero_cost_and_filing_items_copied_verbatim():
    report = _flag_report(zero_cost_buys=[{"ticker": "ZC", "date": "2025-01-02", "label": "Compra a coste cero"}, "basura"])
    report["filing"]["double_taxation"]["manual_review"] = [{"ticker": "IRL", "country": "IE", "reason": "Irlanda: revisar"}]
    report["filing"]["intereses"] = {"manual_review": [{"date": "2025-03-01", "currency": "USD", "amount_native": 5, "reason": "Interés sin EUR"}, "x"]}
    queue = build_review_queue(report, True)
    assert queue == [
        {"source": "compras", "kind": "zero_cost_buys", "ticker": "ZC", "date": "2025-01-02", "reason": "Compra a coste cero"},
        {"source": "doble_imposicion", "kind": "manual_review", "reason": "Irlanda: revisar", "ticker": "IRL", "country": "IE"},
        {"source": "intereses", "kind": "manual_review", "reason": "Interés sin EUR", "date": "2025-03-01", "currency": "USD"},
    ]


def test_zero_cost_without_label_gets_generic_reason_and_none_ticker_sorts():
    queue = build_review_queue(_flag_report(zero_cost_buys=[{"date": "2025-01-02"}]), True)
    assert queue[0]["ticker"] is None and queue[0]["reason"].startswith("Compra registrada a coste cero")


def test_unavailable_filing_keeps_summary_items_but_not_filing_items():
    report = _flag_report(over_sell=["AAA"])
    report["filing"] = {"available": False, "reason": "x", "double_taxation": {"manual_review": [{"ticker": "Z", "reason": "r"}]}}
    queue = build_review_queue(report, False)
    assert [e["ticker"] for e in queue] == ["AAA"]
    r = build_assistant(2025, report, GOOD_720)
    step = _by_id(r)["revision_manual"]
    assert step["status"] == ATTENTION and step["count"] == 1
    assert r["review_queue"] == queue


def test_non_list_summary_values_are_ignored_and_absent_means_unknown():
    report = _flag_report(over_sell="AAA", zero_cost_buys={"a": 1})
    assert build_review_queue(report, True) == []
    assert build_review_queue({}, False) == []


def test_review_count_equals_queue_length():
    report = _flag_report(over_sell=["A"], missing_fx=["B"])
    report["filing"]["double_taxation"]["manual_review"] = [{"ticker": "C", "reason": "r"}]
    r = build_assistant(2025, report, GOOD_720)
    assert _by_id(r)["revision_manual"]["count"] == len(r["review_queue"]) == 3


def test_route_exposes_review_queue_empty_for_empty_tenant(env):
    client, _ = env
    assert client.get("/taxes/assistant/2025").json()["review_queue"] == []


def test_queue_orders_same_ticker_by_date_and_keeps_empty_but_present_fields():
    report = _flag_report(zero_cost_buys=[
        {"ticker": "ZC", "date": "2025-06-01", "label": "b"},
        {"ticker": "ZC", "date": "2025-01-01", "label": "a"},
    ])
    queue = build_review_queue(report, True)
    assert [e["date"] for e in queue] == ["2025-01-01", "2025-06-01"]
    report["filing"]["intereses"] = {"manual_review": [{"date": "", "currency": "", "amount_native": 0}]}
    item = [e for e in build_review_queue(report, True) if e["source"] == "intereses"][0]
    assert item == {"source": "intereses", "kind": "manual_review", "reason": "", "date": "", "currency": ""}


def test_every_step_has_stable_code_and_degraded_steps_change_it():
    r = build_assistant(2025, _good_report(), GOOD_720)
    assert [s["code"] for s in r["steps"]] == [f"{s['id']}.{s['status']}" for s in r["steps"]]
    assert _by_id(r)["casillas"]["code"] == "casillas.ok"
    empty = build_assistant(2025, _good_report(realized=[], dividends=[], misc=[]), GOOD_720)
    by = _by_id(empty)
    assert by["datos"]["code"] == "datos.pendiente"
    for step_id in ("tipos_de_cambio", "casillas", "revision_manual", "tme_borrador"):
        assert by[step_id]["code"] == "sin_operaciones"
    assert by["modelo_720"]["code"] == "modelo_720.ok"


def test_guide_720_absent_when_ok():
    r = build_assistant(2025, _good_report(), GOOD_720)
    assert r["guide_720"] is None


@pytest.mark.parametrize("thresholds,status", [
    ({"categories": {"valores": {"exceeds": True}, "cuentas": {"exceeds": False}}}, "atencion"),
    ({"categories": {"valores": {"exceeds": None}}}, "desconocido"),
    (None, "desconocido"),
    ({"categories": {}}, "desconocido"),
])
def test_guide_720_present_when_attention_or_unknown(thresholds, status):
    g = build_assistant(2025, _good_report(), thresholds)["guide_720"]
    assert g["status"] == status
    assert g["threshold_eur"] == 50000
    assert g["filing_window"] == {"from": "2026-01-01", "to": "2026-03-31"}
    assert g["points"] == [
        "threshold_per_category", "custody_declared_by_user", "deadline", "repeat_20k", "modelo_721_not_evaluated",
    ]
    assert g["modelo_721"] == {"evaluated": False, "applies": None}
    assert len(g["sources"]) == 3 and all(u.startswith("https://sede.agenciatributaria.gob.es/") for u in g["sources"])


def test_guide_720_lists_only_categories_of_the_step():
    over = {"categories": {"valores": {"exceeds": True}, "cuentas": {"exceeds": False}}}
    assert build_assistant(2025, _good_report(), over)["guide_720"]["categories"] == ["valores"]
    unk = {"categories": {"cuentas": {"exceeds": None}, "valores": {"exceeds": False}}}
    assert build_assistant(2025, _good_report(), unk)["guide_720"]["categories"] == ["cuentas"]
    assert build_assistant(2025, _good_report(), None)["guide_720"]["categories"] == []


def test_guide_720_window_follows_fiscal_year():
    g = build_assistant(2023, _good_report(), None)["guide_720"]
    assert g["filing_window"] == {"from": "2024-01-01", "to": "2024-03-31"}
