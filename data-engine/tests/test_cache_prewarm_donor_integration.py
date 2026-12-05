"""El precalentado llena de verdad la cache del donante (#6867), sin mocks del donante."""

from decimal import Decimal

from app.core import cache_prewarm as cp
from app.models import FinancialFact
from app.services import shared_public_fundamentals as spf
from tests.test_cache_prewarm import factory  # noqa: F401 - fixture compartida


def test_warm_caches_llena_la_cache_del_donante_y_la_ficha_ya_no_consulta(factory, monkeypatch):  # noqa: F811
    with factory() as db:
        db.add(FinancialFact(tenant_id=3, company_id=1, metric="revenue", value=Decimal("1"), unit="USD",
                             period="2025-12-31:FY", fiscal_year=2025, source_type="SEC"))
        db.commit()
    monkeypatch.setattr("app.services.screener_context_metrics._margin_of_safety_cached", lambda db: {})
    cp.warm_caches(factory, top_n=3, max_tenants=1, sleep=lambda s: None)
    assert (1, 1) in spf._donor_cache  # tenant 1 (el que mas sigue), empresa 1

    queries = []
    real = spf._query_donor_tenants_for_facts
    monkeypatch.setattr(spf, "_query_donor_tenants_for_facts",
                        lambda *a, **k: queries.append(a[1]) or real(*a, **k))
    with factory() as db:
        out = spf.select_donor_tenants_for_facts_batch(db, [1], current_tenant_id=1)
    assert out == {1: 3} and queries == []
