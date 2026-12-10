"""Barrido de TODAS las rutas POST contra el tier del limite (rate_limit._tier_for).

El tope diario de cuentas nuevas (app/core/new_account_quota.py) y el limite por
minuto caro solo cubren las rutas del tier "expensive". Un endpoint POST nuevo que
llame a un LLM y caiga en "standard" se salta ambos. Este test obliga a clasificar
cada POST: o es "expensive", o esta en NO_LLM_REVIEWED (revisada a mano: no gasta
LLM ni proveedor de pago en la peticion).

Si este test falla con una ruta nueva:
  - llama a un LLM, a un agente o a un servicio de pago -> anade su final de ruta a
    EXPENSIVE_PATH_SUFFIXES (o marcador) en app/core/rate_limit.py;
  - no lo hace -> anadela aqui, con la razon en el PR.

Casos revisados a proposito en standard:
  - /api/thesis/{ticker}/audio: sidecar TTS local (Piper), EUR 0, idempotente.
  - /api/news/.../translation*, translate-headline: proveedor gratuito y cache; tope diario propio para cuentas nuevas (is_news_translation_path).
  - /api/thesis/generate* no entra aqui: es expensive y tiene su propio cupo.
"""

from __future__ import annotations

from app.core.rate_limit import _tier_for
from main import app

NO_LLM_REVIEWED = frozenset(
    {
        "/api/alerts",
        "/api/alerts/push/subscriptions",
        "/api/alerts/push/subscriptions/remove",
        "/api/alerts/rules/evaluate",
        "/api/alerts/telegram-link",
        "/api/alerts/telegram-link/{challenge_id}/confirm",
        "/api/alerts/{alert_id}/action",
        "/api/cache/invalidate/all",
        "/api/cache/invalidate/dca",
        "/api/cache/invalidate/market-data",
        "/api/cache/invalidate/portfolio",
        "/api/cache/stats/reset",
        "/api/calendar/feed",
        "/api/client-errors",  # revisada: guarda un error del navegador en error_events (redactado, sin LLM ni pago)
        "/api/companies/ensure",
        "/api/companies/{ticker}/decision-journal",
        "/api/companies/{ticker}/decision-lessons/propose",
        "/api/companies/{ticker}/decision-lessons/{lesson_id}/action",
        "/api/companies/{ticker}/driver-assumptions",
        "/api/companies/{ticker}/expectation-reality/review",
        "/api/companies/{ticker}/inferred-inputs",
        "/api/companies/{ticker}/kpi-registry/sync",
        "/api/companies/{ticker}/management-credibility/import-call-claims",
        "/api/companies/{ticker}/management-credibility/promises",
        "/api/companies/{ticker}/management-credibility/reconcile",
        "/api/companies/{ticker}/metrics/refresh",
        "/api/companies/{ticker}/moat/refresh",
        "/api/companies/{ticker}/peers/comparison/refresh",
        "/api/companies/{ticker}/red-team",
        "/api/companies/{ticker}/refresh/esef",
        "/api/companies/{ticker}/thesis-5y/recalcular",
        "/api/companies/{ticker}/thesis-arguments",  # revisada: estado y prueba medible de argumentos bull/bear; solo DB, sin LLM ni pago
        "/api/corporate-actions",
        "/api/corporate-actions/splits/sync",
        "/api/corporate-actions/{action_id}/apply",
        "/api/data-health/shorts/{ticker}/refresh",
        "/api/earnings/{ticker}/run",
        "/api/knowledge-graph/sync",
        "/api/knowledge-rag/sources",
        "/api/knowledge/collections",
        "/api/knowledge/collections/defaults",
        "/api/knowledge/corpus/ingest-async",
        "/api/knowledge/principles/{principle_id}/action",
        "/api/knowledge/thesis-sync/{job_id}/retry",  # revisada: reintenta un job failed; con CAVAAI_ENABLE_VECTOR_INGEST=1 llega a RAGIndex.ingest_knowledge_document, pero el embedding es SentenceTransformer LOCAL (MiniLM/e5-large en la VM), y Qdrant y el object store (Garage) son contenedores propios: 0 EUR, sin API externa
        "/api/market/quotes/batch",
        "/api/memory/claims",
        "/api/memory/claims/{claim_id}/evidence",
        "/api/memory/memory-items",
        "/api/memory/research-sessions",
        "/api/memory/thesis/changes",
        "/api/memory/thesis/{ticker}/versions/{thesis_version_id}/sections",
        "/api/news/ingest",
        "/api/news/manual",
        "/api/news/translate-headline",
        "/api/news/{event_id}/translation",
        "/api/news/{event_id}/translation/summary",
        "/api/options/monte-carlo",  # revisada: simulacion GBM local, sin red ni LLM (options_mc.py)
        "/api/ownership/managers/sync-async",
        "/api/paper-trading/proposals",
        "/api/paper-trading/proposals/{proposal_id}/close",
        "/api/paper-trading/refresh",
        "/api/plan/contributions",
        "/api/portfolio",
        "/api/portfolio/",
        "/api/portfolio/add",
        "/api/portfolio/dividends/sync",
        "/api/portfolio/fx-rates",
        "/api/portfolio/image/confirm",
        "/api/portfolio/image/preview",
        "/api/portfolio/image/review",
        "/api/portfolio/import/commit",
        "/api/portfolio/import/file",
        "/api/portfolio/import/ibkr",
        "/api/portfolio/import/ibkr/csv",
        "/api/portfolio/import/ibkr/xml",
        "/api/portfolio/import/preview",
        "/api/portfolio/snapshots/capture",
        "/api/portfolio/transactions",
        "/api/portfolio/transactions/batch",
        "/api/portfolio/what-if",  # revisada: simulador what-if deterministico (matematicas de cartera), sin LLM ni pago
        "/api/propicks/prices/refresh",
        "/api/propicks/radar/scan",
        "/api/propicks/runs",
        "/api/propicks/snapshots",
        "/api/reviews/contradictions/scan",
        "/api/screeners/custom-metrics",
        "/api/screeners/run",
        "/api/screeners/screens",
        "/api/screeners/screens/{screen_id}/run",
        "/api/search",
        "/api/settings/ibkr/sync",
        "/api/sources/documents/index/rebuild",
        "/api/sources/documents/ingest-file",
        "/api/sources/documents/ingest-url",
        "/api/sources/documents/{document_id}/analyze",
        "/api/sources/kpi-candidates/{candidate_id}/action",
        "/api/sources/transcripts/import-text",
        "/api/taxes/report/{fiscal_year}/preview",
        "/api/taxes/report/{fiscal_year}/regenerate",
        "/api/telegram/link-proof",
        "/api/thesis/comments/{comment_id}/follow",
        "/api/thesis/comments/{comment_id}/moderate",
        "/api/thesis/comments/{comment_id}/report",
        "/api/thesis/{ticker}/approve",
        "/api/thesis/{ticker}/audio",
        "/api/thesis/{ticker}/comment",
        "/api/thesis/{ticker}/graph/refresh",
        "/api/thesis/{ticker}/inputs",
        "/api/thesis/{ticker}/share",
        "/api/watchlist",
        "/api/watchlist/dca-signals/evaluate-async",
        "/api/work-products/generate",
        "/api/workflows/{name}/decide",
    }
)

# Rutas POST que gastan cuota de proveedor de pago o disparan envios: #7116 las pasa a
# "expensive" a proposito (limite por minuto caro y tope diario de cuentas nuevas). No
# son "sin LLM revisadas": se fijan aqui con aserciones propias para que volver a
# standard sea un cambio visible.
EXPENSIVE_PROVIDER_ROUTES = frozenset(
    {
        "/api/alerts/{alert_id}/dispatch",
        "/api/companies/verify-identity",
        "/api/companies/{ticker}/refresh/fmp",
        "/api/companies/{ticker}/refresh/sec",
        "/api/companies/{ticker}/refresh/wacc",
        "/api/companies/{ticker}/refresh/yahoo-fundamentals",
        "/api/ownership/managers/sync",
        "/api/ownership/schedule-13dg/sync",
        "/api/portfolio/refresh-market",
        "/api/portfolio/refresh-quotes",
    }
)


def _post_paths() -> set[str]:
    spec = app.openapi()
    return {p for p, ops in spec["paths"].items() if "post" in ops}


def test_every_post_route_is_expensive_or_reviewed_non_llm() -> None:
    unclassified = sorted(
        p for p in _post_paths() if _tier_for(p) != "expensive" and p not in NO_LLM_REVIEWED
    )
    assert not unclassified, (
        "POST sin clasificar (LLM -> tier expensive en rate_limit.py; si no, anadir a "
        f"NO_LLM_REVIEWED): {unclassified}"
    )


def test_reviewed_list_has_no_stale_or_now_expensive_entries() -> None:
    posts = _post_paths()
    assert not sorted(NO_LLM_REVIEWED - posts), "rutas revisadas que ya no existen"
    assert not sorted(p for p in NO_LLM_REVIEWED if _tier_for(p) == "expensive")


def test_known_llm_posts_are_expensive() -> None:
    for path in (
        "/api/valuation/{ticker}/sotp/generate",
        "/api/workflows/{name}/run",
        "/api/research/assistant",
        "/api/thesis/{ticker}/debate",
        "/api/chat",
    ):
        assert path in _post_paths() and _tier_for(path) == "expensive", path


def test_provider_cost_routes_are_expensive_and_not_in_reviewed_list() -> None:
    posts = _post_paths()
    assert not sorted(EXPENSIVE_PROVIDER_ROUTES - posts), "ruta expensive que ya no existe"
    assert not sorted(EXPENSIVE_PROVIDER_ROUTES & NO_LLM_REVIEWED)
    assert not sorted(p for p in EXPENSIVE_PROVIDER_ROUTES if _tier_for(p) != "expensive")


def test_provider_cost_routes_list_keeps_its_ten_entries() -> None:
    # Quitar una ruta de la lista fija la sacaria de la asercion sin que nada fallase.
    assert len(EXPENSIVE_PROVIDER_ROUTES) == 10
