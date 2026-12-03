"""Etiqueta de "Próximos resultados" en la tesis viva: firme solo con fecha confirmada.

Cubre los dos caminos que la emiten (evidencia y fallback a la tabla
EarningsDate) y la propagacion de ``confirmed`` desde el calendario NASDAQ.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.services.thesis_evidence_service import ThesisEvidenceService
from tests.test_thesis_catalysts_edges_6269 import TODAY, env  # noqa: F401  (fixture)

FIRM = "Próximos resultados"
ESTIMATED = "Próximos resultados (estimado)"
CASES = [(True, FIRM), (False, ESTIMATED), (None, ESTIMATED)]


@pytest.mark.parametrize(("confirmed", "label"), CASES)
def test_evidence_path_label_follows_confirmed(env, confirmed, label):  # noqa: F811
    earnings = {"status": "ok", "next_date": "2031-01-15"}
    if confirmed is not None:
        earnings["confirmed"] = confirmed
    cats = env.catalysts({"sources": {"earnings": earnings}})
    item = next(c for c in cats if c["source"] == "earnings_calendar")
    assert item["label"] == label
    assert item.get("confirmed") is confirmed if confirmed is not None else "confirmed" not in item


@pytest.mark.parametrize(("confirmed", "label"), CASES)
def test_db_fallback_label_follows_confirmed(env, confirmed, label):  # noqa: F811
    env.earnings(10, confirmed=confirmed)
    cats = env.catalysts()
    item = next(c for c in cats if c["source"] == "earnings_calendar")
    assert item["label"] == label
    assert item["date"] == (TODAY + timedelta(days=10)).isoformat()
    assert item.get("confirmed") is confirmed if confirmed is not None else "confirmed" not in item


def test_nasdaq_block_does_not_invent_confirmation(env):  # noqa: F811
    company = env.company
    service = ThesisEvidenceService()
    service._fetch_earnings = lambda: {"events": [{"symbol": company.ticker, "date": "2031-01-15"}]}
    result = service._collect_earnings(env.db, company)
    assert result["status"] == "ok" and result["confirmed"] is None


def test_nasdaq_block_propagates_confirmed_when_payload_has_it(env):  # noqa: F811
    company = env.company
    service = ThesisEvidenceService()
    service._fetch_earnings = lambda: {
        "events": [{"symbol": company.ticker, "date": "2031-01-15", "confirmed": True}]
    }
    assert service._collect_earnings(env.db, company)["confirmed"] is True
