"""13F: valores frontera exactos de split, unidades y accession vigente (sin red)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.services import manager_holding_ingestion_service as svc
from app.services.manager_holding_ingestion_service import ManagerHoldingIngestionService
from tests.test_manager_holdings import CIK, db  # noqa: F401
from tests.test_manager_holdings_helpers import CUSIP, NEW_DATE, OLD_DATE, _add, _add_manager


def _row(shares, report=NEW_DATE):
    # Mismo valor en ambos lados: el precio implicito se mueve justo el ratio de acciones.
    return SimpleNamespace(shares=shares, value_usd_thousands=100_000_000, report_date=report, share_type="SH")


@pytest.mark.parametrize(
    ("now", "before", "label"),
    [
        (150, 100, "unchanged"),  # 3:2 exacto es el minimo: split
        (100, 150, "unchanged"),  # y su inverso 2:3
        (149, 100, "increased"),  # justo por debajo del minimo
        (5000, 100, "unchanged"),  # 50:1, numerador maximo: split
        (5100, 100, "increased"),  # 51:1 ya no
        (700, 400, "unchanged"),  # 7:4, denominador 4 (maximo): split
        (900, 500, "increased"),  # 9:5, denominador 5 ya no
        (100, 5000, "unchanged"),  # 1:50
        (100, 5100, "decreased"),
    ],
)
def test_split_boundaries_are_exact(now, before, label):
    assert svc.share_change_label(_row(now), _row(before)) == label


def test_split_price_tolerance_upper_edge_is_inclusive():
    before = SimpleNamespace(shares=100, value_usd_thousands=300_000_000, report_date=NEW_DATE, share_type="SH")

    def now(value):
        return SimpleNamespace(shares=200, value_usd_thousands=value, report_date=NEW_DATE, share_type="SH")

    # 2:1 => precio esperado x2; con tolerancia x1,5 el borde superior es x3 exacto (incluido).
    assert svc.implied_split_ratio(now(200_000_000), before) == 2
    assert svc.implied_split_ratio(now(195_000_000), before) is None


def _unit(shares):
    return SimpleNamespace(shares=shares, value_usd_thousands=1, report_date=NEW_DATE, share_type="SH")


def test_zero_shares_is_a_real_figure_not_unknown():
    assert svc.share_change_label(_unit(0), _unit(100)) == "decreased"
    assert svc.share_change_label(_unit(100), _unit(0)) == "increased"
    assert svc.share_change_label(_unit(0), _unit(0)) == "unchanged"


def _rows(*pairs):
    return [SimpleNamespace(accession_number=acc, filing_date=filed) for acc, filed in pairs]


def test_latest_accession_rules():
    d1, d2, d3 = date(2026, 8, 1), date(2026, 8, 10), date(2026, 8, 20)
    # Gana la fecha de filing mas reciente.
    assert svc._latest_accession(_rows(("A", d1), ("B", d2))) == "B"
    assert svc._latest_accession(_rows(("B", d1), ("A", d2))) == "A"
    # Una accession cuenta con la fecha MAS reciente de sus filas.
    assert svc._latest_accession(_rows(("X", d1), ("X", d3), ("Y", d2))) == "X"
    # Una fecha ausente pierde frente a cualquier fecha real, en cualquier orden.
    assert svc._latest_accession(_rows(("Z", None), ("A", d1))) == "A"
    assert svc._latest_accession(_rows(("A", d1), ("Z", None))) == "A"
    # Empate de fecha: gana la accession mayor; sin fechas, tambien.
    assert svc._latest_accession(_rows(("A-1", d1), ("A-2", d1))) == "A-2"
    assert svc._latest_accession(_rows(("A-2", d1), ("A-1", d1))) == "A-2"
    assert svc._latest_accession(_rows(("A-1", None), ("A-2", None))) == "A-2"


def test_change_labels_amendment_with_missing_filing_date_and_ties(db):
    service = ManagerHoldingIngestionService()
    manager = _add_manager(db)
    _add(db, manager, OLD_DATE, "OLD", cusip="555555555", shares=100)
    # Base sin fecha de filing con el cusip; la enmienda con fecha no lo trae: manda la enmienda.
    _add(db, manager, NEW_DATE, "BASE", cusip="555555555", shares=100, filing=None, undated=True)
    _add(db, manager, NEW_DATE, "AMEND", cusip="666666666", shares=1, filing=date(2026, 7, 1))
    assert service.change_labels_for_cusip(db, cik=CIK, cusip="555555555") == ["closed"]
    # Empate de fecha entre dos accessions: gana la mayor.
    _add(db, manager, OLD_DATE, "OLD", cusip=CUSIP, shares=100)
    _add(db, manager, NEW_DATE, "T-1", cusip=CUSIP, shares=100, filing=date(2026, 8, 20))
    _add(db, manager, NEW_DATE, "T-2", cusip="777777777", shares=1, filing=date(2026, 8, 20))
    # T-1 y T-2 empatan (08-20) y superan a AMEND (01-07): gana T-2, sin el cusip => cerrado.
    assert service.change_labels_for_cusip(db, cik=CIK, cusip=CUSIP) == ["closed"]
