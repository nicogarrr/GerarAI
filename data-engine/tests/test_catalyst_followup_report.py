"""Informe de seguimiento de catalizadores: clases, frontera de fecha, citas y solo lectura."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal, init_db
from app.models import Company, Document, FinancialFact, Tenant, ThesisVersion
from app.models.entities import DividendRecord
from app.services import catalyst_followup_report as mod
from app.services.catalyst_followup_report import catalyst_followup_report, classify_item

TODAY = date(2026, 12, 7)


def test_vocabulario_de_clases_exacto():
    assert mod.CLASSES == (
        "sin_fecha", "fecha_ilegible", "futuro", "anuncio_oficial",
        "vencido_con_candidata", "vencido_sin_evidencia",
    )


@pytest.mark.parametrize("item,evidence,expected", [
    ({"label": "x"}, None, "sin_fecha"),
    ({"label": "x", "date": ""}, None, "sin_fecha"),
    ({"label": "x", "date": None}, None, "sin_fecha"),
    ("texto", None, "sin_fecha"),
    ({"date": "no-es-fecha"}, None, "fecha_ilegible"),
    ({"date": "2026-12-07", "source": "earnings_calendar"}, None, "futuro"),  # hoy = futuro
    ({"date": "2026-12-06", "source": "earnings_calendar"}, None, "vencido_sin_evidencia"),  # ayer = vencido
    ({"date": "2026-12-06", "source": "earnings_calendar"}, [{"x": 1}], "vencido_con_candidata"),
    ({"date": "2026-12-08", "source": "earnings_calendar"}, [{"x": 1}], "futuro"),
    ({"date": "2020-01-01", "source": "official_catalyst"}, [{"x": 1}], "anuncio_oficial"),
])
def test_classify_item(item, evidence, expected):
    assert classify_item(item, today=TODAY, evidence=evidence) == expected


def _tenant(db, label):
    t = Tenant(external_id=f"{label}-{uuid4().hex[:8]}", name=label, status="active")
    db.add(t)
    db.flush()
    return t.id


def _company(db):
    c = Company(ticker=f"CF{uuid4().hex[:5].upper()}", name="E", exchange="NASDAQ", currency="USD",
                sector="T", industry="T", company_type="standard", valuation_model="standard_dcf")
    db.add(c)
    db.flush()
    return c


def _tv(company_id, tenant_id, items, status="published", n=1):
    return ThesisVersion(company_id=company_id, tenant_id=tenant_id, version=n, status=status,
                         thesis_markdown="t", executive_summary="s", catalysts=items)


def test_informe_en_bd_clases_citas_tenant_y_solo_lectura():
    init_db()
    with SessionLocal() as db:
        t1, t2 = _tenant(db, "cf1"), _tenant(db, "cf2")
        co = _company(db)
        db.add_all([
            Document(company_id=co.id, tenant_id=t1, title="10-Q Q3", source_type="SEC",
                     source_url="https://sec.example/q3", published_at=datetime(2026, 11, 5, 12, tzinfo=UTC)),
            Document(company_id=co.id, tenant_id=t1, title="Press release", source_type="IR",
                     published_at=datetime(2026, 11, 5, 12, tzinfo=UTC)),
            DividendRecord(company_id=co.id, tenant_id=t1, ex_date=date(2026, 10, 20), amount=Decimal("0.5")),
            DividendRecord(company_id=co.id, tenant_id=t2, ex_date=date(2026, 9, 1), amount=Decimal("0.7")),
        ])
        db.add_all([
            _tv(co.id, t1, [
                {"label": "Resultados", "date": "2026-11-04", "source": "earnings_calendar"},  # 10-Q +1d
                {"label": "Resultados lejanos", "date": "2026-02-01", "source": "earnings_calendar"},
                {"label": "Resultados IR", "date": "2026-11-04", "source": "ir_announcement"},
                {"label": "Ex-div", "date": "2026-10-21", "source": "dividend_calendar"},  # +1d
                {"label": "Ex-div sin", "date": "2026-09-01", "source": "dividend_calendar"},  # solo t2
                {"label": "Prox", "date": "2027-01-10", "source": "earnings_calendar"},
                {"label": "Oficial", "date": "2026-01-01", "source": "official_catalyst"},
                {"label": "Sin fecha"},
                {"label": "Mala", "date": "31/12/2026"},
                {"label": "Sin fuente", "date": "2026-03-01"},
            ]),
            _tv(co.id, t1, [{"label": "borrador", "date": "2026-01-01", "source": "earnings_calendar"}],
                status="draft", n=2),
            _tv(co.id, t2, [{"label": "otro tenant", "date": "2026-01-01", "source": "earnings_calendar"}], n=3),
        ])
        db.commit()
    with SessionLocal() as db:
        db.info["tenant_id"] = t1
        before = {m: db.scalar(select(func.count()).select_from(m)) for m in (ThesisVersion, Document, DividendRecord, FinancialFact)}
        rep = catalyst_followup_report(db, today=TODAY)
        assert rep["tesis"] == 1 and rep["tesis_con_catalizadores"] == 1 and rep["items"] == 10
        assert rep["por_clase"] == {
            "sin_fecha": 1, "fecha_ilegible": 1, "futuro": 1, "anuncio_oficial": 1,
            "vencido_con_candidata": 3, "vencido_sin_evidencia": 3,
        }
        cand = rep["ejemplos"]["vencido_con_candidata"]
        assert [c["label"] for c in cand] == ["Resultados", "Resultados IR", "Ex-div"]
        assert cand[0]["candidatas"][0]["tipo"] == "documento_sec"
        assert cand[0]["candidatas"][0]["url"] == "https://sec.example/q3"
        assert cand[2]["candidatas"][0]["tipo"] == "dividend_record"
        assert rep["fechas"]["min"] == "2026-01-01" and rep["fechas"]["max"] == "2027-01-10"
        assert rep["por_fuente"]["N/D"]["vencido_sin_evidencia"] == 1  # item sin fuente
        # sin cambios en BD
        db.rollback()
        after = {m: db.scalar(select(func.count()).select_from(m)) for m in (ThesisVersion, Document, DividendRecord, FinancialFact)}
        assert before == after


def test_ventana_de_resultados_frontera_exacta():
    item = {"date": "2026-11-10", "source": "earnings_calendar"}
    due = date(2026, 11, 10)
    pool = {"documentos": [], "hechos": [], "dividendos": []}
    for d, ok in [("2026-11-07", True), ("2026-11-06", False), ("2026-11-24", True), ("2026-11-25", False)]:
        pool["hechos"] = [{"tipo": "financial_fact_filed", "fecha": d}]
        assert bool(mod._candidates(item, due, pool)) is ok, d
    assert mod._candidates({"date": "2026-11-10", "source": "official_catalyst"}, due,
                           {**pool, "hechos": [{"fecha": "2026-11-10"}]}) == []


def test_ventana_de_dividendos_frontera_exacta_y_estimada():
    due = date(2026, 11, 10)
    for estimated, span in [(False, 3), (True, 7)]:
        item = {"date": "2026-11-10", "source": "dividend_calendar", "estimated": estimated}
        for off, ok in [(-span, True), (-span - 1, False), (span, True), (span + 1, False)]:
            d = date.fromordinal(due.toordinal() + off).isoformat()
            pool = {"documentos": [], "hechos": [], "dividendos": [{"fecha": d}]}
            assert bool(mod._candidates(item, due, pool)) is ok, (estimated, off)
    # un dividendo no es candidata de un item de resultados y viceversa
    pool = {"documentos": [], "hechos": [{"fecha": "2026-11-10"}], "dividendos": [{"fecha": "2026-11-10"}]}
    assert mod._candidates({"source": "dividend_cadence"}, due, pool) == pool["dividendos"]
    assert mod._candidates({"source": "earnings_cadence"}, due, pool) == pool["hechos"]


def test_solo_cuentan_hechos_sec_reportados_y_el_filtro_explicito_de_tenant():
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from app.core.database import _scope_tenant_queries

    init_db()
    with SessionLocal() as db:
        t1, t2 = _tenant(db, "cs1"), _tenant(db, "cs2")
        co = _company(db)
        db.add_all([
            Document(company_id=co.id, tenant_id=t1, title="10-Q falso", source_type="IR",
                     published_at=datetime(2026, 11, 10, tzinfo=UTC)),
            FinancialFact(company_id=co.id, tenant_id=t1, metric="m", value=Decimal(1), period="Q",
                          source_type="manual", is_reported=True, filed=date(2026, 11, 10)),
            FinancialFact(company_id=co.id, tenant_id=t1, metric="m2", value=Decimal(1), period="Q",
                          source_type="SEC", is_reported=False, filed=date(2026, 11, 10)),
            _tv(co.id, t1, [
                {"label": "a", "date": "2026-11-10", "source": "earnings_calendar"},
                {"label": "lejos", "date": "2031-01-01", "source": "earnings_calendar"},
            ]),
            _tv(co.id, t2, [{"label": "b", "date": "2026-11-10", "source": "earnings_calendar"}], n=2),
        ])
        db.commit()
    event.remove(Session, "do_orm_execute", _scope_tenant_queries)
    try:
        with SessionLocal() as db:
            db.info["tenant_id"] = t1
            rep = catalyst_followup_report(db, today=TODAY)
    finally:
        event.listen(Session, "do_orm_execute", _scope_tenant_queries)
    assert rep["items"] == 2 and rep["tesis"] == 1
    assert rep["por_clase"]["vencido_sin_evidencia"] == 1 and rep["por_clase"]["vencido_con_candidata"] == 0
    assert rep["fechas"]["a_mas_de_800_dias"] == 1


def test_frontera_800_dias():
    init_db()
    with SessionLocal() as db:
        t1 = _tenant(db, "cf800")
        co = _company(db)
        d800 = date.fromordinal(TODAY.toordinal() + 800).isoformat()
        d801 = date.fromordinal(TODAY.toordinal() + 801).isoformat()
        db.add(_tv(co.id, t1, [{"label": "a", "date": d800, "source": "earnings_calendar"},
                               {"label": "b", "date": d801, "source": "earnings_calendar"}]))
        db.commit()
    with SessionLocal() as db:
        db.info["tenant_id"] = t1
        assert catalyst_followup_report(db, today=TODAY)["fechas"]["a_mas_de_800_dias"] == 1
