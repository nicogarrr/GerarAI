"""Defaults encendidos el 2026-12-15 (orden de Nicolás): lo seguro nace on.

Cada flag sigue apagable por entorno. Lo que exige credenciales, licencias,
cuota LLM, RAG, Lean, jobs SEC o analítica sigue apagado por defecto, y las
retenciones solo corren en dry-run/simulacro.
"""

from app.core.config import Settings

ON_BY_DEFAULT = (
    "alertas_combinadas_enabled",
    "valuation_alerts_enabled",
    "earnings_alerts_enabled",
    "dca_alerts_enabled",
    "dca_alert_trims",
    "thesis_watch_enabled",
    "thesis_change_closed_alert_guard_enabled",
    "whatif_aggregate_duplicate_positions_enabled",
    "portfolio_scope_declaration_enabled",
    "valuation_negative_scenario_nd_enabled",
    "thesis_completeness_gate_enabled",
    "thesis_professional_standard_enabled",
    "thesis_discovery_sweep_enabled",
    "thesis_pdf_readability_enabled",
    "i18n_generation_enabled",
    "data_lineage_v2",
    "brain_official_close_contrast_enabled",
    "edgar_yahoo_contrast_enabled",
    "cnmv_ps_surface_enabled",
    "cnmv_oir_ingestion_enabled",
    "shorts_watchlist_refresh_enabled",
    "cripto_escaner_activo",
    "retention_job_enabled",
    "error_events_retention_enabled",
    # MCP solo lectura: anunciado en landing/developers/discovery y
    # cerrado por clave API + scopes; nacer apagado daba 404 al usuario
    # que acababa de crear su clave (2026-12-16).
    "mcp_solo_lectura_enabled",
    # Sello Lean opcional encendido el 2026-12-16; la puerta sigue off.
    "thesis_lean_seal_enabled",
)

STILL_OFF_BY_DEFAULT = (
    # Licencias / derechos
    "cripto_market_open_to_all",
    "analyst_consensus_open_to_all",
    "public_market_data_enabled",
    # Credenciales / canales externos
    "telegram_enabled",
    "web_push_enabled",
    "insider_alerts_enabled",
    "asistenta_lectura_enabled",
    # Cuota LLM / RAG / Lean / SEC / analítica
    "research_precompute_enabled",
    "thesis_lean_gate_enabled",
    "error_watcher_enabled",
    "error_watcher_autofix_enabled",
)


def _fresh(monkeypatch) -> Settings:
    for name in ON_BY_DEFAULT + STILL_OFF_BY_DEFAULT:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.delenv("EARNINGS_ALERT_CHANNELS", raising=False)
    monkeypatch.delenv("VALUATION_ALERT_CHANNELS", raising=False)
    monkeypatch.delenv("RETENTION_DRY_RUN", raising=False)
    monkeypatch.delenv("ERROR_EVENTS_RETENTION_DRY_RUN", raising=False)
    return Settings(_env_file=None)


def test_safe_flags_on_by_default(monkeypatch):
    settings = _fresh(monkeypatch)
    for name in ON_BY_DEFAULT:
        assert getattr(settings, name) is True, name


def test_alert_channels_in_app_only_by_default(monkeypatch):
    settings = _fresh(monkeypatch)
    assert settings.valuation_alert_channels == "in_app"
    assert settings.earnings_alert_channels == "in_app"
    assert settings.dca_alert_channels == "in_app"


def test_retention_only_dry_run_by_default(monkeypatch):
    settings = _fresh(monkeypatch)
    assert settings.retention_dry_run is True
    assert settings.error_events_retention_dry_run is True


def test_credential_license_llm_rag_lean_flags_stay_off(monkeypatch):
    settings = _fresh(monkeypatch)
    for name in STILL_OFF_BY_DEFAULT:
        assert getattr(settings, name) is False, name
