from fastapi import APIRouter

from app.api.routes import (
    alerts,
    analyst_notes,
    analyst_report,
    audit,
    behavior,
    bottlenecks,
    cache,
    calendar,
    chat,
    claim_freshness,
    community_profiles,
    community_theses,
    companies,
    company_events,
    company_forum,
    corporate_actions,
    cripto,
    data_health,
    db_metrics,
    debt_leases,
    decision_ledger,
    earnings,
    estimates,
    export,
    filing_intelligence,
    insider,
    investors,
    knowledge,
    knowledge_graph,
    knowledge_rag,
    language,
    macro_calendar,
    margin_trend,
    market,
    market_context,
    memory,
    moat_ranking,
    money_flows,
    news,
    non_recurring,
    obsidian,
    options_mc,
    ownership,
    paper_trading,
    plan,
    politicians,
    portfolio,
    portfolio_images,
    portfolio_moves,
    privacy,
    product_metrics,
    propicks,
    propicks_radar,
    public_api,
    public_deals,
    recommendations,
    research_assistant,
    reviews,
    risk,
    screeners,
    search,
    settings,
    settings_providers,
    shared_lists,
    sim_vs_real,
    sotp,
    sources,
    strategy_lab,
    strategy_risk,
    taxes,
    telegram_link,
    thesis,
    thesis_arguments,
    thesis_projection,
    thesis_scenarios,
    thesis_track_record,
    thesis_v2,
    thesis_watch,
    valuation,
    watchlist,
    work_products,
    workflows,
)

# NOTE: app.api.routes.health NO se registra aquí a propósito. main.py monta
# su router directamente con prefix="/api" y SIN dependencies, porque /api/health
# debe ser público (sin firma Research OS) para orquestación/monitoreo. Registrarlo
# en api_router lo haría heredar la auth de main.py.

api_router = APIRouter()
api_router.include_router(audit.router, tags=["audit"])
api_router.include_router(behavior.router, prefix="/behavior", tags=["behavior"])
api_router.include_router(sim_vs_real.router, prefix="/behavior", tags=["behavior"])
api_router.include_router(bottlenecks.router, prefix="/bottlenecks", tags=["bottlenecks"])
api_router.include_router(cache.router, prefix="/cache", tags=["cache"])
api_router.include_router(data_health.router, prefix="/data-health", tags=["data-health"])
# Strategy Lab: las lecturas (veredictos, comparación, calidad de datos)
# se montan siempre — /propicks/estrategias las enlaza y con el flag
# apagado la página solo enseñaba un error de carga (404), porque el
# compose de producción ni siquiera inyecta la variable. Lo caro y con
# escritura (POST /runs, prerregistros) sigue tras
# CAVAAI_ENABLE_STRATEGY_LAB=1, comprobado en la propia ruta.
api_router.include_router(strategy_lab.router, prefix="/strategy-lab", tags=["strategy-lab"])
api_router.include_router(db_metrics.router, tags=["admin"])
api_router.include_router(alerts.router, prefix="/alerts", tags=["alerts"])
api_router.include_router(telegram_link.router, prefix="/alerts", tags=["alerts"])
api_router.include_router(calendar.router, prefix="/calendar", tags=["calendar"])
api_router.include_router(companies.router, prefix="/companies", tags=["companies"])
api_router.include_router(company_events.router, prefix="/companies", tags=["companies"])
api_router.include_router(company_forum.router, prefix="/discussion", tags=["discussion"])
api_router.include_router(shared_lists.router, prefix="/community", tags=["community"])
api_router.include_router(community_profiles.router, prefix="/community", tags=["community"])
api_router.include_router(community_theses.router, prefix="/community-theses", tags=["community"])
api_router.include_router(analyst_notes.router, prefix="/companies", tags=["companies"])
api_router.include_router(analyst_report.router, prefix="/companies", tags=["companies"])
api_router.include_router(debt_leases.router, prefix="/companies", tags=["companies"])
api_router.include_router(margin_trend.router, prefix="/companies", tags=["companies"])
api_router.include_router(claim_freshness.router, prefix="/companies", tags=["companies"])
api_router.include_router(non_recurring.router, prefix="/companies", tags=["companies"])
api_router.include_router(estimates.router, prefix="/companies", tags=["companies"])
api_router.include_router(thesis_v2.router, prefix="/companies", tags=["companies"])
api_router.include_router(thesis_watch.router, prefix="/companies", tags=["companies"])
api_router.include_router(thesis_arguments.router, prefix="/companies", tags=["companies"])
api_router.include_router(
    corporate_actions.router, prefix="/corporate-actions", tags=["corporate-actions"]
)
api_router.include_router(earnings.router, prefix="/earnings", tags=["earnings"])
api_router.include_router(export.router, prefix="/export", tags=["export"])
api_router.include_router(insider.router, prefix="/insider", tags=["insider"])
api_router.include_router(politicians.router, prefix="/politicians", tags=["politicians"])
api_router.include_router(portfolio.router, prefix="/portfolio", tags=["portfolio"])
api_router.include_router(portfolio_images.router, prefix="/portfolio", tags=["portfolio"])
api_router.include_router(portfolio_moves.router, prefix="/portfolio", tags=["portfolio"])
api_router.include_router(privacy.router, prefix="/privacy", tags=["privacy"])
api_router.include_router(
    product_metrics.router, prefix="/product-metrics", tags=["product-metrics"]
)
api_router.include_router(propicks.router, prefix="/propicks", tags=["propicks"])
# Public Deals tras flag PUBLIC_DEALS_ENABLED (apagado: la ruta responde 404).
api_router.include_router(public_deals.router, prefix="/public-deals", tags=["public-deals"])
api_router.include_router(recommendations.router, prefix="/recommendations", tags=["recommendations"])
api_router.include_router(propicks_radar.router, prefix="/propicks", tags=["propicks"])
api_router.include_router(plan.router, prefix="/plan", tags=["plan"])
api_router.include_router(ownership.router, prefix="/ownership", tags=["ownership"])
api_router.include_router(investors.router, prefix="/investors", tags=["investors"])
api_router.include_router(taxes.router, prefix="/taxes", tags=["taxes"])
api_router.include_router(thesis.router, prefix="/thesis", tags=["thesis"])
api_router.include_router(
    thesis_projection.router, prefix="/companies", tags=["companies"]
)
api_router.include_router(obsidian.router, prefix="/thesis", tags=["thesis"])
api_router.include_router(obsidian.vault_router, prefix="/obsidian", tags=["obsidian"])
api_router.include_router(valuation.router, prefix="/valuation", tags=["valuation"])
api_router.include_router(sotp.router, prefix="/valuation", tags=["valuation"])
api_router.include_router(watchlist.router, prefix="/watchlist", tags=["watchlist"])
api_router.include_router(
    work_products.router, prefix="/work-products", tags=["work-products"]
)
api_router.include_router(news.router, prefix="/news", tags=["news"])
api_router.include_router(risk.router, prefix="/risk", tags=["risk"])
api_router.include_router(strategy_risk.router, prefix="/strategy-risk", tags=["strategy-risk"])
api_router.include_router(reviews.router, prefix="/reviews", tags=["reviews"])
api_router.include_router(research_assistant.router, prefix="/research", tags=["research-assistant"])
api_router.include_router(chat.router, prefix="/chat", tags=["chat"])
api_router.include_router(knowledge.router, prefix="/knowledge", tags=["knowledge"])
api_router.include_router(
    knowledge_rag.router, prefix="/knowledge-rag", tags=["knowledge-rag"]
)
api_router.include_router(
    knowledge_graph.router, prefix="/knowledge-graph", tags=["knowledge-graph"]
)
api_router.include_router(search.router, prefix="/search", tags=["search"])
api_router.include_router(screeners.router, prefix="/screeners", tags=["screeners"])
api_router.include_router(memory.router, prefix="/memory", tags=["memory"])
api_router.include_router(sources.router, prefix="/sources", tags=["sources"])
api_router.include_router(settings.router, prefix="/settings", tags=["settings"])
api_router.include_router(settings_providers.router, prefix="/settings", tags=["settings"])
# Claves de la API publica v1: crear/listar/revocar con la sesion firmada.
api_router.include_router(public_api.management_router, prefix="/settings", tags=["settings"])
# /settings/language: preferencia de idioma de generacion del tenant (i18n B).
api_router.include_router(language.router, prefix="/settings", tags=["settings"])
api_router.include_router(market.router, prefix="/market", tags=["market"])
api_router.include_router(moat_ranking.router, prefix="/moat", tags=["moat"])
api_router.include_router(market_context.router, prefix="/market", tags=["market"])
api_router.include_router(money_flows.router, prefix="/market/flows", tags=["market", "flows"])
api_router.include_router(
    macro_calendar.router, prefix="/macro-calendar", tags=["macro-calendar"]
)
api_router.include_router(cripto.router, prefix="/cripto", tags=["cripto"])
api_router.include_router(workflows.router, prefix="/workflows", tags=["workflows"])

api_router.include_router(options_mc.router, prefix="/options", tags=["options"])
api_router.include_router(paper_trading.router, prefix="/paper-trading", tags=["paper-trading"])
api_router.include_router(filing_intelligence.router, prefix="/companies", tags=["companies"])

api_router.include_router(
    thesis_scenarios.router, prefix="/companies", tags=["companies"]
)
# «Nuestro acierto»: /companies/{ticker}/track-record y /thesis-track-record.
api_router.include_router(thesis_track_record.router, tags=["thesis"])
# Libro de decisiones: /decision-ledger (tesis/recomendación/experto, 30/90/365 d).
api_router.include_router(decision_ledger.router, tags=["thesis"])
