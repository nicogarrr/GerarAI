"""Regression tests for docker-compose.prod.yml deployment safety."""

import re
from pathlib import Path

import pytest
import yaml


class _ComposeLoader(yaml.SafeLoader):
    """SafeLoader que tolera los tags de merge de Compose (!override/!reset).

    Los tags son sintaxis de docker compose, no errores de YAML; los tests
    solo afirman sobre la estructura de servicios resultante.
    """


def _compose_unknown_tag(loader, tag_suffix, node):
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return loader.construct_scalar(node)


_ComposeLoader.add_multi_constructor("!", _compose_unknown_tag)


COMPOSE_PATH = Path(__file__).resolve().parents[2] / "docker-compose.prod.yml"


def _load_compose() -> dict:
    return yaml.load(COMPOSE_PATH.read_text(), Loader=_ComposeLoader)


def _service_env(compose: dict, service: str) -> dict[str, str]:
    """Normalize a compose service environment (list or mapping form)."""
    env = compose["services"][service].get("environment", [])
    if isinstance(env, dict):
        return {str(k): str(v) for k, v in env.items()}
    result: dict[str, str] = {}
    for entry in env:
        key, _, value = str(entry).partition("=")
        result[key] = value
    return result


def test_backend_does_not_duplicate_the_standalone_scheduler():
    """The backend embeds a scheduler when WORKERS_ENABLED=true (the default).

    docker-compose.prod.yml also runs a dedicated scheduler service, so the
    backend must set WORKERS_ENABLED=false or every periodic job fires twice.
    """
    compose = _load_compose()
    assert "scheduler" in compose["services"], "expected a standalone scheduler service"
    backend_env = _service_env(compose, "backend")
    assert backend_env.get("WORKERS_ENABLED") == "false", (
        "backend service must disable its embedded scheduler "
        "(WORKERS_ENABLED=false) because cavaai-scheduler runs it"
    )


def test_prod_backend_forces_signed_research_identity():
    compose = _load_compose()
    backend_env = _service_env(compose, "backend")
    assert backend_env.get("APP_ENV") == "production"
    assert backend_env.get("RESEARCH_AUTH_REQUIRED") == "true"


def test_prod_llm_defaults_match_the_owner_approved_go_model():
    compose = _load_compose()
    for service in ("backend", "worker", "worker-thesis", "worker-kpis"):
        env = _service_env(compose, service)
        # Defecto OpenCode Go (2026-12-16): perder LLM_PROVIDER en un swap
        # de env sigue en el primario aprobado deepseek-v4.1-flash.
        assert env.get("LLM_PROVIDER") == "${LLM_PROVIDER:-opencode-go}", service
        assert env.get("CHAT_TOTAL_TIMEOUT_SECONDS") == "${CHAT_TOTAL_TIMEOUT_SECONDS:-45}", service
        assert env.get("OPENCODE_GO_REASONING_EFFORT") == (
            "${OPENCODE_GO_REASONING_EFFORT:-low}"
        ), service
        assert env.get("OPENCODE_GO_CHAT_REASONING_EFFORT") == (
            "${OPENCODE_GO_CHAT_REASONING_EFFORT:-low}"
        ), service
        assert env.get("OPENCODE_FREE_CHAT_FALLBACK_ENABLED") == (
            "${OPENCODE_FREE_CHAT_FALLBACK_ENABLED:-auto}"
        ), service
        assert env.get("OPENCODE_GO_BASE_URL") == (
            "${OPENCODE_GO_BASE_URL:-https://opencode.ai/inference/go/openai/v1}"
        ), service
        assert env.get("OPENCODE_GO_MODEL") == (
            "${OPENCODE_GO_MODEL:-deepseek-v4.1-flash}"
        ), service
        assert env.get("OPENCODE_GO_FALLBACK_MODEL") == "${OPENCODE_GO_FALLBACK_MODEL:-}", service


def test_prod_chat_uses_the_go_subscription_and_backups_are_auto():
    # Hallazgo M1: respaldos en modo auto (solo con clave + plan gratuito
    # confirmado); sin clave siguen apagados. Ver test_llm_degraded_mode.py.
    compose = _load_compose()
    env = _service_env(compose, "backend")
    assert env.get("CHAT_GO_SUBSCRIPTION_ENABLED") == "${CHAT_GO_SUBSCRIPTION_ENABLED:-true}"
    assert env.get("GROQ_CHAT_FALLBACK_ENABLED") == "${GROQ_CHAT_FALLBACK_ENABLED:-auto}"
    assert env.get("GEMINI_CHAT_FALLBACK_ENABLED") == "${GEMINI_CHAT_FALLBACK_ENABLED:-auto}"
    assert env.get("OPENROUTER_API_KEY") == "${OPENROUTER_API_KEY:-}"


APP_SERVICES = (
    "backend",
    "worker",
    "worker-thesis",
    "worker-kpis",
    "worker-alerts",
    "worker-gdelt",
    "worker-knowledge",
    "worker-official-closes",
    "worker-prices",
    "worker-dca-manual",
    "scheduler",
)


def _memory_mib(value: str | int) -> int:
    text = str(value).strip().upper()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([MG])", text)
    assert match, f"unidad de memoria no reconocida: {value!r}"
    amount = float(match.group(1))
    return int(amount * 1024) if match.group(2) == "G" else int(amount)


def test_every_app_process_runs_with_app_env_production():
    """Un worker sin APP_ENV se saltaba las validaciones de produccion."""
    compose = _load_compose()
    for service in APP_SERVICES:
        env = _service_env(compose, service)
        assert env.get("APP_ENV") == "production", service


def test_every_app_process_receives_the_required_auth_secret():
    """APP_ENV=production exige RESEARCH_AUTH_SECRET: sin el, el worker no arranca."""
    compose = _load_compose()
    for service in APP_SERVICES:
        env = _service_env(compose, service)
        assert env.get("RESEARCH_AUTH_REQUIRED") == "true", service
        assert "RESEARCH_AUTH_SECRET" in env, service
        assert ":?" in env["RESEARCH_AUTH_SECRET"], service


def test_scheduler_receives_retention_and_storage_configuration():
    """El job privacy_retention borra originales/chunks/vectores: sin MinIO,
    Qdrant y RETENTION_* arrancaba degradado y no purgaba nada."""
    compose = _load_compose()
    env = _service_env(compose, "scheduler")
    assert env.get("RETENTION_JOB_ENABLED") == "${RETENTION_JOB_ENABLED:-true}"  # dry-run por defecto
    assert env.get("RETENTION_DRY_RUN") == "${RETENTION_DRY_RUN:-true}"
    assert env.get("RETENTION_BATCH_LIMIT") == "${RETENTION_BATCH_LIMIT:-500}"
    assert env.get("FINANCIAL_DOCUMENT_RETENTION_DAYS") == (
        "${FINANCIAL_DOCUMENT_RETENTION_DAYS:-2555}"
    )
    assert env.get("CHAT_TELEMETRY_RETENTION_DAYS") == (
        "${CHAT_TELEMETRY_RETENTION_DAYS:-90}"
    )
    assert env.get("MINIO_ENDPOINT") == "${OBJECT_STORAGE_ENDPOINT:-minio:9000}"
    assert env.get("MINIO_BUCKET") == "research"
    assert env.get("QDRANT_URL") == "http://qdrant:6333"


def test_memory_limits_fit_the_24gb_vm_with_host_reserve():
    """Techo 27328 MiB contando las 2 replicas de worker-knowledge (17-dic-2026):
    overcommit deliberado sobre host de 23972, cubierto por swap 4 GiB; los
    limites son techos, no reservas (anon medido 1,49-2,09 GiB por replica).

    La suma de limites no garantiza capacidad bajo carga simultanea.
    """
    compose = _load_compose()
    _assert_memory_budget(compose)
    compose["services"]["backend"]["deploy"]["resources"]["limits"]["memory"] = "8G"
    with pytest.raises(AssertionError, match="27328"):
        _assert_memory_budget(compose)


def test_every_service_has_cpu_limits_and_rotated_logs():
    compose = _load_compose()
    for name, service in compose["services"].items():
        limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
        assert "cpus" in limits, f"{name} sin limite de cpus"
        logging = service.get("logging")
        assert logging and logging.get("driver") == "json-file", f"{name} sin logging JSON"
        assert logging["options"]["max-size"] and logging["options"]["max-file"], name


def test_prod_does_not_run_the_vercel_frontend():
    compose = _load_compose()
    assert "frontend" not in compose["services"]


def test_workers_run_the_image_code_not_a_source_bind_mount():
    """Dockerfile.prod already COPYs data-engine/; the prod bind mount let a
    host checkout override the image and masked a broken build."""
    compose = _load_compose()
    for service in ("worker-thesis", "worker-kpis", "worker-alerts", "worker-gdelt", "worker-knowledge"):
        volumes = compose["services"][service].get("volumes", [])
        assert not any("data-engine" in str(volume) for volume in volumes), service


def test_postgres_accepts_the_pool_budget_and_redis_has_headroom():
    compose = _load_compose()
    postgres_cmd = " ".join(compose["services"]["postgres"]["command"])
    assert "max_connections=200" in postgres_cmd
    # Tuning A18 para BD de 37 GB: shared_buffers de 1GB no cabe en el limite
    # anterior de 896M (un recreate por compose OOM-eaba postgres).
    assert "shared_buffers=1GB" in postgres_cmd
    assert "effective_cache_size=8GB" in postgres_cmd
    assert "idle_in_transaction_session_timeout=5min" in postgres_cmd
    assert compose["services"]["postgres"]["shm_size"] == "512m"
    postgres_mem = compose["services"]["postgres"]["deploy"]["resources"]["limits"]["memory"]
    assert postgres_mem == "4G"
    redis_cmd = " ".join(compose["services"]["redis"]["command"])
    assert "768mb" in redis_cmd
    # El contenedor tiene que caber maxmemory (768) + overhead/fragmentacion
    # y el fork de reescritura AOF; con 384M el OOM del kernel llegaba antes
    # que el noeviction y se llevaba la cola Dramatiq entera.
    redis_mem = compose["services"]["redis"]["deploy"]["resources"]["limits"]["memory"]
    assert _memory_mib(redis_mem) >= 768 + 256, redis_mem
    backend_env = _service_env(compose, "backend")
    # Por proceso uvicorn (A23): 10+5 x 2 procesos = 30, total previo.
    assert backend_env.get("DB_POOL_SIZE") == "${DB_POOL_SIZE:-10}"
    assert backend_env.get("DB_MAX_OVERFLOW") == "${DB_MAX_OVERFLOW:-5}"
    for service in APP_SERVICES[1:]:
        env = _service_env(compose, service)
        # El carril default (4 hilos) sube el defecto del mismo knob a 8; ver
        # test_default_worker_db_pool_covers_its_threads.
        expected_pool = (
            "${WORKER_DB_POOL_SIZE:-8}"
            if service == "worker"
            else "${WORKER_DB_POOL_SIZE:-4}"
        )
        assert env.get("DB_POOL_SIZE") == expected_pool, service
        assert env.get("DB_MAX_OVERFLOW") == "${WORKER_DB_MAX_OVERFLOW:-2}", service


def test_knowledge_rag_collection_matches_the_1024_dim_model():
    compose = _load_compose()
    expected = "${KNOWLEDGE_RAG_COLLECTION:-knowledge_rag_v2}"
    assert _service_env(compose, "backend").get("KNOWLEDGE_RAG_COLLECTION") == expected
    assert _service_env(compose, "worker-knowledge").get("KNOWLEDGE_RAG_COLLECTION") == expected
    raw = COMPOSE_PATH.read_text()
    assert "knowledge_rag_v1" not in raw


def test_caddy_bind_is_configurable_not_hardcoded():
    compose = _load_compose()
    ports = [str(port) for port in compose["services"]["caddy"]["ports"]]
    assert all("${BIND_IP:-0.0.0.0}" in port for port in ports), ports


def test_prod_requires_a_real_sec_user_agent():
    """El default .local no es contactable y la SEC responde 403 sin contacto."""
    compose = _load_compose()
    env = _service_env(compose, "scheduler")
    assert env.get("SEC_USER_AGENT", "").startswith("${SEC_USER_AGENT:?"), env.get(
        "SEC_USER_AGENT"
    )


def test_data_services_explicitly_reset_inherited_host_ports():
    """Omitting ports does not remove mappings from a merged base file."""
    compose = _load_compose()
    source = COMPOSE_PATH.read_text()
    for name in ("postgres", "redis"):
        assert compose["services"][name]["ports"] == []
        section = re.split(r"\n  [A-Za-z_][\w-]*:", source.split(f"\n  {name}:\n", 1)[1], maxsplit=1)[0]
        assert "ports: !reset []" in section


def test_prod_redis_requires_auth_and_all_clients_switch_together():
    compose = _load_compose()
    redis = compose["services"]["redis"]
    assert "${REDIS_PASSWORD:?" in _service_env(compose, "redis")["REDIS_PASSWORD"]
    command = "\n".join(redis["command"])
    assert "requirepass %s" in command
    assert "umask 077" in command
    assert "exec redis-server /tmp/redis-auth.conf" in command
    assert "--requirepass" not in command
    health = " ".join(redis["healthcheck"]["test"])
    assert "REDISCLI_AUTH" in health and "grep -qx PONG" in health
    for service in APP_SERVICES:
        url = _service_env(compose, service).get("REDIS_URL", "")
        assert url.startswith("redis://:${REDIS_PASSWORD:?") and url.endswith("@redis:6379/0"), service

def _command_parts(compose: dict, service: str) -> list[str]:
    command = compose["services"][service]["command"]
    return [str(part) for part in command]


def test_default_worker_scales_io_bound_threads_via_env():
    """Cola default: 8.709 pendientes, edad p50 39 h, CPU del worker 0,17 %.

    El cuello de botella es espera de E/S (HTTP externo), no CPU: un solo
    knob WORKER_THREADS (defecto 4 aqui) permite el despliegue gradual
    2 -> 4 -> 8 sin editar el fichero.
    """
    compose = _load_compose()
    parts = _command_parts(compose, "worker")
    threads = parts[parts.index("--threads") + 1]
    assert threads == "${WORKER_THREADS:-4}", parts


def test_prices_queue_has_a_dedicated_worker():
    """prices (frescura intradia de 15 min) esperaba detras del backlog de
    default en el mismo hilo: pasa a carril dedicado con el mismo knob de
    hilos (defecto 2), patron official-closes/dca-manual."""
    compose = _load_compose()
    default_parts = _command_parts(compose, "worker")
    assert default_parts[default_parts.index("-Q") + 1 :] == ["default"], default_parts
    assert "worker-prices" in compose["services"], "falta el carril dedicado de prices"
    prices_parts = _command_parts(compose, "worker-prices")
    assert prices_parts[prices_parts.index("-Q") + 1 :] == ["prices"], prices_parts
    threads = prices_parts[prices_parts.index("--threads") + 1]
    assert threads == "${WORKER_THREADS:-2}", prices_parts


def test_default_worker_db_pool_covers_its_threads():
    """4 hilos comparten el pool del proceso: 4+2 conexiones los serializaban;
    el carril default sube a 8+2 con el mismo knob WORKER_DB_POOL_SIZE."""
    compose = _load_compose()
    env = _service_env(compose, "worker")
    assert env.get("DB_POOL_SIZE") == "${WORKER_DB_POOL_SIZE:-8}"



def test_web_push_configuration_reaches_all_notification_processes():
    """An env file alone is not inherited by containers with explicit env maps."""
    compose = _load_compose()
    expected = {
        'WEB_PUSH_ENABLED': '${WEB_PUSH_ENABLED:-false}',
        'VAPID_PUBLIC_KEY': '${VAPID_PUBLIC_KEY:-}',
        'VAPID_PRIVATE_KEY': '${VAPID_PRIVATE_KEY:-}',
        'VAPID_SUBJECT': '${VAPID_SUBJECT:-}',
        'WEB_PUSH_TIMEOUT_SECONDS': '${WEB_PUSH_TIMEOUT_SECONDS:-10}',
    }
    for service in ('backend', 'worker', 'worker-kpis', 'worker-alerts', 'worker-gdelt'):
        env = _service_env(compose, service)
        for key, value in expected.items():
            assert env.get(key) == value, (service, key)
    # No push keys in services that do not send notifications.
    for service in ('postgres', 'redis', 'qdrant', 'garage', 'caddy', 'scheduler'):
        assert not (expected.keys() & _service_env(compose, service).keys()), service


def test_retired_minio_cannot_be_recreated_by_production_compose():
    compose = _load_compose()
    assert "minio" not in compose["services"]
    assert "minio_data" not in compose.get("volumes", {})
    for name, service in compose["services"].items():
        assert "minio" not in service.get("depends_on", {}), name
        assert "minio" not in str(service.get("image", "")).lower(), name
    assert "garage" in compose["services"]


def test_kpi_worker_can_select_zero_euro_deterministic_mode_without_llm_free_only_change():
    env = _service_env(_load_compose(), "worker-kpis")
    assert env["KPI_EXTRACTION_MODE"] == "${KPI_EXTRACTION_MODE:-auto}"


def _assert_memory_budget(compose):
    """Presupuesto fijo, no derivado de la suma ni del tamaño del mutante."""
    total = 0
    for name, service in compose["services"].items():
        limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
        assert "memory" in limits, f"{name} sin limite de memoria"
        memory = str(limits["memory"])
        value = float(memory.rstrip("MG"))
        replicas = int(service.get("deploy", {}).get("replicas", 1))
        total += replicas * (int(value * 1024) if memory.endswith("G") else int(value))
    assert total <= 27328, f"los limites suman {total} MiB (>27328 MiB)"


def test_universe_sweep_env_reaches_the_worker_that_runs_the_actor():
    """backfill_watchlist_theses no tiene queue_name: corre en la cola default,
    o sea en `worker`. Sin cablear aqui, las variables del barrido no llegan al
    contenedor (el compose lista las variables una a una, sin env_file)."""
    compose = _load_compose()
    env = _service_env(compose, "worker")
    assert env["THESIS_UNIVERSE_SWEEP_LIMIT"] == "${THESIS_UNIVERSE_SWEEP_LIMIT:-200}"
    assert env["THESIS_UNIVERSE_SWEEP_TENANTS"] == "${THESIS_UNIVERSE_SWEEP_TENANTS:-2}"
    parts = _command_parts(compose, "worker")
    assert parts[parts.index("-Q") + 1 :] == ["default"], parts


def test_thesis_worker_threads_memory_and_autopublish_switch():
    compose = _load_compose()
    thesis = compose["services"]["worker-thesis"]
    assert thesis["deploy"]["resources"]["limits"]["memory"] == "768M"
    env = _service_env(compose, "worker-thesis")
    assert env["THESIS_SWEEP_AUTOPUBLISH"] == "${THESIS_SWEEP_AUTOPUBLISH:-1}"
    # worker-sec sigue en 768M: solo esta parado en la VM; deploy.sh y backup.sh lo arrancan.
    assert compose["services"]["worker-sec"]["deploy"]["resources"]["limits"]["memory"] == "768M"


def test_feature_flags_reach_every_app_process_with_safe_defaults():
    """Sin passthrough en x-app-env, el flag en .env.production no llegaba
    a ningun proceso: encenderlo en la VM no encendia nada. Las seguras
    nacen encendidas en compose; las que exigen credencial/derechos/cuota
    quedan cableadas apagadas. Ver docs/FLAGS_Y_CABLEADO.md."""
    compose = _load_compose()
    encendidas = (
        "ALERTAS_COMBINADAS_ENABLED",
        "SESSION_BRIEFINGS_ENABLED",
        "THESIS_WATCH_ENABLED",
        "THESIS_CHANGE_CLOSED_ALERT_GUARD_ENABLED",
        "WHATIF_AGGREGATE_DUPLICATE_POSITIONS_ENABLED",
        "PORTFOLIO_SCOPE_DECLARATION_ENABLED",
        "VALUATION_NEGATIVE_SCENARIO_ND_ENABLED",
        "THESIS_COMPLETENESS_GATE_ENABLED",
        "THESIS_PROFESSIONAL_STANDARD_ENABLED",
        "THESIS_DISCOVERY_SWEEP_ENABLED",
        "THESIS_PDF_READABILITY_ENABLED",
        "THESIS_PDF_EXPERT_SECTION_ENABLED",
        "CNMV_PS_SURFACE_ENABLED",
        "SHORTS_WATCHLIST_REFRESH_ENABLED",
        "EDGAR_YAHOO_CONTRAST_ENABLED",
        "BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED",
        "DATA_LINEAGE_V2",
        "CURVA_PAPER_ENABLED",
        "OBJETIVOS_FIRE_ENABLED",
        # Encendidas por defecto en codigo y compose (2026-12-15).
        "VALUATION_ALERTS_ENABLED",
        "EARNINGS_ALERTS_ENABLED",
        "CNMV_OIR_INGESTION_ENABLED",
        "I18N_GENERATION_ENABLED",
        "ERROR_EVENTS_RETENTION_ENABLED",
        "CRIPTO_ESCANER_ACTIVO",
        # Sello Lean opcional encendido; la puerta sigue apagada.
        "THESIS_LEAN_SEAL_ENABLED",
        # MCP solo lectura encendido: clave API + scopes, sin anonimo.
        "MCP_SOLO_LECTURA_ENABLED",
    )
    apagadas = (
        "NEWS_RAG_ENABLED",
        "RAG_HYBRID_ENABLED",
        "RESEARCH_PRECOMPUTE_ENABLED",
        "THESIS_LEAN_GATE_ENABLED",
        "PUBLIC_DEALS_ENABLED",
        "PUBLIC_MARKET_DATA_ENABLED",
        "ERROR_WATCHER_ENABLED",
        "ERROR_WATCHER_AUTOFIX_ENABLED",
        "NEW_ACCOUNT_QUOTA_ENABLED",
        "ANALYST_CONSENSUS_OPEN_TO_ALL",
        "CRIPTO_MARKET_OPEN_TO_ALL",
        "IBKR_DEDICATED_SYNC_ENABLED",
        "MCP_SOLO_LECTURA_CARTERA_ENABLED",
        "ASISTENTA_LECTURA_ENABLED",
    )
    for service in APP_SERVICES:
        env = _service_env(compose, service)
        for flag in encendidas:
            assert env.get(flag) == f"${{{flag}:-true}}", (service, flag)
        for flag in apagadas:
            assert env.get(flag) == f"${{{flag}:-false}}", (service, flag)
        assert env.get("GERARAI_BDE_MACRO_ENABLED") == "${GERARAI_BDE_MACRO_ENABLED:-1}"
        assert env.get("GERARAI_INE_MACRO_ENABLED") == "${GERARAI_INE_MACRO_ENABLED:-1}"
        # El prerregistro, el scheduler y el actor requieren opt-in explícito.
        assert env.get("CAVAAI_ENABLE_STRATEGY_LAB") == "${CAVAAI_ENABLE_STRATEGY_LAB:-0}", service
        # Alertas nuevas solo in_app y retencion de errores solo en simulacro.
        assert env.get("VALUATION_ALERT_CHANNELS") == "${VALUATION_ALERT_CHANNELS:-in_app}"
        assert env.get("EARNINGS_ALERT_CHANNELS") == "${EARNINGS_ALERT_CHANNELS:-in_app}"
        assert env.get("ERROR_EVENTS_RETENTION_DRY_RUN") == "${ERROR_EVENTS_RETENTION_DRY_RUN:-true}"
        # MCP admite claves de usuario sin token de operador; no hay secretos por defecto.
        assert env.get("MCP_SOLO_LECTURA_TOKEN") == "${MCP_SOLO_LECTURA_TOKEN:-}"
        assert env.get("ASISTENTA_LECTURA_SECRET") == "${ASISTENTA_LECTURA_SECRET:-}"


def test_backend_runs_two_uvicorn_workers_within_cpu_cap():
    """A23 15-dic-2026: 1 proceso uvicorn saturaba 1 nucleo (GIL) al
    100-102 % CPU medido en prod con limite cpus 2.00 y host con idle
    33-57 %; el techo era el proceso, no la VM. 2 procesos usan el
    limite ya presupuestado sin subir cpus, con knob de reversion."""
    compose = _load_compose()
    backend = compose["services"]["backend"]
    assert _service_env(compose, "backend").get("UVICORN_WORKERS") == (
        "${UVICORN_WORKERS:-2}"
    )
    limits = backend["deploy"]["resources"]["limits"]
    assert limits["cpus"] == "2.00"
    assert limits["memory"] == "5376M"
    # El arranque vive en el entrypoint de la imagen, no en el CMD: el swap
    # de la VM clona el Cmd del contenedor viejo sobre la imagen nueva, asi
    # que un --workers en el CMD nunca llega a produccion (probado tras
    # desplegar main-275893d9: imagen con workers, contenedor con 1 proceso).
    root = Path(__file__).resolve().parents[1]
    entrypoint = (root / "docker-entrypoint.sh").read_text()
    assert '--workers "${UVICORN_WORKERS:-2}"' in entrypoint
    assert "python -m alembic upgrade head" in entrypoint
    dockerfile = (root / "Dockerfile.prod").read_text()
    # Un solo elemento: el clonador del swap solo copia Entrypoint[0].
    assert 'ENTRYPOINT ["/app/docker-entrypoint.sh"]' in dockerfile
    assert 'CMD ["backend"]' in dockerfile
    # Lean 4.36 oficial en la imagen (sello opcional, sin puerta): checksum
    # del asset aarch64 de la VM y binario fijado por entorno.
    assert "35471998152191ef809418ce5bf61f8fc5f209e5e3be05b48bdc4949fdb3e726" in dockerfile
    assert "THESIS_LEAN_BIN=/opt/lean/bin/lean" in dockerfile


def test_every_app_process_receives_llm_env():
    """LLM_PROVIDER=gemini exige clave+confirmacion en TODO proceso que
    importa Settings (config.py), tambien workers/scheduler sin texto.

    Sin el merge *llm-env, esos servicios nacian sin GEMINI_API_KEY: un
    recreate por compose los dejaba con el defecto opencode-go del codigo
    y el clonador del swap (que fuerza gemini antes de la imagen) los
    metia en crash-loop hasta propagar la clave a mano desde el backend.
    La lista sale de la imagen, no de un inventario a mano que caduca.
    """
    compose = _load_compose()
    app_services = [
        name
        for name, service in compose["services"].items()
        if service.get("image") == "cavaai-backend:prod" or "build" in service
    ]
    assert len(app_services) >= 16, app_services
    for service in app_services:
        env = _service_env(compose, service)
        assert env.get("LLM_PROVIDER") == "${LLM_PROVIDER:-opencode-go}", service
        # La carga que hace un worker no debe poder saltarse los topes de la API.
        limits = {
            "LLM_DAILY_CAP_EUR": "1.50",
            "LLM_MONTHLY_CAP_EUR": "40.00",
            "LLM_FREE_ONLY": "false",
            "LLM_RUN_GUARD_REQUIRED": "false",
            "LLM_RUN_GUARD_MAX_POSTS": "0",
            "LLM_RUN_GUARD_MAX_TOKENS_PER_REQUEST": "0",
            "LLM_RUN_GUARD_MAX_TOTAL_OUTPUT_TOKENS": "0",
            "LLM_RUN_GUARD_ALLOWED_HOSTS": "",
            "LLM_RUN_GUARD_ALLOWED_MODELS": "",
            "LLM_RUN_GUARD_WINDOW_SECONDS": "604800",
            "OPENCODE_GO_API_KEY": "",
            "OPENCODE_GO_MODEL": "deepseek-v4.1-flash",
            "CHAT_GO_SUBSCRIPTION_ENABLED": "true",
            "OPENCODE_GO_ALLOW_UNVERIFIED_MODEL": "false",
            "OPENCODE_GO_FALLBACK_MODEL": "",
            "OPENCODE_FREE_MODEL": "deepseek-v4.1-flash-free",
            "OPENCODE_FREE_CHAT_FALLBACK_ENABLED": "auto",
            "GEMINI_CHAT_FALLBACK_ENABLED": "auto",
        }
        for key, default in limits.items():
            assert env.get(key) == "${" + key + ":-" + default + "}", (service, key)
        assert env.get("GEMINI_API_KEY") == "${GEMINI_API_KEY:-}", service
        assert env.get("GEMINI_FREE_PLAN_CONFIRMED") == (
            "${GEMINI_FREE_PLAN_CONFIRMED:-false}"
        ), service


def test_knowledge_runs_two_coded_replicas_without_container_name():
    """La segunda replica de knowledge deja de ser manual (17-dic-2026):
    compose declara 2 y sin container_name (incompatible con replicas).
    Al desplegar hay que retirar la replica manual para no quedar con 3."""
    service = _load_compose()["services"]["worker-knowledge"]
    assert service["deploy"]["replicas"] == 2
    assert "container_name" not in service


def test_knowledge_replicas_cpu_aggregate_leaves_half_the_host_to_the_web():
    """2 replicas x techo por replica <= 1,00 CPU agregado (host de 4).

    17-dic-2026: al codificar la segunda replica el techo de 2,50 no se
    dividio y el agregado quedo en 5,00 (load 7,7-9,8). Se acoto a 2,00
    y aun asi el 18-dic-2026 las 2 replicas al ~100 % + el worker
    default al 96 % sumaron ~3 de 4 vCPU: load 14,75, peticiones de
    50-206 s y pool 30/30 con Postgres sano. El indexado es lote y
    cede: agregado 1,00 e hilos nativos a 1 por replica."""
    service = _load_compose()["services"]["worker-knowledge"]
    replicas = int(service["deploy"]["replicas"])
    cpus = float(service["deploy"]["resources"]["limits"]["cpus"])
    assert replicas * cpus <= 1.0, (replicas, cpus)
    env = _service_env(_load_compose(), "worker-knowledge")
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        assert env.get(key) == "1", key
