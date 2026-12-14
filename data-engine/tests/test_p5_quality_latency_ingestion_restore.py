"""P5: registro de calidad, identidad canonica, discrepancias, presupuestos
de latencia, supervision de ingestas y drills de restauracion.

Reglas que se fijan: ausente nunca es cero, una sola fuente no verifica,
una carga incompleta no es exito y un pilar sin drill medido no es ok.
"""
from datetime import UTC, datetime, timedelta

from app.core.latency_budgets import budget_for_route, evaluate_latency
from app.services.data_quality_registry import (
    canonical_identity,
    company_quality_registry,
    ingestion_supervision,
    provider_discrepancies,
    restore_drill_status,
)

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def test_canonical_identity_valid_isin_is_the_key():
    ident = canonical_identity(
        ticker="aapl", isin="US0378331005", exchange="NASDAQ", currency="usd"
    )
    assert ident["key"] == "isin:US0378331005"
    assert ident["complete"] is True
    assert ident["issues"] == []


def test_canonical_identity_invalid_isin_is_declared_not_used():
    ident = canonical_identity(ticker="X", isin="US0378331006")
    assert ident["isin"] is None
    assert "ISIN invalido" in ident["issues"]
    assert ident["key"].startswith("ticker:X|")


def test_canonical_identity_missing_fields_are_issues_not_invented():
    ident = canonical_identity(ticker=None)
    assert ident["key"] is None
    assert ident["complete"] is False


def test_provider_discrepancy_excludes_absent_never_zero():
    rows = provider_discrepancies(
        [
            {"provider": "a", "metric": "revenue", "period": "2025", "unit": "EUR", "value": 100},
            {"provider": "b", "metric": "revenue", "period": "2025", "unit": "EUR", "value": 110},
            {"provider": "c", "metric": "revenue", "period": "2025", "unit": "EUR", "value": None},
        ]
    )
    assert rows[0]["status"] == "discrepancy"
    assert rows[0]["values"] == [100.0, 110.0]


def test_single_provider_is_unverified_not_agree():
    rows = provider_discrepancies(
        [{"provider": "a", "metric": "eps", "period": "2025", "unit": "EUR", "value": 2}]
    )
    assert rows[0]["status"] == "unverified"
    assert rows[0]["spread_pct"] is None


def test_company_registry_coverage_none_without_layers():
    registry = company_quality_registry(
        [
            {
                "ticker": "AAPL",
                "isin": "US0378331005",
                "exchange": "NASDAQ",
                "currency": "USD",
                "layers": {"Fundamentales": "available", "Precios": "stale"},
            },
            {"ticker": "ZZZ", "layers": {}},
        ]
    )
    assert registry["companies"][0]["status"] == "stale"
    assert registry["companies"][0]["coverage_pct"] == 100.0
    assert registry["companies"][1]["status"] == "unknown"
    assert registry["companies"][1]["coverage_pct"] is None


def test_latency_budget_no_data_is_none_not_zero():
    result = evaluate_latency([], 2000)
    assert result["status"] == "no_data"
    assert result["p95_ms"] is None


def test_latency_budget_breach_by_p95():
    result = evaluate_latency([100] * 18 + [9000, 9000], 2000)
    assert result["status"] == "breach"
    assert result["p95_ms"] == 9000.0
    assert result["over_budget_pct"] == 10.0


def test_latency_budget_by_route_prefix():
    assert budget_for_route("GET /api/data-health") == 2000
    assert budget_for_route("/api/chat/stream") == 30000
    assert budget_for_route("/api/otra") == 5000


def test_ingestion_incomplete_declares_recovery():
    result = ingestion_supervision(
        [
            {
                "source": "sec",
                "last_attempt": (NOW - timedelta(hours=9)).isoformat(),
                "last_success": (NOW - timedelta(days=2)).isoformat(),
                "errors": 0,
                "cursor": "abc",
            },
            {"source": "rss", "last_attempt": None, "last_success": None, "errors": 0},
        ],
        now=NOW,
    )
    assert result["ingestions"][0]["status"] == "incomplete"
    assert result["ingestions"][0]["recovery"] == "resume_from_cursor"
    assert result["ingestions"][1]["status"] == "never_run"


def test_ingestion_recent_attempt_is_not_incomplete_yet():
    result = ingestion_supervision(
        [
            {
                "source": "sec",
                "last_attempt": (NOW - timedelta(minutes=30)).isoformat(),
                "last_success": (NOW - timedelta(days=1)).isoformat(),
                "errors": 0,
            }
        ],
        now=NOW,
    )
    assert result["ingestions"][0]["status"] == "running_or_unknown"


def test_restore_drill_unknown_and_overdue_never_ok():
    result = restore_drill_status(
        [
            {"pillar": "mongo", "last_verified_restore": None},
            {
                "pillar": "garage",
                "last_verified_restore": (NOW - timedelta(days=100)).isoformat(),
            },
            {
                "pillar": "postgres",
                "last_verified_restore": (NOW - timedelta(days=3)).isoformat(),
            },
        ],
        now=NOW,
    )
    statuses = {row["pillar"]: row["status"] for row in result["pillars"]}
    assert statuses == {"mongo": "unknown", "garage": "overdue", "postgres": "ok"}
