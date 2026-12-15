"""13F: helpers puros, etiquetas por cusip y rutas de lectura sin sync (sin red)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx

from app.models.entities import FundManager, ManagerHolding
from app.services import edgartools_ingestion_service
from app.services import manager_holding_ingestion_service as svc
from app.services.manager_holding_ingestion_service import ManagerHoldingIngestionService
from tests.test_manager_holdings import CIK, db  # noqa: F401

CUSIP = "037833100"
NEW_DATE = date(2026, 6, 30)
OLD_DATE = date(2026, 3, 31)


def _row(shares, value, report=NEW_DATE, share_type="SH"):
    return SimpleNamespace(shares=shares, value_usd_thousands=value, report_date=report, share_type=share_type)


def test_decimal_and_date_parsers_reject_garbage():
    assert svc._decimal("") is None
    assert svc._decimal(None) is None
    assert svc._decimal("abc") is None
    assert svc._decimal("1.5") == Decimal("1.5")
    assert svc._date("") is None
    assert svc._date("no-es-fecha") is None
    assert svc._date("2026-06-30T10:00:00") == date(2026, 6, 30)


def test_value_dollars_scales_only_legacy_periods():
    assert svc._value_dollars(SimpleNamespace(value_usd_thousands=None, report_date=NEW_DATE)) is None
    assert svc._value_dollars(SimpleNamespace(value_usd_thousands=5, report_date=None)) is None
    assert svc._value_dollars(_row(1, 5, report=date(2022, 6, 30))) == Decimal(5000)
    assert svc._value_dollars(_row(1, 5, report=date(2022, 12, 31))) == Decimal(5)


def test_implied_split_requires_both_share_ratio_and_price_move():
    before = _row(100, 100_000_000)
    split = _row(200, 100_000_000)  # 2:1 y precio implícito a la mitad
    assert svc.implied_split_ratio(split, before) == 2
    # Duplica posición conservando el precio implícito: no es split.
    assert svc.implied_split_ratio(_row(200, 200_000_000), before) is None
    # Precio implicito movido mucho mas que el split (x8 con 2:1): tampoco.
    assert svc.implied_split_ratio(_row(200, 25_000_000), before) is None
    # Ratio no sencillo.
    assert svc.implied_split_ratio(_row(173, 100_000_000), before) is None
    # Tipos distintos de SH, ceros y valores ausentes.
    assert svc.implied_split_ratio(_row(200, 100_000_000, share_type="PRN"), before) is None
    assert svc.implied_split_ratio(split, _row(100, 100_000_000, share_type="PRN")) is None
    assert svc.implied_split_ratio(_row(0, 1), before) is None
    assert svc.implied_split_ratio(split, _row(None, 1)) is None
    assert svc.implied_split_ratio(_row(200, None), before) is None
    assert svc.implied_split_ratio(_row(200, 0), before) is None


def test_share_change_label_branches():
    base = _row(100, 100_000_000)
    assert svc.share_change_label(_row(150, 1), base) == "increased"
    assert svc.share_change_label(_row(50, 1), base) == "decreased"
    assert svc.share_change_label(_row(100, 1), base) == "unchanged"
    assert svc.share_change_label(_row(200, 100_000_000), base) == "unchanged"  # split
    assert svc.share_change_label(_row(None, 1), base) == "unknown"
    assert svc.share_change_label(_row(-1, 1), base) == "unknown"
    assert svc.share_change_label(_row("NaN", 1), base) == "unknown"
    assert svc.share_change_label(_row(100, 1, share_type="PRN"), base) == "unknown"
    assert svc.share_change_label(_row(100, 1, share_type=None), _row(100, 1, share_type=None)) == "unknown"


def test_coverage_labels():
    assert svc.verification_status(None) is None
    assert svc.verification_status("ok") == "verified"
    assert svc.verification_status("mismatch") == "mismatch"
    assert svc.verification_status("unavailable") == "unavailable"
    assert svc.public_coverage(None) is None
    assert svc.public_coverage("mismatch") == "partial"
    assert svc.public_coverage("ok") == "ok"


def test_snapshot_payload_keeps_contract_and_marks_snapshot():
    payload = svc._snapshot_holdings_payload(
        {
            "cik": CIK,
            "report_date": "2026-06-30",
            "holdings": [
                {"name_of_issuer": "APPLE INC", "cusip": CUSIP, "value_usd_thousands": "10",
                 "ssh_prnamt": "5", "ssh_prnamt_type": "SH", "put_call": ""},
                {"name_of_issuer": "X", "cusip": "1"},
            ],
        }
    )
    assert payload["status"] == "snapshot"
    assert payload["coverage"] == "snapshot"
    assert payload["verification"] == "snapshot_unverified"
    first, second = payload["holdings"]
    assert first["value_usd_thousands"] == 10.0 and first["shares"] == 5.0
    assert first["put_call"] is None and first["accession_number"] is None
    assert second["value_usd_thousands"] is None and second["shares"] is None
    assert payload["errors"] == []
    assert payload["limitations"]
    assert payload["manager"] == svc.REVIEWED_MANAGERS.get(CIK)


def _add_manager(db):
    manager = FundManager(cik=CIK, name="M", last_report_date=NEW_DATE)
    db.add(manager)
    db.commit()
    return manager


def _add(db, manager, period, accession, cusip=CUSIP, shares=100, filing=None, put_call="", cls="COM", undated=False):
    db.add(
        ManagerHolding(
            manager_id=manager.id, accession_number=accession, report_date=period,
            filing_date=None if undated else (filing or period), name_of_issuer="APPLE INC", title_of_class=cls,
            cusip=cusip, value_usd_thousands=Decimal(shares), shares=Decimal(shares),
            share_type="SH", put_call=put_call,
        )
    )
    db.commit()


def test_change_labels_unknown_manager_and_short_history(db):
    service = ManagerHoldingIngestionService()
    assert service.change_labels_for_cusip(db, cik=CIK, cusip=CUSIP) == []
    manager = _add_manager(db)
    _add(db, manager, NEW_DATE, "A-1")
    assert service.change_labels_for_cusip(db, cik=CIK, cusip=CUSIP) == []


def test_change_labels_new_closed_and_changed(db):
    service = ManagerHoldingIngestionService()
    manager = _add_manager(db)
    _add(db, manager, OLD_DATE, "A-OLD", shares=100)
    _add(db, manager, NEW_DATE, "A-NEW", shares=130)
    assert service.change_labels_for_cusip(db, cik=CIK, cusip=CUSIP) == ["increased"]
    assert service.change_labels_for_cusip(db, cik=CIK, cusip="999999999") == []
    # Posicion nueva: el cusip solo existe en el ultimo periodo.
    _add(db, manager, NEW_DATE, "A-NEW", cusip="111111111", shares=5)
    assert service.change_labels_for_cusip(db, cik=CIK, cusip="111111111") == ["new"]
    # Posicion cerrada: solo existia en el periodo anterior.
    _add(db, manager, OLD_DATE, "A-OLD", cusip="222222222", shares=5)
    assert service.change_labels_for_cusip(db, cik=CIK, cusip="222222222") == ["closed"]


def test_change_labels_use_latest_amendment_and_skip_puts(db):
    service = ManagerHoldingIngestionService()
    manager = _add_manager(db)
    _add(db, manager, OLD_DATE, "A-OLD", shares=100)
    _add(db, manager, NEW_DATE, "A-BASE", shares=100, filing=date(2026, 8, 1))
    # La enmienda (filing posterior) sustituye al base y retira la posicion.
    _add(db, manager, NEW_DATE, "A-AMEND", cusip="333333333", shares=1, filing=date(2026, 8, 20))
    assert service.change_labels_for_cusip(db, cik=CIK, cusip=CUSIP) == ["closed"]
    _add(db, manager, NEW_DATE, "A-AMEND", cusip="444444444", shares=1, filing=date(2026, 8, 20), put_call="Put")
    assert service.change_labels_for_cusip(db, cik=CIK, cusip="444444444") == []


def test_latest_holdings_serves_snapshot_or_unavailable_without_sync(db, monkeypatch):
    service = ManagerHoldingIngestionService()
    monkeypatch.setattr(
        edgartools_ingestion_service, "refresh_13f_from_edgartools",
        lambda cik: {"status": "ok", "cik": cik, "holdings": [], "report_date": "2026-06-30"},
    )
    assert service.latest_holdings(db, cik=CIK)["status"] == "snapshot"
    monkeypatch.setattr(
        edgartools_ingestion_service, "refresh_13f_from_edgartools",
        lambda cik: {"status": "unavailable"},
    )
    result = service.latest_holdings(db, cik=CIK)
    assert result["status"] == "unavailable" and result["holdings"] == []


def test_sync_without_filings_marks_unavailable(db):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"filings": {"recent": {
            "accessionNumber": [], "form": [], "reportDate": [], "filingDate": [], "primaryDocument": []}}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    result = ManagerHoldingIngestionService(client=client).sync_manager(db, cik=CIK)
    assert result["status"] == "unavailable" and result["reason"] == "no 13F-HR filings found"
    assert db.query(FundManager).one().coverage == "unavailable"
    assert db.query(ManagerHolding).count() == 0



def test_snapshot_payload_scales_thousands_filers_like_ingestion():
    # Gestor que sigue declarando en miles tras 2022-12-31 (precio implícito
    # mediano < 1 USD/acción): la vía snapshot debe servir dólares, igual
    # que la ingesta persistida, no el valor crudo 1000x por debajo.
    rows = [
        {
            "name_of_issuer": f"EMISOR {i}",
            "title_of_class": "COM",
            "cusip": f"00000000{i}",
            "value_usd_thousands": "5000",
            "ssh_prnamt": "100000",
            "ssh_prnamt_type": "SH",
            "put_call": "",
            "investment_discretion": "SOLE",
        }
        for i in range(4)
    ]
    payload = svc._snapshot_holdings_payload(
        {"cik": CIK, "report_date": "2026-06-30", "holdings": rows}
    )
    assert {h["value_usd_thousands"] for h in payload["holdings"]} == {5_000_000.0}
