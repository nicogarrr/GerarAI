"""Catalizadores: cadencia de informes periodicos a partir de FinancialFact.filed.

Las empresas con solo documentos «8-K» y «SEC XBRL facts» (sin titulos 10-Q/10-K) quedaban con
catalysts=[] y la decision incompleta. La fecha de filing de sus hechos reportados es dato real.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from app.models import FinancialFact
from tests.test_catalyst_inference_6298 import TODAY, d, env  # noqa: F401


def _fact(env, days_ago, *, reported=True, company_id=None, metric="revenue", tenant=None, source="SEC"):  # noqa: F811
    env.db.add(FinancialFact(
        tenant_id=tenant or env.tenant_id, company_id=company_id or env.company.id, metric=metric,
        value=Decimal("1"), period="Q", is_reported=reported, source_type=source,
        filed=d(-days_ago) if days_ago is not None else None))
    env.db.commit()


def test_filing_dates_of_reported_facts_give_an_estimated_periodic_report(env):  # noqa: F811
    _fact(env, 100)
    _fact(env, 10, metric="net_income")
    [item] = env.catalysts()
    assert item["source"] == "financial_facts_filing_cadence"
    assert item["estimated"] is True
    assert item["label"] == "Próximo informe periódico (estimado)"
    assert item["date"] == (d(-10) + timedelta(days=90)).isoformat()
    assert item["date"] > TODAY.isoformat()


def test_unreported_undated_old_or_other_company_facts_give_nothing(env):  # noqa: F811
    _fact(env, 10, reported=False)
    _fact(env, None)
    _fact(env, 401)  # fuera de los 400 dias (mutante: >= -> >)
    assert env.catalysts() == []


def test_old_report_still_rolls_forward_inside_the_400_day_window(env):  # noqa: F811
    _fact(env, 400)  # 400 d + 5 trimestres de 90 d = 50 d en el futuro: estimacion valida
    [item] = env.catalysts()
    assert item["date"] == (d(-400) + timedelta(days=450)).isoformat()


def test_facts_from_another_tenant_are_readable_like_documents(env):  # noqa: F811
    env.db.info["tenant_id"] = env.other_id
    _fact(env, 20, tenant=env.other_id)
    env.db.info["tenant_id"] = env.tenant_id
    assert [c["source"] for c in env.catalysts()] == ["financial_facts_filing_cadence"]


def test_sec_documents_cadence_wins_over_facts_and_real_dates_suppress_it(env):  # noqa: F811
    _fact(env, 10)
    env.sec_quarters(270, 180, 90)
    assert [c["source"] for c in env.catalysts()] == ["sec_filing_cadence"]
    from app.models.entities import EarningsDate
    env.db.add(EarningsDate(ticker="INFR", event_date=d(20), source="real", source_label="Y"))
    env.db.commit()
    assert [c["source"] for c in env.catalysts()] == ["earnings_calendar"]


def test_non_sec_facts_never_decide_a_date_even_from_another_tenant(env):  # noqa: F811
    env.db.info["tenant_id"] = env.other_id
    _fact(env, 20, tenant=env.other_id, source="manual")
    _fact(env, 20, tenant=env.other_id, source="seed", metric="net_income")
    env.db.info["tenant_id"] = env.tenant_id
    _fact(env, 20, source="manual", metric="assets")  # ni siquiera el propio tenant: solo SEC
    assert env.catalysts() == []


def test_facts_of_another_company_never_count(env):  # noqa: F811
    from app.models import Company

    other = Company(ticker="OTRA", name="Otra", exchange="NYSE", currency="USD", sector="T", industry="T",
                    company_type="stock", valuation_model="dcf", special_sources=[], special_risks=[],
                    factor_tags=[])
    env.db.add(other)
    env.db.flush()
    _fact(env, 10, company_id=other.id)  # SEC, reportado, reciente: pero de otra empresa
    assert env.catalysts() == []


def test_future_filed_dates_are_ignored_and_today_is_included(env):  # noqa: F811
    _fact(env, -5)  # filed = hoy+5: no es un informe ya publicado
    assert env.catalysts() == []
    _fact(env, 0)  # filed = hoy: cuenta (borde <=)
    [item] = env.catalysts()
    assert item["date"] == (TODAY + timedelta(days=90)).isoformat()
