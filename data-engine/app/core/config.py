import json
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Los unicos APP_ENV que authorizes a saltarse las garantias de produccion.
# Todo lo demas (incluidos 'staging', 'preprod' y los typos) se trata como
# produccion:Settings.is_production es una denylist, no una allowlist.
_NON_PRODUCTION_ENVS = frozenset({"local", "test", "ci", "dev", "development"})

# Credenciales de desarrollo conocidas: jamas validas en produccion.
_WEAK_CREDENTIAL_PAIRS = {
    "postgres:postgres",
    "postgres:password",
    "postgres:secret",
    "postgres:example",
    "postgres:changeme",
    "postgres:change-me",
    "mongo:mongo",
    "mongo:password",
    "root:root",
    "root:password",
    "root:example",
    "admin:admin",
    "user:password",
    "cavaai:cavaai",
    "cavaai:example",
}
_WEAK_PASSWORDS = {
    "password",
    "secret",
    "example",
    "pass",
    "test",
    "root",
    "admin",
    "changeme",
    "change-me",
    "123456",
}
_WEAK_MINIO_SECRET_KEYS = {
    "portfoliosecret",
    "portfolio",
    "minioadmin",
    "minio-secret",
    "minioadmin123",
    "change-me",
    "secret",
}
_WEAK_MINIO_ACCESS_KEYS = {"minioadmin", "minio", "admin", "change-me", "portfolio"}
# Plantillas del .env.production.example que NUNCA son un secreto real. El
# arranque en produccion falla si alguna llega a un campo sensible.
_PLACEHOLDER_TOKENS = (
    "cambia-esto",
    "cambia_esto",
    "cambia esto",
    "cambiame",
    "genera-",
    "genera_",
    "generame",
    "generar-",
    "generar_",
    "tu-correo",
    "tu-email",
    "tudominio",
    "example.com",
    "changeme",
    "change-me",
    "replace-me",
    "your-secret",
    "your-password",
)


def _url_credentials(url: str) -> tuple[str | None, str | None]:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None, None
    if "@" not in parts.netloc:
        return None, None
    userinfo = parts.netloc.rsplit("@", 1)[0]
    user, sep, password = userinfo.partition(":")
    return (user or None, password if sep else None)


def _assert_strong_credentials(url: str, *, label: str) -> None:
    user, password = _url_credentials(url)
    if not user or not password:
        raise ValueError(f"{label} must include a username and password in production")
    pair = f"{user}:{password}".lower()
    if pair in _WEAK_CREDENTIAL_PAIRS or password.lower() in _WEAK_PASSWORDS:
        raise ValueError(f"{label} must not use default development credentials in production")
    _assert_not_placeholder(password, label=label)


def _assert_not_placeholder(value: str, *, label: str) -> None:
    """Rechaza las plantillas copiadas del .env.production.example.

    No imprime el valor (puede ser un secreto): solo la etiqueta del campo.
    """
    normalized = value.strip().lower()
    for token in _PLACEHOLDER_TOKENS:
        if token in normalized:
            raise ValueError(
                f"{label} still contains a placeholder ({token!r}); "
                "set a real value in .env.production"
            )


#: Esfuerzo de razonamiento POR SECCION: la unica tabla. Medido el
#: 2026-10-27 con 140 llamadas reales a deepseek-v4.1-flash (OpenCode Go) a
#: Default/Low/High/Max: la calidad (juez ciego + comprobaciones
#: deterministas) no mejora por encima de low en ninguna seccion salvo un
#: margen pequeno en el analisis de cartera, y high/max tardan 1,5-2,7x mas.
#: Por eso chat/fondo/debate van en low (cartera en high) y solo la tesis
#: profunda paga high: es asincrona, larga (16.000 tokens de salida) y el
#: dueno pidio maxima calidad ahi (2026-12-16). Override por env (solo las
#: secciones que quieras cambiar):
#: LLM_REASONING_EFFORT_BY_SECTION='{"tesis_profunda":"low"}'.
LLM_REASONING_EFFORT_DEFAULTS: dict[str, str] = {
    "chat_consulta": "low",  # dato concreto de un valor (precio, ratio, cifra)
    "chat_cartera": "high",  # analisis de la cartera completa
    "chat_general": "low",  # preguntas generales sin datos privados
    "tesis_profunda": "high",  # narrativa extensa de la tesis (asincrona, maxima calidad)
    "tesis_noticias": "low",  # narrativa de noticias de la tesis
    "debate": "low",  # debate alcista/bajista y juez
    "traduccion_titular": "low",  # titulares de noticias al espanol
    "extraccion": "low",  # KPIs y extracciones estructuradas
    "segundo_orden": "low",  # hipotesis de segundo orden de una noticia
    "asts": "low",  # analisis del catalogo satelital de AST
}
#: "none" desactiva el razonamiento; "" = no enviar el parametro.
LLM_REASONING_EFFORT_VALUES = frozenset({"", "none", "low", "high", "max"})


class Settings(BaseSettings):
    # extra=ignore a propósito: .env comparte claves de frontend
    # (BETTER_AUTH_*, TWELVE_DATA_*, etc.) que el backend no modela.
    # Los typos de claves backend se cubren con tests de contrato
    # (test_settings_hermeticity) en vez de forbid global.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # EIA Open Data: optional, never exposed in payloads or source links.
    eia_api_key: str | None = None

    app_env: str = "local"
    # Linaje de datos (DATA_LINEAGE_V2): la superficie de lectura
    # (procedencia, nivel de precio, licencia) es visible sin flag porque
    # es de solo lectura. El flag gobierna solo el bloqueo de campos sin
    # derechos en la exportación, que cambia su contenido: encendido por
    # defecto (2026-12-15); apagar con DATA_LINEAGE_V2=false.
    data_lineage_v2: bool = True
    # Huecos de deuda neta / acciones con Yahoo (no oficial) al preparar tesis.
    yahoo_bridge_gaps_enabled: bool = True
    # Contraste EDGAR vs Yahoo: graba el testigo Yahoo de fundamentales
    # clave en el metadata de su documento (nunca como hecho) para marcar
    # discrepancias «en revisión» sin promediar. Encendido por defecto
    # (2026-12-15); apagar con EDGAR_YAHOO_CONTRAST_ENABLED=false.
    edgar_yahoo_contrast_enabled: bool = True
    # Contraste cotizacion Yahoo en vivo vs cierre oficial guardado
    # (market_prices source=yfinance, el que usa Cartera) en el Cerebro:
    # la cifra en vivo puede diferir de Cartera y debe decirlo con fecha.
    # Encendido por defecto (2026-12-15); apagar con BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED=false.
    brain_official_close_contrast_enabled: bool = True
    public_market_data_enabled: bool = False
    # Emisor sin CIK ni mapa revisado: ESEF en vivo por LEI y, si no hay,
    # estados completos de Yahoo etiquetados «una sola fuente, no oficial».
    non_sec_fundamentals_fallback_enabled: bool = True
    app_name: str = "GerarAI Research Engine"
    api_prefix: str = "/api"
    # NoDecode: la plantilla (docker.env.example) y cualquier .env escriben
    # CORS_ORIGINS como lista separada por comas; pydantic-settings intentaria
    # leerlo como JSON y tumbaria el arranque. Ver _parse_cors_origins.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Research OS is private by default. Tests that intentionally exercise the
    # public dependency graph must opt out explicitly with
    # RESEARCH_AUTH_REQUIRED=false.
    # OJO: desactivarlo no solo abre la API, tambien desactiva el aislamiento
    # multitenant (ver _scope_tenant_queries/_scope_tenant_dml en
    # app/core/database.py). validate_production_security lo rechaza en
    # produccion.
    research_auth_required: bool = True
    # Obliga a que la firma HMAC cubra method+path+body_hash+nonce. Antes el
    # flag no existia en Settings (extra="ignore" lo descartaba en silencio) y
    # el getattr de app/core/auth.py devolvia False para siempre: fuera de
    # produccion la firma era solo tenant:user:timestamp, reproducible y
    # reutilizable en cualquier verbo, path y body durante la ventana de 300 s.
    research_auth_strict_binding: bool = True
    research_auth_secret: str | None = Field(default=None, repr=False, min_length=32)
    research_auth_max_age_seconds: int = Field(default=300, ge=30, le=3600)
    rate_limit_enabled: bool = True
    # Cupo de tesis de cuentas nuevas (defensa de la autoaprobacion). Apagado
    # por defecto; se activa junto con ALLOW_AUTO_APPROVE en el front.
    new_account_quota_enabled: bool = False
    new_account_days: int = Field(default=7, ge=1, le=90)
    new_account_theses_per_day: int = Field(default=2, ge=1, le=50)
    new_account_llm_calls_per_day: int = Field(default=40, ge=1, le=1000)
    # Traducciones de noticias (proveedor gratuito compartido, la UI pide una por titular visible):
    # tope propio y holgado, solo para cuentas nuevas; no cambia el limite por minuto.
    new_account_translations_per_day: int = Field(default=300, ge=1, le=10000)
    # Worker scheduler (APScheduler jobs that enqueue Dramatiq actors). Disabled
    # in tests via WORKERS_ENABLED=false so TestClient lifespans stay quiet.
    workers_enabled: bool = True
    # Precalentado de caches en proceso tras arrancar (solo produccion). 0 (defecto) = apagado; activar por entorno tras medir.
    cache_prewarm_top_n: int = Field(default=0, ge=0, le=200)
    cache_prewarm_delay_seconds: float = Field(default=90.0, ge=0, le=3600)
    # Investigación incremental (app/services/research_cache.py): si la
    # evidencia material de un ticker no cambió y la última tesis sigue
    # fresca, generate la reutiliza sin red ni LLM. Encendido por defecto
    # (solo ahorra); la ventana de frescura obliga a re-recoger evidencia
    # externa pasado el plazo. 0 horas = nunca reutilizar.
    research_incremental_enabled: bool = True
    research_cache_max_age_hours: float = Field(default=20.0, ge=0, le=168)
    # Cola de precálculo: encola la investigación de cartera/watchlist
    # antes de que se abra la ficha. Apagado por defecto porque gasta la
    # misma generación que la revisión, solo que antes; activar por
    # entorno tras medir cuota. Tope de tickers por tenant y corrida.
    research_precompute_enabled: bool = False
    research_precompute_limit: int = Field(default=25, ge=1, le=200)
    rate_limit_requests_per_minute: int = Field(default=300, ge=10, le=10000)
    # Supuesto de coste del paper trading (paper_cost_service): comision fija
    # por ejecucion EN LA DIVISA DEL TRADE y spread en bps del nocional. Son
    # supuestos rotulados, no la tarifa de ningun broker; cambiarlos solo
    # afecta a ejecuciones futuras (el set queda persistido por trade).
    paper_trade_commission_flat: Decimal = Field(default=Decimal("1.00"), ge=0)
    paper_trade_spread_bps: Decimal = Field(default=Decimal("5"), ge=0)
    # Lecturas de mercado (quote/candles/movers/indices): el frontend abanica
    # una llamada por ticker y pagina (ProPicks ~20, backtest ~60) y Vercel
    # serverless no comparte la cache entre instancias -> rafagas grandes en
    # uso normal. Tier propio y alto; son lecturas baratas cacheadas.
    rate_limit_market_requests_per_minute: int = Field(default=900, ge=10, le=100000)
    # Lecturas de /alerts (bandeja/campana/reglas/canales): cubo propio
    # para que una ráfaga de navegación no las deje en 429 en la primera
    # carga; sondeo de campana 1/min + paginación, 120/min sobra y acota.
    rate_limit_alerts_requests_per_minute: int = Field(default=120, ge=10, le=10000)
    rate_limit_expensive_requests_per_minute: int = Field(default=20, ge=1, le=1000)
    # Suelo del limite SOLO en local. Antes se deducía de app_env in
    # {"local","test"} dentro de app/core/rate_limit.py, así que 'dev', 'ci' y
    # 'development' se quedaban sin limite real (10000/min) mientras si
    # exigian Redis. Ahora es un valor explicito y la prediccion es una sola.
    rate_limit_local_request_floor: int = Field(default=10000, ge=0)
    # Allowlist de proxies cuya X-Forwarded-For se acepta para clavear el
    # limite de 401 por IP (CIDRs o IPs separados por comas). Mismo valor que
    # el --forwarded-allow-ips de uvicorn en Dockerfile.prod: solo esos peers
    # pueden aportar la IP real del cliente; cualquier otro peer (p. ej. un
    # cliente directo en la red interna) cuenta por su propia IP y no puede
    # rotar su cubo falsificando la cabecera.
    forwarded_allow_ips: str = "172.16.0.0/12"
    financial_document_retention_days: int = Field(default=2555, ge=1)
    # Retencion de la pregunta cruda de chat (chat_telemetry_events). El
    # evento agregado (ruta/modelo/latencia) no se publica fuera del tenant.
    chat_telemetry_retention_days: int = Field(default=90, ge=1)
    # Retencion de product_events (medicion de recurrencia propia, actor
    # seudonimizado y props enumeradas): 400 dias cubre cohortes D30 de un
    # ano entero; despues la purga de retencion los borra.
    # Env: PRODUCT_EVENT_RETENTION_DAYS.
    product_event_retention_days: int = Field(default=400, ge=1)
    # Purga automatica: encendida por defecto (2026-12-15) SOLO en modo
    # dry-run (retention_dry_run=True): cuenta lo que purgaria y no borra.
    # Salir del simulacro (RETENTION_DRY_RUN=false) es decision del operador.
    retention_job_enabled: bool = True
    retention_dry_run: bool = True
    retention_batch_limit: int = Field(default=500, ge=1, le=10000)
    # Legacy setting remains parse-compatible; consumers cap freshness at 24h.
    market_price_max_age_days: int = Field(default=1, ge=0, le=30)

    database_url: str = "sqlite:///./portfolio_research_os.db"
    # Pool SQLAlchemy SOLO para Postgres (database.py ignora estos valores con
    # sqlite). Backend: 10+10 conexiones; workers: 4+2 via compose. Juntos
    # quedan muy por debajo de max_connections=200 del Postgres de prod.
    db_pool_size: int = Field(default=10, ge=1, le=200)
    db_max_overflow: int = Field(default=10, ge=0, le=200)
    # Espera maxima por una conexion del pool. 30 s es el valor de los
    # workers (una tarea encolada puede esperar); en el proceso HTTP esa
    # espera supera el presupuesto del cliente web (8 s lecturas rapidas,
    # 15 s global, lib/research/client.ts): la pagina ya declaro timeout y
    # reintento apilando otra peticion, mientras el hilo del backend seguia
    # retenido hasta 30 s esperando conexion para acabar en un 500 que ya
    # nadie leia. El proceso HTTP baja a 5 s por defecto (ver
    # apply_pool_timeout_default) y responde 503 reintentable dentro del
    # presupuesto del cliente.
    db_pool_timeout: float = Field(default=30.0, gt=0, le=300)
    db_pool_recycle: int = Field(default=3600, ge=0)
    # Defensa de red tras los commits de #1657: una transaccion abierta y
    # olvidada en un worker no puede bloquear tablas mas de 2 minutos. Solo
    # Postgres (se pasa via connect_args options); 0 lo desactiva.
    idle_in_transaction_session_timeout_ms: int = Field(default=120000, ge=0)
    # A14 (leccion A11): techo por consulta para que una sola SQL lenta no
    # retenga una conexion del pool sin limite. El compose lo activa en el
    # backend HTTP (60 s) y lo deja a 0 en workers/scheduler, cuyos
    # backfills legitimos superan ese techo. A16: medido en produccion que
    # la variable NO llegaba al contenedor backend (compose de la VM
    # desactualizado respecto al repo) y el techo llevaba apagado desde
    # #8034 sin que nada lo delatara hasta la sonda de #8081
    # (statement_timeout_ms: 0). Por eso el defecto ya no es 0 a secas:
    # ver apply_statement_timeout_default.
    db_statement_timeout_ms: int = Field(default=0, ge=0)
    thesis_graph_checkpoint_path: Path = Path("./storage/thesis_graph_checkpoints.db")
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    duckdb_path: Path = Path("./storage/analytics.duckdb")
    # Retrieval hibrido denso+sparse sobre Qdrant (ver app/services/rag.py y
    # app/services/hybrid_retrieval.py). Todo aditivo y apagado por defecto:
    # con los defaults el RAG se comporta exactamente como antes.
    # backend denso: "fastembed" (ONNX CPU, mismo modelo/dims/vectores que
    # sentence-transformers) o "sentence-transformers" (legacy).
    rag_embedding_backend: str = "fastembed"
    # Modelo denso por defecto: MISMO modelo y dims (384) que produccion.
    # Cambiar de modelo con mismos dims conserva la coleccion pero mezcla
    # espacios: reindexar con RAGIndex().rebuild_tenant por tenant.
    # Cambiar de dims exige coleccion nueva (rag_collection) + rebuild.
    rag_dense_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    rag_dense_dims: int = Field(default=384, ge=1, le=4096)
    # Override opt-in de coleccion (None = la historica
    # "portfolio_research_documents"). Solo para cambios de dims/modelo.
    # Migracion e5-large (W-G4): la coleccion versionada es
    # "portfolio_research_documents_v2" (1024 dims); se puebla con
    # scripts/reindex_tenant_vectors.py --target v2 y se activa con
    # RAG_COLLECTION + RAG_DENSE_MODEL=intfloat/multilingual-e5-large +
    # RAG_DENSE_DIMS=1024. Sin reindexar antes, la busqueda falla en
    # silencio (dims) y la ingesta rechaza con error: fail-closed.
    rag_collection: str | None = None
    # Sparse sibling (BM25 estadistico via fastembed, ~10 MB, multilingue).
    # Apagado por defecto: la ingesta/busqueda densa no cambia.
    rag_hybrid_enabled: bool = False
    rag_sparse_model: str = "Qdrant/bm25"
    rag_sparse_vector_name: str = "bm25"
    # Fusion RRF (lado cliente, igual semantica que el RRF de Qdrant >= 1.10;
    # k y pesos configurables sin depender de la version del servidor. Prod ya
    # va en 1.19.2 (los pesos de servidor, >= 1.17, serian posibles; la fusion
    # sigue en cliente: mismo resultado, sin acoplar al despliegue).
    rag_rrf_k: int = Field(default=60, ge=1, le=1000)
    rag_dense_weight: float = Field(default=1.0, ge=0.0, le=100.0)
    rag_sparse_weight: float = Field(default=1.0, ge=0.0, le=100.0)
    # Reranker cross-encoder opcional en el camino legacy (W-G4). Vacio =
    # desactivado (comportamiento actual). Con modelo, search() reordena los
    # `rag_reranker_candidates` mejores por el score del reranker y devuelve
    # `limit`. Mismo modelo recomendado que knowledge_rag (multilingue,
    # Apache-2.0): BAAI/bge-reranker-v2-m3-int8 (~570 MB). jina-reranker-v2
    # es CC-BY-NC: no usar. Ante fallo del reranker, la busqueda devuelve el
    # orden previo (RRF/denso) con warning, nunca 500.
    rag_reranker_model: str = ""
    # Ventana de candidatos que llega al reranker (misma idea que
    # knowledge_rag_candidates: por encima de 100 no entraban mas aciertos
    # en el piloto de conocimiento).
    rag_reranker_candidates: int = Field(default=100, ge=10, le=500)
    # Umbral minimo del score denso del indice legacy (rag.py). 0.0 = sin
    # corte (default historico): no hay calibracion para la coleccion MiniLM
    # historica; el 0.12 de knowledge_rag solo vale para e5-large. El corte
    # se aplica antes del reranker y nunca a la fusion RRF (otra escala).
    rag_min_score: float = Field(default=0.0, ge=-1.0, le=1.0)
    # Umbral del cross-encoder en el rerank del indice legacy. None = sin
    # corte; con valor se exige puntuacion finita por encima (misma regla
    # que knowledge_rag_min_rerank_score).
    rag_min_rerank_score: float | None = None
    # RAG de conocimiento profesional (app/services/knowledge_rag/). Coleccion
    # PROPIA, separada de portfolio_research_documents. APAGADO por defecto:
    # el piloto de 2026-12-07 (evals/rag/knowledge_pilot/) NO pasa
    # citation_precision (0,228 >= 0,60) ni abstencion (0,0 >= 0,85), asi que
    # la pata v2 solo se enciende tras un piloto aprobado. Mientras tanto es
    # solo kill-switch de la pata v2 (API y frontera, con nota) y su estado
    # NO cambia el comportamiento del camino legacy, que siguen gobernando
    # CAVAAI_ENABLE_VECTOR_CHAT / CAVAAI_ENABLE_VECTOR_SEARCH. Ver
    # app/services/unified_retrieval.py y docs/knowledge-rag.md.
    knowledge_rag_enabled: bool = False
    retrieval_diagnostics_enabled: bool = False
    # La coleccion por defecto va con el denso por defecto: v2 es 1024 dims
    # (e5-large); knowledge_rag_v1 era la del piloto a 384 (MiniLM).
    knowledge_rag_collection: str = "knowledge_rag_v2"
    # Directorio (montado) del que el actor puede leer ficheros. La API NUNCA
    # acepta rutas absolutas ni sube bytes: solo nombres relativos a este dir.
    knowledge_rag_inbox_dir: Path = Path("./storage/knowledge_inbox")
    # Staging de exportaciones internas; en prod va fuera del inbox manual RO.
    knowledge_rag_export_dir: Path | None = None
    # Alta HTTP de ficheros reservada a operacion. Vacio: fallo cerrado.
    knowledge_rag_ingest_operator_token: SecretStr = SecretStr("")
    # Consulta técnica directa: permiso de lectura separado del alta HTTP.
    knowledge_rag_query_operator_token: SecretStr = SecretStr("")
    knowledge_rag_max_file_mb: int = Field(default=60, ge=1, le=500)
    # Guarda de disco: el VM va justo. Ingesta rechazada si queda menos libre.
    knowledge_rag_min_free_gb: float = Field(default=3.0, ge=0.0, le=1000.0)
    # Chunks: margen bajo el truncado de ambos densos (MiniLM 256 wp, e5-large 512 wp).
    knowledge_rag_child_max_tokens: int = Field(default=200, ge=32, le=250)
    knowledge_rag_child_overlap_tokens: int = Field(default=50, ge=0, le=100)
    knowledge_rag_parent_max_tokens: int = Field(default=900, ge=200, le=4000)
    # Docling minimo: sin OCR, sin VLM, sin ASR. Tablas: "fast" (~145 MB) o
    # "accurate" (~213 MB).
    knowledge_rag_docling_ocr: bool = False
    knowledge_rag_docling_table_mode: str = "fast"
    # Reranker CPU opcional (vacio = desactivado). Ver docs/knowledge-rag.md.
    knowledge_rag_reranker_model: str = ""
    # Ventana de candidatos (denso+sparse fusionados por RRF) que llega al
    # reranker. Medida offline sobre el dataset piloto (38 casos, hit@6):
    # 40 -> 21/38; 100 -> 26/38. Por encima de 100 no entran mas aciertos
    # cross-lingual con este reranker (limite conocido: ver docs/knowledge-rag.md).
    knowledge_rag_candidates: int = Field(default=100, ge=10, le=500)
    # Coste del reranker (A18, medido en la VM ARM): rerankear los 100
    # candidatos con pasajes legacy completos (media ~1.900 caracteres)
    # tardaba minutos por consulta y OOM en cgroups de 2,5-4 GiB con
    # e5-large co-residente. Solo los primeros `rerank_pool` candidatos
    # RRF se rerankean y cada pasaje se trunca a `rerank_passage_chars`
    # para el cross-encoder (0 = sin truncar). Valores evaluados con la
    # eval de doctrina; subirlos exige re-evaluar latencia y recall.
    knowledge_rag_rerank_pool: int = Field(default=32, ge=6, le=500)
    knowledge_rag_rerank_passage_chars: int = Field(default=1024, ge=0, le=20000)
    # Puertas de abstencion. El denso de e5 vive en 0,7-0,9 incluso para ruido;
    # el discriminador real es el reranker (logits). 0.12 es el default
    # historico de retrieval; el umbral de reranker se fija con el piloto.
    knowledge_rag_min_dense_score: float = Field(default=0.12, ge=-1.0, le=1.0)
    knowledge_rag_min_rerank_score: float | None = None
    # Traduccion de consulta ES->EN (F372): si la pregunta parece espanol se
    # busca TAMBIEN con su traduccion al ingles (la biblioteca mezcla doctrina
    # EN y ES y BM25 no cruza idiomas). Solo el modelo gratuito verificado;
    # sin clave o con el proveedor caido degrada a buscar solo con la original.
    knowledge_rag_query_translation: bool = True
    knowledge_rag_query_translation_timeout_s: float = Field(default=12.0, ge=1.0, le=120.0)
    # Deadline de la pata v2 dentro del chat (A19): la busqueda corre en un
    # hilo con single-flight; si vence, el chat degrada a legacy/lexico con
    # nota en vez de comerse el presupuesto total (45 s servidor / 55 s
    # cliente) bloqueando el event loop. Medido en la VM: una busqueda v2
    # (pool 32 + pasaje 1024) tarda ~60 s/caso a 2 CPU con la VM cargada y
    # minutos a 0,5 CPU; sin deadline la primera pregunta de doctrina deja
    # el chat sin respuesta util.
    knowledge_rag_search_timeout_s: float = Field(default=20.0, ge=1.0, le=120.0)
    # Margen de memoria del cgroup exigido antes de cargar e5-large +
    # reranker EN ESTE proceso (A19): medido en prod, una busqueda v2 sube
    # el anon del contenedor ~2,9 GiB; el backend tiene cap 2,5 GiB con
    # ~0,77 GiB ya usados, asi que cargarlos ahi arriesga OOM del proceso
    # entero. Sin margen, la pata v2 se omite con nota (degradacion honesta)
    # hasta que ops suba el limite o mueva la busqueda al worker. 0 = sin
    # guarda. Una vez los modelos estan calientes en el proceso no se
    # re-exige: el margen ya esta consumido por ellos.
    knowledge_rag_min_headroom_gb: float = Field(default=2.4, ge=0.0, le=16.0)
    # Modelo denso PROPIO del conocimiento (ganador v2c del piloto: e5-large
    # multilingue + reranker). NO se reusa rag_dense_model: el legacy tiene su
    # propio modelo y su propia coleccion (hoy MiniLM 384; la migracion e5
    # del legacy usa portfolio_research_documents_v2 y sus propios settings).
    # Cambiar este modelo exige coleccion NUEVA: knowledge_rag_v2 lleva
    # 1024 dims.
    knowledge_rag_dense_model: str = "intfloat/multilingual-e5-large"
    knowledge_rag_dense_dims: int = Field(default=1024, ge=1, le=4096)
    # Noticias en Qdrant (W-G2, ver app/services/news_rag.py). Coleccion
    # PROPIA, separada de knowledge_rag_v2 y de portfolio_research_documents.
    # Apagado por defecto: sin el flag ni la ingesta ni la busqueda RAG
    # tocan Qdrant; la valoracion usa el pack de evidencia desde la BD
    # (app/services/news_valuation.py). Geometria = la del RAG de
    # conocimiento (knowledge_rag_dense_model/dims): la migracion de
    # embeddings es de W-G4, no de este flag.
    news_rag_enabled: bool = False
    news_rag_collection: str = "news_rag_v1"
    news_rag_max_age_days: int = Field(default=90, ge=1, le=365)
    news_rag_half_life_days: float = Field(default=30.0, ge=1.0, le=365.0)
    news_rag_top_k: int = Field(default=5, ge=1, le=20)
    minio_endpoint: str = "localhost:9002"
    minio_access_key: str = "portfolio"
    minio_secret_key: str = "portfoliosecret"
    minio_bucket: str = "research"
    # Region S3. Vacia con MinIO (el SDK la autodetecta); "garage" con Garage,
    # que la fija en s3_region de garage.toml.
    minio_region: str = ""
    document_storage_backend: str = "minio"
    # Mongo (auth Better Auth del frontend). Se valida aqui solo para poder
    # rechazar credenciales por defecto en produccion; el data-engine no
    # conecta a Mongo.
    mongodb_uri: str | None = Field(default=None, repr=False)

    # BCT-05: canal interno scheduler -> Next para proyectar alias de comunidad.
    # Apagado por defecto; clave DEDICADA (distinta de RESEARCH_AUTH_SECRET) y
    # el data-engine sigue sin conectar a Mongo. Activarlo es de despliegue.
    community_alias_sync_enabled: bool = False
    community_alias_sync_secret: str = Field(default="", repr=False)
    community_alias_sync_base_url: str = ""

    finnhub_api_key: str | None = None
    # Consenso de analistas (Finnhub /stock/recommendation): la licencia FREE
    # es de uso personal, asi que solo se sirve al tenant de Nico. True SOLO
    # cuando exista licencia comercial (decision de Nico, no casual).
    analyst_consensus_open_to_all: bool = False

    # Mercado cripto (Kraken/Coinbase): sus terminos limitan la visualizacion al
    # uso propio/personal (docs/cripto-terminos.md). False = solo el tenant
    # personal de Nico. True SOLO con permiso escrito de las fuentes o fuentes
    # con licencia de redistribucion (decision de Nico, no casual).
    cripto_market_open_to_all: bool = False

    # Activa el ciclo del escaner cripto (PR 11): encendido por defecto
    # (2026-12-15) SOLO para el piloto privado del tenant personal; mientras
    # cripto_market_open_to_all sea False, el ciclo solo corre para
    # PERSONAL_USE_TENANT_ID (fijado en el actor, no por tenant que pida).
    cripto_escaner_activo: bool = True

    # Ingesta de hechos relevantes CNMV (OIR) a news_events cada 30 min.
    # Encendida por defecto (2026-12-15). Env: CNMV_OIR_INGESTION_ENABLED.
    # Cuota de polling CNMV no acreditada; 1 GET/tenant/corrida vía pacer
    # compartido (1 req/s global): vigilar 429/bloqueo tras desplegar.
    cnmv_oir_ingestion_enabled: bool = True
    # Superficie de participaciones significativas CNMV (PS-ES) ya ingeridas:
    # lector para tesis/ficha y seccion propia en el tool Cerebro 13D/G.
    # Encendido por defecto (2026-12-15); apagar con CNMV_PS_SURFACE_ENABLED=false.
    cnmv_ps_surface_enabled: bool = True
    # Job diario de posiciones cortas (CNMV/FINRA/AMF) para cartera y
    # seguimiento: sin el, solo se refrescaba al abrir la ficha y las
    # alertas shorts_rising no reaccionaban solas. Encendido por defecto
    # (2026-12-15); apagar con SHORTS_WATCHLIST_REFRESH_ENABLED=false.
    shorts_watchlist_refresh_enabled: bool = True

    # Disparo diario del scheduler de la captura (apagable sin tocar codigo;
    # solo actua si el tenant esta autorizado por consensus_allowed).
    analyst_consensus_daily_capture_enabled: bool = True
    # Vendor de quotes/profile del screener real ("finnhub" | "yahoo").
    # Env: SCREENER_QUOTE_VENDOR. Default Finnhub (comportamiento actual).
    screener_quote_vendor: str = "finnhub"
    # Opt in only after dedicated consumer and measured memory budget are ready.
    ibkr_dedicated_sync_enabled: bool = False
    ibkr_flex_token: str | None = None
    ibkr_flex_query_id: str | None = None
    # Tenant dueño del token Flex (cuenta propietaria). Sin él la sincronizacion
    # periodica no corre: el token es de UNA cuenta y nunca se reparte por tenants.
    ibkr_flex_tenant_id: int | None = None
    # Cuenta IBKR esperada (p. ej. U1234567): sin ella la sync no borra nada.
    ibkr_flex_account_id: str | None = None
    # Declaracion del operador: la consulta con ESTE id es de cuenta completa (sin
    # filtros, todas las secciones). Debe coincidir con IBKR_FLEX_QUERY_ID para que
    # la sync pueda cerrar posiciones; el XML por si solo no lo prueba.
    ibkr_flex_complete_query_id: str | None = None
    # A7: dias que se conservan las filas crudas de FOTO del Flex (posiciones,
    # caja, FX, NAV). Los eventos (operaciones, dividendos) no caducan nunca.
    # 0 = sin poda. Env: IBKR_RAW_ROWS_RETENTION_DAYS.
    ibkr_raw_rows_retention_days: int = 400
    # SEC fair-access: exige UA declarado con contacto; bloquea placeholders
    # tipo example.com con 403. Este valor verificado 200 desde prod (25/9).
    # OJO: este default es un fallback LOCAL no contactable (el dominio .local
    # no existe). En produccion manda SEC_USER_AGENT del .env con un contacto
    # real; la SEC puede bloquear UAs sin contacto verdadero.
    sec_user_agent: str = "GerarAI research contact@gerarai.local"
    # Directorio con snapshots EDGAR (manifest.json ticker->CIK,
    # companyfacts/CIK##########.json, submissions/CIK##########.json).
    # La SEC bloquea las IPs de datacenter; los snapshots se generan fuera
    # (PC residencial, espejo) y se despliegan con la app.
    sec_snapshot_dir: str | None = None
    # Resiliencia del cliente SEC directo (sin proxies ni cambio de IP):
    # cache en memoria de respuestas JSON, reintentos con backoff ante
    # 429/5xx/red y fallback a EDGAR full-text search (efts.sec.gov) para el
    # listado de filings cuando submissions falla. Env: SEC_CACHE_TTL_SECONDS,
    # SEC_MAX_RETRIES, SEC_EFTS_FALLBACK_ENABLED.
    sec_cache_ttl_seconds: float = Field(default=900.0, ge=0)
    sec_max_retries: int = Field(default=3, ge=0, le=8)
    sec_efts_fallback_enabled: bool = True
    # Dataset de HuggingFace que actua como mirror resiliente de la SEC
    # (companyfacts/submissions). Cuando esta configurado y la SEC rechaza
    # con 401/403 (ban de IP de datacenter), la ingesta lee el mismo JSON
    # oficial desde el mirror - solo ante esos codigos: un 404 de la SEC es
    # un fallo de dato y nunca se desvia al mirror. El mirror se sirve solo
    # si su manifest declara synced_at reciente (<= 48h): dato viejo nunca
    # se sirve como fresco. Vacio = solo SEC directo.
    sec_hf_mirror_dataset: str | None = None
    # Emision de jobs process_document para filings SEC desde el worker.
    # La SEC bloquea las IPs de datacenter (403 permanente en OCI): esos
    # jobs siempre fallan y envenenaron la cola default (5276 mensajes,
    # F359). False = no emitirlos; la metadata de filings SEC sigue
    # entrando via el mirror HF (sec_hf_mirror_dataset) sincronizado por
    # GitHub Actions. True solo donde la SEC sea alcanzable (dev local).
    sec_document_jobs_enabled: bool = False
    # Tope de process_document encolados por pasada IR/SEC: sin el, una
    # pagina IR con cientos de comunicados reencolaba todo cada hora
    # (677 docs de KRKNF en la cola default el 5-nov-2026, host al 95 % CPU).
    # Lo que excede el tope entra en ticks siguientes; nada se pierde.
    document_enqueue_max_per_poll: int = 50
    # Concurrencia maxima de ingesta pesada (descarga + extraccion + embeddings)
    # por proceso worker: Docling y el fallback de embeddings queman CPU/RAM;
    # con varios hilos en default, N ingestas simultaneas tumban el host.
    document_ingest_max_concurrency: int = 1
    # Opt-out operativo de ingesta de documentos, sin despliegue de codigo:
    # "10:KRKNF,2:PNG.V" excluye ese ticker en ese tenant; "TICKER" en todos.
    document_ingest_exclusions: str = ""
    # Pipeline de ingesta en dos carriles (MarkItDown rapido / Docling
    # estructura / pypdf clasico; ver app/services/docling_pipeline.py).
    # Activo por defecto SI la dependencia opcional esta instalada; ausente,
    # degrada con warnings ("docling/markitdown no instalado"), nunca rompe.
    # docling_async_only=True restringe el conversor ML pesado (0.3-3 s/pag
    # en CPU) al worker Dramatiq (actor process_document_structured): en la
    # ruta sincrona de FastAPI un PDF con estructura se sirve con el carril
    # rapido y queda marcado para reproceso. Solo desactivar puntualmente en
    # scripts locales, jamas en serving de produccion.
    docling_lane_enabled: bool = True
    docling_async_only: bool = True
    markitdown_enabled: bool = True
    # Ingesta SEC paralela basada en edgartools (edgartools_ingestion_service).
    # Apagada por defecto: via nueva con dependencia de bus-factor 1 y el
    # enchufado al scheduler/Dramatiq es un follow-up cuando BUG-1 cierre.
    # Env: EDGARTOOLS_ENABLED.
    edgartools_enabled: bool = True  # via cableada como fallback de lectura 13F; EDGARTOOLS_ENABLED=false = kill switch
    # Snapshot edgartools (manifest.json con synced_at + companyfacts/ +
    # submissions/ + filings/): mismo patron que sec_snapshot_dir. En
    # produccion (OCI, IP baneada por la SEC con 403 permanente) es la UNICA
    # fuente: funciona sin red una vez construido el snapshot. Env:
    # EDGARTOOLS_SNAPSHOT_DIR.
    edgartools_snapshot_dir: str | None = None
    # Identidad para edgar.set_identity ("Nombre email@dominio"): la SEC exige
    # UA declarado con contacto. Vacio = se deriva de sec_user_agent. Env:
    # EDGARTOOLS_IDENTITY.
    edgartools_identity: str | None = None
    # Tope de peticiones/segundo a la SEC via edgartools (maximo SEC: 10).
    # Env: EDGARTOOLS_REQUESTS_PER_SECOND.
    edgartools_requests_per_second: float = Field(default=8, ge=0.1, le=10)
    # Directorio con snapshots ESEF (manifest.json issuers LEI->{ticker,...},
    # snapshots/<LEI>.json normalizados desde filings.xbrl.org). Mismo motivo
    # que SEC: los datos viajan con la app, nunca se piden en caliente.
    esef_snapshot_dir: str | None = None
    # Web Push (PWA): claves VAPID propias, gratis, sin proveedor de pago.
    # Apagado por defecto. Env: WEB_PUSH_ENABLED, VAPID_PUBLIC_KEY,
    # VAPID_PRIVATE_KEY, VAPID_SUBJECT (mailto: o https:). La clave publica la
    # lee el navegador para suscribirse; la privada firma cada envio.
    web_push_enabled: bool = False
    vapid_public_key: str | None = None
    vapid_private_key: str | None = Field(default=None, repr=False)
    vapid_subject: str | None = None
    web_push_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # Seguimiento de errores en produccion, sin dependencias ni proveedor de
    # pago: un DSN con el protocolo de Sentry (GlitchTip autoalojado es gratis
    # y lo habla). Apagado si no hay DSN. Env: ERROR_TRACKING_DSN,
    # ERROR_TRACKING_ENVIRONMENT (por defecto APP_ENV).
    error_tracking_dsn: str | None = Field(default=None, repr=False)
    error_tracking_environment: str | None = None
    # Guarda cada error 500/de worker por firma en la tabla error_events (autoarreglo).
    error_events_enabled: bool = True
    # Vigilante de error_events (alerta por Telegram al propietario). APAGADO por
    # defecto: se activa aparte cuando se ordene. Env: ERROR_WATCHER_ENABLED.
    error_watcher_enabled: bool = False
    # Autoarreglo: pasa las firmas LOGICA nuevas a en_curso (cola minima del piloto).
    # APAGADO: el flujo de autoarreglo aun no esta activo. Env: ERROR_WATCHER_AUTOFIX_ENABLED.
    error_watcher_autofix_enabled: bool = False
    # Retencion de error_events (resueltas >30 dias, tope de filas, cubos >48 h).
    # Encendida por defecto (2026-12-15) SOLO en simulacro: no borra hasta
    # poner ERROR_EVENTS_RETENTION_DRY_RUN=false (decision del operador).
    # Env: ERROR_EVENTS_RETENTION_ENABLED, ERROR_EVENTS_RETENTION_DRY_RUN.
    error_events_retention_enabled: bool = True
    error_events_retention_dry_run: bool = True
    # SHA del build desplegado (APP_BUILD_SHA): /client-errors descarta ChunkLoadError de builds viejos.
    app_build_sha: str = ""
    telegram_link_secret: str | None = Field(default=None, repr=False)
    # Lectura de Asistenta (GET /api/asistenta/*): APAGADA por defecto.
    # Encenderla exige ademas el flag y el secreto espejo en Asistenta
    # (PA_GERARAI_LECTURA_V2 + vault gerarai:lectura-secret/resumen-secret)
    # y el chat vinculado confirmado. Secretos propios, distintos del de
    # vinculacion. Env: ASISTENTA_LECTURA_ENABLED / ASISTENTA_LECTURA_SECRET
    # / ASISTENTA_RESUMEN_SECRET.
    asistenta_lectura_enabled: bool = False
    asistenta_lectura_secret: str | None = Field(default=None, repr=False)
    asistenta_resumen_secret: str | None = Field(default=None, repr=False)
    # Servidor MCP de solo lectura (POST /api/mcp): ENCENDIDO por defecto
    # (2026-12-16). Se anuncia en landing, /developers y
    # /.well-known/mcp.json, asi que nacer apagado dejaba al usuario que
    # crea su clave en Ajustes con un 404. No abre nada anonimo: sin clave
    # API valida responde 401, los scopes de la clave deciden las
    # herramientas y el tenant sale de la clave, nunca del cliente. El
    # token de operador es opcional (solo maestro). Apagar con
    # MCP_SOLO_LECTURA_ENABLED=false (responde 404).
    # Env: MCP_SOLO_LECTURA_ENABLED / MCP_SOLO_LECTURA_TOKEN /
    # MCP_SOLO_LECTURA_RATE_LIMIT_PER_MINUTE / MCP_SOLO_LECTURA_ALLOWED_ORIGIN.
    # MCP_SOLO_LECTURA_CARTERA_*/CUENTA_* quedan como compatibilidad: la
    # ruta ya no los usa, mandan los scopes de la clave.
    mcp_solo_lectura_enabled: bool = True
    mcp_solo_lectura_token: str | None = Field(default=None, repr=False)
    mcp_solo_lectura_cartera_enabled: bool = False
    mcp_solo_lectura_cartera_tenant_id: int | None = None
    # Datos de cuenta por MCP (tesis, valoracion, moat, noticias, watchlist,
    # alertas, DCA, metricas...): tercer permiso, tambien fail-closed.
    # Env: MCP_SOLO_LECTURA_CUENTA_ENABLED / MCP_SOLO_LECTURA_CUENTA_TENANT_ID.
    mcp_solo_lectura_cuenta_enabled: bool = False
    mcp_solo_lectura_cuenta_tenant_id: int | None = None
    mcp_solo_lectura_rate_limit_per_minute: int = Field(default=60, ge=1, le=600)
    mcp_solo_lectura_allowed_origin: str | None = None
    telegram_enabled: bool = False
    telegram_bot_token: str | None = Field(default=None, repr=False)
    # Nombre publico del bot (sin @) para abrirlo desde Ajustes. No es secreto.
    # Env: TELEGRAM_BOT_USERNAME.
    telegram_bot_username: str | None = None
    telegram_chat_id: str | None = None
    telegram_api_base_url: str = "https://api.telegram.org"
    telegram_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    # Webhook propio del bot (POST /api/telegram/webhook): secreto que se
    # registra en setWebhook como secret_token y Telegram devuelve en la
    # cabecera X-Telegram-Bot-Api-Secret-Token. Sin secreto (>=32) el
    # webhook responde 503: fail-closed, la app sigue igual. Alternativa
    # polling: no activar webhook y usar el relay de Asistenta existente.
    # Env: TELEGRAM_WEBHOOK_SECRET.
    telegram_webhook_secret: str | None = Field(default=None, repr=False)
    # Aprobación de tesis por Telegram (human-in-the-loop mínimo viable).
    # Apagado por defecto: sin este flag no se envía nada ni se sondea nada.
    # Env: TELEGRAM_APPROVAL_ENABLED.
    telegram_approval_enabled: bool = False
    # Fichero donde el poller persiste el offset de getUpdates.
    # Env: TELEGRAM_APPROVAL_STATE_PATH.
    telegram_approval_state_path: str = "./storage/telegram_approval_offset"
    # Intervalo del poller entre pasadas getUpdates (solo scripts/poller).
    # Env: TELEGRAM_APPROVAL_POLL_INTERVAL_SECONDS.
    telegram_approval_poll_interval_seconds: int = Field(default=15, ge=5, le=300)
    # Senales insider (Form 4 EDGAR): alerta Telegram 'insider buy' apagada
    # por defecto. Env: INSIDER_ALERTS_ENABLED.
    insider_alerts_enabled: bool = False
    # Alertas combinadas (varias condiciones con «todas»/«alguna») y por
    # cruce de medias móviles: encendidas por defecto (2026-12-15). Con el
    # flag apagado la API rechaza crearlas/editarlas y el motor no evalúa
    # las ya guardadas.
    # Env: ALERTAS_COMBINADAS_ENABLED.
    alertas_combinadas_enabled: bool = True
    # Correo saliente por SMTP (canal "email" de las alertas). Vacio = sin SMTP:
    # el canal email cae al webhook ALERT_EMAIL_WEBHOOK_URL si existe y si no
    # queda "not_configured". Con Gmail hace falta una contrasena de aplicacion
    # (no la de la cuenta). La contrasena nunca se registra en logs.
    # Env: SMTP_HOST / SMTP_PORT / SMTP_USERNAME / SMTP_PASSWORD / SMTP_FROM /
    # SMTP_STARTTLS / SMTP_SSL / SMTP_TIMEOUT_SECONDS / ALERT_EMAIL_TO.
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = Field(default=None, repr=False)
    smtp_from: str | None = None
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    # Destinatarios separados por comas.
    alert_email_to: str | None = None
    # URL publica para el CTA de los correos (p. ej. https://gerarai.es).
    # Vacia = el correo se manda sin boton, nunca con un enlace inventado.
    app_url: str = ""
    # Silencio nocturno de la entrega externa (Telegram/push/correo): ventana
    # diaria HH:MM en hora local; la alerta se difiere al fin de la ventana,
    # nunca se pierde, y la severidad critical lo atraviesa. Vacio = apagado.
    # Env: ALERT_QUIET_HOURS_START / ALERT_QUIET_HOURS_END /
    # ALERT_QUIET_HOURS_TIMEZONE (p. ej. 23:00, 08:00, Europe/Madrid).
    alert_quiet_hours_start: str | None = None
    alert_quiet_hours_end: str | None = None
    alert_quiet_hours_timezone: str = "Europe/Madrid"
    # Los destinos GLOBALES (ALERT_EMAIL_TO por SMTP, ALERT_EMAIL_WEBHOOK_URL,
    # ALERT_PUSH_WEBHOOK_URL y el TELEGRAM_CHAT_ID de aprobacion de tesis) son
    # del propietario: con varios usuarios, solo las alertas de SU cuenta
    # salen por ellos; las de los demas quedan "not_configured" (sin fuga).
    # Env: GLOBAL_ALERT_OWNER_USER_ID = id de usuario (better-auth) del
    # propietario. Vacio = la primera cuenta creada (tenant activo de id mas bajo).
    global_alert_owner_user_id: str | None = None
    # DCA_EVALUATION_ENABLED: la evaluacion diaria de senales DCA (guarda el
    # nivel 1X-4X de watchlist + cartera). Es independiente de los avisos: con
    # DCA_ALERTS_ENABLED=false se sigue evaluando y solo se callan los avisos.
    dca_evaluation_enabled: bool = True
    # Senales DCA por niveles (1X-4X + recortes) sobre watchlist + cartera.
    # Encendidas por defecto (2026-12-15), recortes incluidos, canal base
    # solo in_app (sin correo salvo configuracion explicita).
    # DCA_ALERT_MIN_LEVEL: nivel minimo de compra que avisa (1-4) salvo ajuste
    # por ticker. DCA_ALERT_TRIMS: avisar tambien de las zonas de recorte.
    # DCA_ALERT_CHANNELS: canales base; Telegram se anade solo si el tenant
    # tiene suscripcion "dca_levels" con chat vinculado.
    dca_alerts_enabled: bool = True
    dca_alert_min_level: int = Field(default=2, ge=1, le=4)
    dca_alert_trims: bool = True
    # Cierre mas antiguo (dias naturales) con el que aun se emite una senal DCA.
    dca_max_data_age_days: int = Field(default=14, ge=1, le=90)
    dca_alert_channels: str = "in_app"
    # Avisos de nivel por valoracion (margen de seguridad sobre el valor
    # justo): misma semantica que DCA_ALERTS_ENABLED, encendidos por
    # defecto (2026-12-15) solo in_app.
    # VALUATION_ALERT_CHANNELS: canales base ("in_app" por defecto).
    valuation_alerts_enabled: bool = True
    valuation_alert_channels: str = "in_app"
    # Avisos de proximos resultados (earnings) de watchlist + cartera, estilo
    # Investing: ventanas de 7 dias, 1 dia y el propio dia sobre las fechas ya
    # refrescadas en earnings_dates. Encendidos por defecto (2026-12-15) con
    # canal base solo in_app (antes in_app,email: sin correo por defecto).
    # EARNINGS_ALERT_CHANNELS: canales base; Telegram/push se anaden solo con
    # la suscripcion "earnings" activa.
    earnings_alerts_enabled: bool = True
    earnings_alert_channels: str = "in_app"
    # Briefings de sesión (apertura, mediodía, cierre) y resumen semanal del
    # lunes. Apagado por defecto: el scheduler no registra el job, no se
    # emite ninguna alerta y no hay llamada al modelo. Encender con
    # SESSION_BRIEFINGS_ENABLED=true y reiniciar el proceso (el scheduler lee
    # el flag al arrancar). Cada usuario lo activa además en Alertas.
    # Festivos y medios días salen del calendario de la bolsa (XNYS, XMAD,
    # XLON). El resumen del lunes usa el LLM ya configurado, tope 480 tokens,
    # caché de respuestas y una llamada por usuario y semana.
    session_briefings_enabled: bool = False
    # Langfuse Cloud EU shadow tracing (stage 3): SOLO observabilidad.
    # Apagado por defecto; nunca es fuente de verdad de negocio (eso es
    # Postgres). Sin payloads: solo metadatos de la allowlist. Muestreo del
    # 10% en corridas OK; los fallos se trazan siempre (buffer en memoria).
    # Env: LANGFUSE_ENABLED / LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY /
    # LANGFUSE_HOST / LANGFUSE_SAMPLE_RATE.
    langfuse_enabled: bool = False
    # Generación multidioma (i18n B). Encendido por defecto (2026-12-15):
    # la cabecera X-GerarAI-Language (es/en, conjunto cerrado; otro valor
    # cae a es) fija el idioma de generación de la petición autenticada
    # (bind_request_language en private_dependencies) y, sin cabecera, manda
    # la preferencia guardada del tenant o español. Apagado
    # (I18N_GENERATION_ENABLED=false): TODO se genera en español.
    # Env: I18N_GENERATION_ENABLED.
    i18n_generation_enabled: bool = True
    # Equipo de expertos con coordinador (app/services/expert_team). Apagado por
    # defecto (piloto con flag): tesis y chat siguen exactamente igual.
    # Encendido (EXPERT_TEAM_ENABLED=true), el equipo corre (plan → expertos
    # en paralelo → fusión → juez) y su veredicto se persiste como borrador
    # de tesis, nunca publicado (la publicación sigue exigiendo aprobación
    # humana). Env: EXPERT_TEAM_ENABLED.
    expert_team_enabled: bool = False
    # Tesis viva al dia (hitos operativos por tesis: produccion, lanzamiento,
    # permiso, capacidad, cliente, financiacion...). Encendido por defecto
    # (2026-12-15): al publicar se derivan hitos de lo ya declarado y cada noticia/documento/hecho
    # nuevo se contrasta solo contra la version publicada/final vigente.
    thesis_watch_enabled: bool = True
    # Cableado total equipo 2: un aviso de cambio de tesis ya cerrado no
    # reaparece al re-emitir el mismo ThesisChange (misma evidencia).
    # Encendido por defecto (auditoría alertas 2026-12-14): es dedup puro,
    # sin canal ni coste; con el flag apagado cada re-emisión reabría la
    # alerta resuelta y volvía el ruido. Apagar con
    # THESIS_CHANGE_CLOSED_ALERT_GUARD_ENABLED=false.
    thesis_change_closed_alert_guard_enabled: bool = True
    # Al terminar «Generar tesis» (job async), el valorador SOTP del equipo de
    # expertos propone el desglose por partes («propuesta de los agentes»).
    # Independiente de EXPERT_TEAM_ENABLED: es una llamada LLM más con
    # presupuesto; si falla, la tesis queda igual. Env THESIS_SOTP_AGENTS_ENABLED.
    thesis_sotp_agents_enabled: bool = True
    #: Lecturas del clasificador SOTP por huella nueva; con más de una gana la más conservadora.
    sotp_agents_readings: int = 1
    #: Tesis larga con marcadores sobre la propuesta (cifras del código, prosa de los expertos).
    sotp_agents_narrative_enabled: bool = True
    # Tesis v2 de nivel comité (TIR para el accionista + 15 secciones) tras la tesis; nunca la bloquea.
    thesis_v2_enabled: bool = True
    # Cableado total equipo 2: el PDF de la tesis incluye la última sección
    # del equipo de expertos (borrador aparte) rotulada como no publicada.
    # Apagado por defecto; encender con THESIS_PDF_EXPERT_SECTION_ENABLED=true.
    thesis_pdf_expert_section_enabled: bool = False
    # Equipo de expertos de la tesis (Recopilador, mezcla de analistas, escéptico) tras confirmar la tesis,
    # y su trabajo como entrada citada de la tesis v2. Independiente de EXPERT_TEAM_ENABLED (chat, workflow
    # y paso previo a la valoración): hasta tres llamadas LLM más por tesis, con tope de 180 s; si fallan o
    # vencen, la tesis y la v2 quedan igual.
    # Env THESIS_EXPERTS_ENABLED. Nico, 8-nov-2026: «Soluciona todo, que no se pierda ningún dato».
    thesis_experts_enabled: bool = True
    # Sello Lean 4 de tesis (app/services/thesis_lean): al publicar, job que
    # genera y compila la prueba de coherencia; sello solo si compila.
    # Encendido por defecto (2026-12-16, orden de Nicolas): sello opcional,
    # sin puerta; si no compila se publica sin sello. Apagar con
    # THESIS_LEAN_SEAL_ENABLED=false. El defecto en codigo importa porque
    # el swap de la VM clona el entorno del contenedor viejo.
    thesis_lean_seal_enabled: bool = True
    # Puerta de publicacion Lean (Fase 2): con esto encendido, una version
    # que no compila no se publica. Independiente del sello y apagado por
    # defecto. Env: THESIS_LEAN_GATE_ENABLED.
    thesis_lean_gate_enabled: bool = False
    # Presupuesto TOTAL del sello (sonda + compilación) en el camino de
    # aprobación: al vencer, se publica sin sello (salvo puerta encendida).
    # Techo duro 30 s en el núcleo aunque el env pida más, para que el
    # sello opcional nunca retenga una publicación en la VM ARM64.
    # Env: THESIS_LEAN_TIMEOUT_SECONDS.
    thesis_lean_timeout_seconds: float = Field(default=15.0, gt=0, le=30)
    # Cableado total equipo 2: el What-If agrega filas Position duplicadas
    # del mismo ticker (sin unicidad portfolio+company) para que su caso
    # base cuadre con el total de Cartera/Inicio. Encendido por defecto
    # (2026-12-15); apagar con WHATIF_AGGREGATE_DUPLICATE_POSITIONS_ENABLED=false.
    whatif_aggregate_duplicate_positions_enabled: bool = True
    # A24 datos: declaracion de ambito de cartera en los productores de
    # total (todas las filas del tenant frente a cartera predeterminada,
    # caja incluida/excluida/de cuenta). No cambia ninguna cifra: hace
    # visible que hoy conviven ambitos distintos bajo el mismo nombre
    # total_value, hasta que se decida el ambito canonico unico.
    # Encendido por defecto (2026-12-15). Env: PORTFOLIO_SCOPE_DECLARATION_ENABLED.
    portfolio_scope_declaration_enabled: bool = True
    # A24 motor: convencion d2656966 (valor por accion <= 0 no publicable)
    # en el punto comun de salida de los motores. standard_dcf ya la
    # aplicaba; pre_revenue ordinario/especulativo, SOTP y relativos
    # publicaban escenarios y esperado negativos como cifra. Encendido por
    # defecto (2026-12-15); apagar con
    # VALUATION_NEGATIVE_SCENARIO_ND_ENABLED=false.
    valuation_negative_scenario_nd_enabled: bool = True
    # Puerta de completitud del informe de tesis (memo/PDF): con esto
    # encendido, una version sin bloques nucleo (veredicto/escenarios,
    # finanzas, fuentes por afirmacion, hitos/cuellos, riesgos/invalidacion,
    # posicion declarada) se rotula «borrador incompleto» con los faltantes
    # y donde se buscaron, en vez de presentarse como informe profesional.
    # No bloquea la descarga ni la publicacion. Encendido por defecto
    # (2026-12-15). Env: THESIS_COMPLETENESS_GATE_ENABLED.
    thesis_completeness_gate_enabled: bool = True
    # Estandar profesional de tesis (benchmark 2026-12-12,
    # app/services/thesis_professional_standard): plantilla/rubrica de 12
    # secciones en el generador (memo + instruccion de la narrativa
    # profunda) y puerta de CALIDAD que amplia la de completitud de
    # presencia a calidad (tarjeta de decision p.1, dos preguntas, puente
    # EV->equity y dilucion, citas inline por afirmacion, kill switches
    # completos, foso falsable, pre-mortem, bandas, sensibilidad,
    # revision/caducidad, regla de cartera, una cifra por metrica y
    # aritmetica sellada). Sin esos bloques: «borrador incompleto».
    # Encenderlo enciende la puerta completa aunque la de presencia este
    # apagada. Encendido por defecto (2026-12-15).
    # Env: THESIS_PROFESSIONAL_STANDARD_ENABLED.
    thesis_professional_standard_enabled: bool = True
    # Barrido automatico de completitud de la tesis
    # (app/services/thesis_discovery_sweep): para TODA empresa, sin que el
    # usuario tenga que estar pendiente, barre las fuentes ya ingeridas
    # (filings/documentos, noticias, RAG, eventos, evidencias) y descubre
    # con cita por hecho la geografia (sede/oficinas/plantas/filiales),
    # las joint ventures y acuerdos por pais/socio y las ultimas noticias
    # relevantes; lo no encontrado es hueco declarado con donde se busco.
    # Sin barrido ejecutado sobre fuentes ingeridas, la puerta de
    # completitud rotula «borrador incompleto». Encenderlo enciende la
    # puerta aunque la de presencia este apagada. Encendido por defecto
    # (2026-12-15). Env: THESIS_DISCOVERY_SWEEP_ENABLED.
    thesis_discovery_sweep_enabled: bool = True
    # Legibilidad del PDF de tesis (queja 2026-12-12: «muchisimo texto y
    # pequeno»): cuerpo >= 11 pt, linea de 65-75 caracteres, interlineado
    # >= 1,45, parrafos cortos con blanco, tablas >= 9,5 pt con relleno,
    # graficos grandes y margenes amplios, con puerta de legibilidad que
    # rotula el documento si no cumple (no se presenta como profesional).
    # Viaja en los metadatos del memo para la maqueta del frontend y se
    # aplica tambien al PDF backend legado. Encendido por defecto
    # (2026-12-15); apagado = PDF identico.
    # Env: THESIS_PDF_READABILITY_ENABLED.
    thesis_pdf_readability_enabled: bool = True
    # Revisión programada de tesis (docs/REVISION_PROGRAMADA_TESIS.md):
    # meses entre revisiones de una tesis publicada. 6 para empresas en fase
    # temprana (sin ingresos: company_type en la lista), 12 para el resto.
    # Envs: THESIS_REVIEW_CADENCE_MONTHS, THESIS_REVIEW_FAST_CADENCE_MONTHS,
    # THESIS_REVIEW_FAST_COMPANY_TYPES (lista separada por comas).
    thesis_review_cadence_months: int = 12
    thesis_review_fast_cadence_months: int = 6
    thesis_review_fast_company_types: str = "pre_revenue"
    # Control de la valoración frente al consenso de analistas (>35 % exige
    # conciliación dato a dato). Independiente del equipo de expertos: sin
    # consenso se publica con la salvedad, con desviación no conciliada no.
    # Env: CONSENSUS_CONTROL_ENABLED.
    consensus_control_enabled: bool = True

    # Invalidación GLOBAL de la caché de mercado (compartida entre tenants).
    # Las rutas POST /api/cache/invalidate/market-data e /invalidate/all la
    # vacían para TODOS los tenants; sin gate, cualquier identidad firmada
    # podía dejar fría la caché de los demás (re-fetch masivo a yfinance/SEC).
    # Omiso: activo fuera de producción (dev/test), apagado en producción,
    # donde la acción queda como script de ops
    # (scripts/invalidate_market_cache.py). Env: CACHE_GLOBAL_INVALIDATION_ENABLED.
    cache_global_invalidation_enabled: bool | None = None
    # Diagnostico de heap (tracemalloc): apagado por defecto. Activarlo es
    # decision de despliegue; exige ademas un token (>=32 chars).
    # Sin validacion aqui a proposito: una variable vacia o corta no puede tumbar
    # la API. El gate (app/core/memdiag.py: gate_open) falla cerrado.
    memory_diagnostics_enabled: str | None = None
    # Tope de lotes /api/companies/snapshots en curso por proceso (texto: vacio o
    # invalido = defecto, no tumba Settings). Env: SNAPSHOTS_MAX_INFLIGHT.
    snapshots_max_inflight: str | None = None
    memory_diagnostics_token: str | None = Field(default=None, repr=False)
    data_sources_token: str | None = Field(default=None, repr=False)
    langfuse_public_key: str | None = Field(default=None, repr=False)
    langfuse_secret_key: str | None = Field(default=None, repr=False)
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_sample_rate: float = Field(default=0.1, ge=0.0, le=1.0)
    fmp_api_key: str | None = None
    # Companies House (registro mercantil del Reino Unido, gratis): filiales britanicas
    # que no cotizan y respaldo de informes de emisores britanicos. Basic con la clave
    # como usuario. Vacio = apagado. Env: COMPANIES_HOUSE_API_KEY.
    companies_house_api_key: str | None = Field(default=None, repr=False)
    fred_api_key: str | None = None
    # Referencia de instrumentos: seed FinanceDatabase + normalizacion OpenFIGI.
    # Sin key por defecto (25 req/min); key gratuita opcional via env.
    # Env: OPENFIGI_API_KEY / OPENFIGI_REQUESTS_PER_MINUTE /
    # OPENFIGI_CACHE_TTL_SECONDS / OPENFIGI_BASE_URL /
    # FINANCEDATABASE_EQUITIES_BASE_URL / INSTRUMENT_SNAPSHOT_DIR.
    openfigi_api_key: str | None = Field(default=None, repr=False)
    openfigi_requests_per_minute: int = Field(default=25, ge=1, le=600)
    openfigi_cache_ttl_seconds: int = Field(default=86400, ge=60)
    openfigi_base_url: str = "https://api.openfigi.com/v3/mapping"
    financedatabase_equities_base_url: str = (
        "https://raw.githubusercontent.com/JerBouma/FinanceDatabase/main/database/equities"
    )
    instrument_snapshot_dir: str = "./data/instruments"
    # Provider Go DEDICADO a las narrativas de tesis (extensa y noticias),
    # por consumidor/endpoint/key/modelo. Disabled (defecto) = comportamiento
    # global previo intacto. Enabled exige endpoint/key/modelo propios
    # validados; config inválida = narrativa omitida (fail-closed), NUNCA el
    # bridge global presentado como Go. Envs: THESIS_GO_ENABLED,
    # THESIS_GO_BASE_URL, THESIS_GO_API_KEY, THESIS_GO_MODEL.
    thesis_go_enabled: bool = False
    #: Fail-closed: los providers Go no envian ninguna peticion sin un guard
    #: de corrida activo (app/llm/run_guard.py). Defecto False = sin cambio.
    llm_run_guard_required: bool = False
    #: Guard por job de tesis (PR3). max_posts=0 => DESACTIVADO (defecto, sin
    #: cambio). Con max_posts>0 el resto de limites/hosts/modelos son
    #: obligatorios (si falta alguno el job falla cerrado antes de la red).
    llm_run_guard_max_posts: int = 0
    llm_run_guard_max_tokens_per_request: int = 0
    llm_run_guard_max_total_output_tokens: int = 0
    llm_run_guard_allowed_hosts: str = ""
    llm_run_guard_allowed_models: str = ""
    #: Ventana del guard: se ancla en el PRIMER init del guard de ese run
    #: (marcador durable en BD), no en created_at. Un run viejo que inicializa
    #: por primera vez con el guard activo recibe ventana nueva desde ese init.
    #: Pasado el deadline, o con contador ausente tras el init, aborta.
    llm_run_guard_window_seconds: int = 7 * 24 * 3600
    thesis_go_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    thesis_go_api_key: str | None = Field(default=None, repr=False)
    thesis_go_model: str = "deepseek-v4.1-flash"
    opencode_go_api_key: str | None = Field(default=None, repr=False)
    # Decision del dueno (2026-10-25): el cerebro es OpenCode Go con el modelo
    # `deepseek-v4.1-flash`, cubierto por su suscripcion ya contratada. El
    # endpoint /zen/go/v1 es el aprobado; el bridge local queda como opcion
    # para free/legacy, no como camino obligatorio.
    opencode_go_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    # Modelo aprobado por el dueno (no es free: lo paga la suscripcion Go).
    # Overridable via OPENCODE_GO_MODEL; en produccion solo se aceptan free
    # verificados o el modelo Go aprobado (ver validate_production_llm_model).
    opencode_go_model: str = "deepseek-v4.1-flash"
    # Fallback automatico interno del adaptador. Vacio por defecto: no hay
    # fallback implicito. En produccion solo se aceptan free verificados o el
    # modelo Go aprobado. Env: OPENCODE_GO_FALLBACK_MODEL.
    opencode_go_fallback_model: str = ""
    # Escotilla explicita y auditada para produccion: permite un modelo no
    # aprobado (p. ej. un piloto). Sin ella, el arranque falla. Nunca se usa
    # para saltarse los guards de coste sin decision del dueno.
    # Env: OPENCODE_GO_ALLOW_UNVERIFIED_MODEL.
    opencode_go_allow_unverified_model: bool = False
    # OpenCode Go exige cabecera x-opencode-session en todas las llamadas
    # (sin ella: MissingSessionID). ID estable por despliegue, mejora el
    # enrutado/cacheo del proveedor. Env: OPENCODE_GO_SESSION.
    opencode_go_session: str = "cavaai-prod"
    # Nivel de razonamiento GENERAL/fondo para los modelos de OpenCode Go
    # que lo soportan. Defecto low (2026-12-16): medido el 2026-10-27, low
    # iguala la calidad de high en extraccion/fondo y tarda 1,5-2,7x menos,
    # asi que gasta menos cuota Go por lote. Las secciones con esfuerzo
    # propio (tesis_profunda/chat_cartera en high) lo pisan por peticion
    # (LLM_REASONING_EFFORT_DEFAULTS). Cadena vacia = no enviar el parametro.
    # Env: OPENCODE_GO_REASONING_EFFORT.
    opencode_go_reasoning_effort: str | None = "low"
    # Modelos a los que se aplica reasoning_effort (lista separada por comas).
    # Incluye los free de legacy para que el bridge opcional siga funcionando.
    # Env: OPENCODE_GO_REASONING_EFFORT_MODELS.
    opencode_go_reasoning_effort_models: str = (
        "deepseek-v4.1-flash,deepseek-v4.1-flash-free,space-bunny-free"
    )
    # Nivel de razonamiento SOLO para el chat interactivo (cadena
    # create_chat_llm_provider). Defecto low (2026-12-16, equilibrado):
    # medido el 2026-10-27, low iguala la calidad de high en consulta
    # general y responde 1,5-2,7x antes dentro del presupuesto de 45 s; el
    # analisis de cartera sigue en high por peticion (seccion chat_cartera).
    # Env: OPENCODE_GO_CHAT_REASONING_EFFORT.
    opencode_go_chat_reasoning_effort: str | None = "low"

    # Effort de las narrativas de tesis. None (por defecto) = la tabla por
    # seccion (tesis_profunda / tesis_noticias). Antes era "none" porque con
    # 4000/1600 max_tokens el razonamiento agotaba el tope; ahora los topes
    # dejan sitio al razonamiento (16000 / 6000). Un valor explicito sigue
    # ganando, para no romper despliegues que ya lo fijan.
    # Env: THESIS_DEEP_NARRATIVE_REASONING_EFFORT / THESIS_NEWS_NARRATIVE_REASONING_EFFORT.
    thesis_deep_narrative_reasoning_effort: str | None = None
    thesis_news_narrative_reasoning_effort: str | None = None
    # Override de la tabla LLM_REASONING_EFFORT_DEFAULTS, JSON por seccion.
    # Env: LLM_REASONING_EFFORT_BY_SECTION='{"chat_consulta":"high"}'.
    llm_reasoning_effort_by_section: Annotated[dict[str, str], NoDecode] = Field(default_factory=dict)

    # Cascada gratuita (LLM_PROVIDER=cascade): Gemini AI Studio -> OpenRouter :free
    # -> OpenCode, solo los que tengan clave. Env: GEMINI_API_KEY / OPENROUTER_API_KEY.
    # Modelos verificados en las paginas publicas del proveedor (2026-10-14):
    # gemini-3.8-flash tiene nivel gratuito (ai.google.dev/gemini-api/docs/pricing);
    # el modelo :free de OpenRouter sale de https://openrouter.ai/api/v1/models
    # (precio 0, admite tools y response_format). El nivel gratuito de Gemini puede
    # usar los datos para mejorar el servicio: no enviar nada que no deba salir.
    groq_api_key: str | None = Field(default=None, repr=False)
    # Respaldos del chat y de los trabajos en segundo plano (Groq, luego
    # Gemini) cuando falla el primario OpenCode Go. Decision del dueno
    # (2026-10-27): TODO el LLM va por su OpenCode Go con DeepSeek V4.1 Flash;
    # los respaldos solo entran DESPUES de que Go falle (error o plazo
    #   agotado), nunca en carrera, y la respuesta lo dice de forma visible.
    #   None ("auto", por defecto) -> activo si hay clave y confirmaciones.
    #   True  -> activo; falla el arranque del proveedor si falta la clave o
    #     una confirmacion de plan gratuito.
    #   False -> apagado del todo.
    # Usa siempre `groq_chat_fallback_active` / `gemini_chat_fallback_active`.
    groq_chat_fallback_enabled: bool | None = None
    groq_free_plan_confirmed: bool = False
    groq_zdr_confirmed: bool = False
    # Respaldo del chat DESPUES de Groq (gemini-3.5-flash-lite, luego gemini-3.8-flash;
    # usa gemini_api_key de mas abajo). Fail-closed: requiere confirmar que la clave
    # es de un proyecto SIN facturacion (tier gratuito).
    gemini_chat_fallback_enabled: bool | None = None
    gemini_free_plan_confirmed: bool = False

    gemini_api_key: str | None = Field(default=None, repr=False)
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    gemini_model: str = "gemini-3.8-flash"
    openrouter_api_key: str | None = Field(default=None, repr=False)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "google/gemma-4-31b-it:free"
    # OpenRouter :free como ultimo respaldo del chat, solo tras fallar Go (y
    # Groq): true/false fuerzan; auto (por defecto) = activo si hay clave.
    # Env: OPENROUTER_CHAT_FALLBACK_ENABLED.
    openrouter_chat_fallback_enabled: bool | None = None
    # Por miembro de la cascada: poco margen para que el siguiente tenga tiempo.
    llm_cascade_member_timeout_seconds: float = Field(default=20.0, gt=0)
    llm_cascade_member_total_timeout_seconds: float = Field(default=25.0, gt=0)
    llm_cascade_member_max_retries: int = Field(default=1, ge=0, le=3)
    # Tope TOTAL de toda la cascada (todos los miembros).
    llm_cascade_total_timeout_seconds: float = Field(default=60.0, gt=0)

    # TypeSafe Jev (capa de micro-decisiones, SystemOne API). Env: TYPESAFE_API_KEY.
    # Factura por uso ($0.042/MTok in); sin key el cliente no se construye.
    typesafe_api_key: str | None = None
    typesafe_base_url: str = "https://api.typesafe.ai"
    typesafe_model: str = "jev-latest"
    llm_enabled: bool = True
    # Clave del cifrado en reposo de las API keys LLM por tenant. En
    # produccion es obligatoria (>=32 bytes); en local/test se deriva de
    # RESEARCH_AUTH_SECRET para no exigir otro secreto al desarrollador.
    llm_settings_encryption_key: str | None = Field(default=None, repr=False)
    # Rotacion: claves ANTERIORES, separadas por comas, que solo se usan para
    # descifrar lo ya guardado. Sin esto, cambiar la clave dejaba la IA de
    # cada tenant desactivada («configuracion invalida») sin aviso.
    llm_settings_encryption_key_previous: str | None = Field(default=None, repr=False)
    # Primario de plataforma (orden del dueno 2026-12-16, revoca la del
    # 2026-12-15): OpenCode Go con deepseek-v4.1-flash en chat/Cerebro,
    # fondo, expertos/debate y tesis; Gemini solo como respaldo gratuito
    # confirmado tras fallar Go (ver gemini_chat_fallback_active).
    # ``gemini`` sigue existiendo como modo EXPLICITO Gemini unico
    # (Flash-Lite -> Flash, fail-closed sin clave/plan gratuito): ni
    # OpenCode Go/free, ni Groq/OpenRouter, ni BYOK/Hy4/free-only/tesis-Go
    # lo sustituyen. No es el defecto ni el modo de produccion.
    llm_provider: str = "opencode-go"
    # Llamadas largas (extraccion de documentos/principios, tesis, KPIs): el
    # bridge OpenCode con reasoning=max tarda ~26 s o mas por lote; con 30 s
    # se cortaba ~30 % de las peticiones y el bridge escribia sobre un socket
    # cerrado (BrokenPipe). 120 s por intento con 1 reintento.
    llm_timeout_seconds: float = Field(default=120.0, gt=0)
    llm_max_retries: int = Field(default=1, ge=0, le=5)
    # Tope TOTAL por llamada (reintentos incluidos): 2 intentos de 120 s mas
    # el backoff. Ojo con el pool de BD: una llamada request-scope que retenga
    # sesion durante el LLM puede agotarlo, asi que el chat interactivo NO
    # usa este tope sino chat_total_timeout_seconds (cadena corta con
    # respaldos); el resto de llamadas largas vive en workers/segundo plano.
    llm_total_timeout_seconds: float = Field(default=250.0, gt=0)
    # Presupuesto total del chat interactivo (carrera primario/respaldos en
    # ChatFallbackProvider). Fuente de verdad unica: compose y docs pasan o
    # documentan este mismo 45 s (antes config decia 20 y docs 45).
    chat_total_timeout_seconds: float = Field(default=45.0, gt=0)
    # SIN USO desde 2026-10-27: ya no hay carrera Go/respaldo. Go tiene 2/3 del
    # presupuesto del chat y el respaldo arranca solo si Go falla o lo agota.
    # Se conserva para no romper entornos que aun fijan la variable.
    chat_go_head_start_seconds: float = Field(default=2.0, gt=0)
    # Suelo de max_tokens SOLO para el primario Go del chat. Medicion 25-oct con la
    # peticion real (JSON estricto): 1800 truncaba 1-2 de 3; 2600 dio 2/2 completas
    # (muestra pequena, sintetica). Con el flag apagado no se usa.
    chat_go_min_output_tokens: int = Field(default=2600, ge=1024, le=8000)
    # ENCENDIDO por decision explicita del dueno (2026-10-25): el primario del
    # chat es la suscripcion OpenCode Go ya contratada (modelo
    # `deepseek-v4.1-flash`, endpoint /zen/go/v1), con Groq/Gemini intactos y
    # apagados. El interruptor sigue existiendo para volver a la ruta free
    # verificada (bridge opcional) sin tocar codigo. Env:
    # CHAT_GO_SUBSCRIPTION_ENABLED.
    chat_go_subscription_enabled: bool = True
    chat_go_subscription_base_url: str = "https://opencode.ai/inference/go/openai/v1"
    # Respaldo por la capa FREE de OpenCode Zen (/zen/v1), entre Go y Gemini,
    # para los usuarios de plataforma: misma clave Go de GerarAI, modelo free
    # (deepseek), gasto 0. La cuota free no tiene API publica: el breaker de
    # cuota respeta el Retry-After del proveedor y el panel de Ajustes marca
    # sus cifras como estimadas. true/false fuerzan; auto (por defecto) =
    # activo si el primario Go esta activo y hay clave Go.
    # Env: OPENCODE_FREE_CHAT_FALLBACK_ENABLED.
    opencode_free_chat_fallback_enabled: bool | None = None
    opencode_free_base_url: str = "https://opencode.ai/zen/v1"
    opencode_free_model: str = "deepseek-v4.1-flash-free"
    # Modelos con razonamiento oculto: gastan tokens de salida pensando y con un
    # max_tokens bajo devuelven "no assistant message". Suelo de salida para ellos.
    llm_hidden_reasoning_models: str = "longcat-2.5-preview-free"
    llm_hidden_reasoning_min_tokens: int = Field(default=1024, ge=1, le=100_000)
    llm_model_overrides: Annotated[dict[str, str], NoDecode] = Field(default_factory=dict)
    llm_max_output_tokens: int = Field(default=16_000, ge=1, le=1_000_000)
    # Opt-in zero-billing policy for all except explicit verified internal IDs.
    llm_free_only: bool = False
    llm_free_only_exempt_tenant_ids: str = ""
    llm_daily_cap_eur: float = Field(default=1.50, ge=0)
    llm_monthly_cap_eur: float = Field(default=40.00, ge=0)
    # Second-order free-model request quota, independent of the shared EUR ledger.
    second_order_llm_calls_per_minute: int = Field(default=4, ge=0, le=100)
    second_order_llm_calls_per_day: int = Field(default=100, ge=0, le=10000)
    # ASTS catalog LLM quota, independent of the second-order and EUR ledgers.
    # Lower defaults: the catalog refreshes a few times a day at most.
    asts_llm_calls_per_minute: int = Field(default=2, ge=0, le=100)
    asts_llm_calls_per_day: int = Field(default=30, ge=0, le=10000)

    @property
    def cache_global_invalidation_allowed(self) -> bool:
        """Resuelve el gate de invalidación global de caché.

        La variable explícita manda; omisa, solo se permite fuera de
        producción.
        """
        if self.cache_global_invalidation_enabled is not None:
            return self.cache_global_invalidation_enabled
        return not self.is_production

    @property
    def is_production(self) -> bool:
        # Denylist, no allowlist: cualquier APP_ENV que no sea un entorno local
        # conocido se trata como produccion. Con una allowlist, 'staging',
        # 'stage', 'preprod', 'prod-eu' o un typo (el default es 'local')
        # degradaban en silencio TODAS las decisiones de seguridad: firma
        # ligada al request, nonce en Redis, rate limit, MinIO.
        return self.app_env.strip().lower() not in _NON_PRODUCTION_ENVS

    @property
    def is_local_environment(self) -> bool:
        """Complemento de is_production.

        Unica prediccion de "entorno local" del backend. El rate limiter la
        usaba con tres allowlists distintas y contradictorias, lo que dejaba
        'dev' y 'ci' sin limite efectivo.
        """
        return not self.is_production

    @field_validator(
        "ibkr_flex_tenant_id", "ibkr_flex_account_id", "ibkr_flex_complete_query_id",
        "smtp_host", "smtp_username", "smtp_password", "smtp_from", "alert_email_to",
        "knowledge_rag_min_rerank_score", "rag_min_rerank_score",
        mode="before",
    )
    @classmethod
    def _blank_flex_tenant_is_none(cls, value):
        # docker-compose pasa IBKR_FLEX_TENANT_ID="" cuando no esta definido.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("llm_reasoning_effort_by_section", mode="before")
    @classmethod
    def _parse_reasoning_effort_by_section(cls, value):
        """JSON por seccion; vacio = sin overrides. Falla al arrancar si no es valido."""
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return {}
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    "LLM_REASONING_EFFORT_BY_SECTION debe ser un JSON, "
                    'p. ej. {"tesis_profunda": "high"}'
                ) from exc
        if not isinstance(value, dict):
            raise ValueError("LLM_REASONING_EFFORT_BY_SECTION debe ser un objeto JSON")
        cleaned: dict[str, str] = {}
        for section, effort in value.items():
            if section not in LLM_REASONING_EFFORT_DEFAULTS:
                raise ValueError(
                    f"Seccion de razonamiento desconocida: {section!r}. "
                    f"Validas: {', '.join(sorted(LLM_REASONING_EFFORT_DEFAULTS))}"
                )
            normalized = str(effort or "").strip().lower()
            if normalized not in LLM_REASONING_EFFORT_VALUES:
                raise ValueError(
                    f"Esfuerzo no valido para {section!r}: {effort!r}. "
                    "Usa low, high, max o none"
                )
            cleaned[section] = normalized
        return cleaned

    def reasoning_effort_for(self, section: str) -> str | None:
        """Esfuerzo de razonamiento de una seccion: override por env o la tabla.

        Devuelve None cuando no hay que enviar el parametro.
        """
        if section not in LLM_REASONING_EFFORT_DEFAULTS:
            raise KeyError(f"Seccion de razonamiento desconocida: {section}")
        value = self.llm_reasoning_effort_by_section.get(
            section, LLM_REASONING_EFFORT_DEFAULTS[section]
        )
        return value or None

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value):
        """Acepta `a,b` (formato de las plantillas) y tambien una lista JSON."""
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [origin.strip() for origin in text.split(",") if origin.strip()]
        return value

    @field_validator("llm_model_overrides", mode="before")
    @classmethod
    def _empty_overrides_is_empty_dict(cls, value):
        """Una variable vacia (LLM_MODEL_OVERRIDES=) no puede tumbar el arranque."""
        if isinstance(value, str):
            text = value.strip()
            return json.loads(text) if text else {}
        return value

    @model_validator(mode="after")
    def apply_statement_timeout_default(self) -> Self:
        """Techo SQL de 20 s en el proceso HTTP, no en workers.

        El backend HTTP es el unico servicio con WORKERS_ENABLED=false (el
        scheduler corre aparte); workers y scheduler lo dejan en true.
        Si DB_STATEMENT_TIMEOUT_MS no viene declarado, el proceso HTTP
        arranca con el techo de #8034 aunque el compose que lo lanza sea
        viejo o pierda la variable. Un valor explicito (incluido 0, la
        via de escape del operador) se respeta siempre, y los workers sin
        declarar siguen sin techo para sus backfills >60 s.
        """
        if not self.workers_enabled:
            if "db_statement_timeout_ms" not in self.model_fields_set:
                self.db_statement_timeout_ms = 20_000
            elif self.db_statement_timeout_ms > 20_000:
                # Un compose viejo que declare 60000 no reabre el techo:
                # medido 2026-12-15, consultas/retenciones de ~100 s con
                # el cliente web ya en timeout (8/15 s) apilaban reintentos
                # sobre el pool. 20 s = presupuesto global del cliente
                # (15 s) + margen; un 0 explicito sigue siendo la via de
                # escape del operador.
                self.db_statement_timeout_ms = 20_000
        return self

    @model_validator(mode="after")
    def apply_pool_timeout_default(self) -> Self:
        """Espera de pool de 5 s por defecto en el proceso HTTP.

        Mismo patron que el techo SQL: el defecto seguro no depende de que
        el compose de la VM declare la variable (leccion A16). 5 s cabe en
        el presupuesto rapido del cliente web (8 s) dejando margen para la
        consulta, y al vencer el handler de main.py responde 503 con
        Retry-After en vez de retener el hilo 30 s. Workers/scheduler sin
        declarar conservan 30 s (sus tareas pueden esperar conexion) y un
        valor explicito del operador se respeta siempre.
        """
        if not self.workers_enabled:
            if "db_pool_timeout" not in self.model_fields_set:
                self.db_pool_timeout = 5.0
            elif self.db_pool_timeout > 5.0:
                # El compose de produccion declara DB_POOL_TIMEOUT=30 en el
                # backend (medido 2026-12-15 en el contenedor): respetar el
                # explicito anulaba el fail-fast y cada peticion sin
                # conexion retenia su hilo 30 s tras el timeout del
                # cliente. En HTTP el techo es 5 s venga de donde venga;
                # un valor menor explicito se respeta.
                self.db_pool_timeout = 5.0
        return self

    @model_validator(mode="after")
    def apply_idle_in_transaction_cap(self) -> Self:
        """Idle-in-transaction HTTP acotado a 30 s (workers: 120 s).

        Medido 2026-12-15: 6 transacciones idle-in-transaction con
        antiguedad de hasta 96 s (calculo Python entre consultas de
        /alerts/open-count, backend al 101 % de CPU y Postgres al
        0,01 %): el techo de 120 s dejaba retener la conexion casi
        hasta el doble del umbral de pool_pressure de readiness
        (60 s). En HTTP ninguna transaccion legitima espera 30 s
        entre consultas; si espera red/LLM debe soltar la conexion
        antes. Un 0 explicito sigue siendo la via de escape.
        """
        if not self.workers_enabled and self.idle_in_transaction_session_timeout_ms > 30_000:
            self.idle_in_transaction_session_timeout_ms = 30_000
        return self

    @model_validator(mode="after")
    def validate_production_security(self) -> Self:
        if not self.is_production:
            return self
        if not self.research_auth_required:
            # Desactivar la auth firmada no solo abre la API: deja la sesion
            # sin tenant_id, y con el tenant ausente los guards de
            # aislamiento (with_loader_criteria / _scope_tenant_dml) no inyectan
            # filtro alguno. Es decir, desactiva multitenant completo.
            raise ValueError(
                "RESEARCH_AUTH_REQUIRED cannot be disabled in production: it would "
                "also disable tenant isolation"
            )
        if any(origin.strip() == "*" for origin in self.cors_origins):
            raise ValueError("CORS_ORIGINS must not contain '*' (CORS is mounted with allow_credentials)")
        if not self.research_auth_secret:
            raise ValueError("RESEARCH_AUTH_SECRET is required in production")
        _assert_not_placeholder(self.research_auth_secret, label="RESEARCH_AUTH_SECRET")
        if self.document_storage_backend != "minio":
            raise ValueError("MinIO is required for production document originals")
        if self.minio_secret_key.lower() in _WEAK_MINIO_SECRET_KEYS:
            raise ValueError("MINIO_SECRET_KEY must not use a development default in production")
        if self.minio_access_key.lower() in _WEAK_MINIO_ACCESS_KEYS:
            raise ValueError("MINIO_ACCESS_KEY must not use a development default in production")
        _assert_not_placeholder(self.minio_secret_key, label="MINIO_SECRET_KEY")
        _assert_not_placeholder(self.minio_access_key, label="MINIO_ACCESS_KEY")
        # "postgresql+psycopg" (la URL real de la VM) tambien es postgres: antes
        # el sufijo del driver hacia saltarse la comprobacion de credenciales.
        database_scheme = (self.database_url.split(":", 1) or [""])[0].lower().split("+", 1)[0]
        if database_scheme in {"postgres", "postgresql"}:
            _assert_strong_credentials(self.database_url, label="DATABASE_URL")
        if self.mongodb_uri:
            _assert_strong_credentials(self.mongodb_uri, label="MONGODB_URI")
        # La SEC bloquea UAs sin contacto real (403). El default .local es solo
        # fallback local; en produccion el operador debe declarar un contacto.
        if "example.com" in self.sec_user_agent.lower() or "tu-" in self.sec_user_agent.lower():
            raise ValueError(
                "SEC_USER_AGENT still contains a placeholder; declare a real "
                "contact (e.g. 'GerarAI research ops@tudominio-real.es')"
            )
        for field_name, value in (
            ("TELEGRAM_BOT_TOKEN", self.telegram_bot_token),
            ("TELEGRAM_LINK_SECRET", self.telegram_link_secret),
            ("TELEGRAM_WEBHOOK_SECRET", self.telegram_webhook_secret),
            ("ASISTENTA_LECTURA_SECRET", self.asistenta_lectura_secret),
            ("ASISTENTA_RESUMEN_SECRET", self.asistenta_resumen_secret),
            ("MCP_SOLO_LECTURA_TOKEN", self.mcp_solo_lectura_token),
            ("VAPID_PRIVATE_KEY", self.vapid_private_key),
            ("SMTP_PASSWORD", self.smtp_password),
        ):
            if value:
                _assert_not_placeholder(value, label=field_name)
        # Ultimo, para no tapar los mensajes de las demas garantias.
        if database_scheme.startswith("sqlite"):
            raise ValueError("SQLite is not allowed as DATABASE_URL in production")
        return self

    @field_validator(
        "groq_chat_fallback_enabled",
        "gemini_chat_fallback_enabled",
        "openrouter_chat_fallback_enabled",
        "opencode_free_chat_fallback_enabled",
        mode="before",
    )
    @classmethod
    def parse_fallback_flag(cls, value: object) -> object:
        """``auto`` o vacio (``${VAR:-auto}`` en compose) -> None (modo auto)."""
        if value is None:
            return None
        if isinstance(value, str) and value.strip().lower() in {"", "auto"}:
            return None
        return value

    def _primary_is_opencode_go(self) -> bool:
        requested = (self.llm_provider or "").strip().lower()
        return requested in {"auto", "opencode", "opencode_go", "opencode-go"}

    @property
    def gemini_only(self) -> bool:
        """True con LLM_PROVIDER=gemini: Gemini es el unico proveedor."""
        return (self.llm_provider or "").strip().lower() == "gemini"

    @property
    def groq_chat_fallback_active(self) -> bool:
        """Groq como respaldo SOLO cuando OpenCode Go falla (nunca en carrera).

        Decision del dueno (2026-10-27): Go es siempre el primario. ``true`` =
        respaldo activo, ``false`` = apagado del todo, ``auto`` (por defecto) =
        activo si hay clave + plan gratuito + ZDR confirmados. Entra solo
        despues de un error o del plazo agotado de Go, y la respuesta lo dice
        de forma visible («Respondido por respaldo (Groq) porque OpenCode Go
        fallo: ...»).
        """
        if self.gemini_only:
            return False
        if self.groq_chat_fallback_enabled is not None:
            return self.groq_chat_fallback_enabled
        return bool(
            self._primary_is_opencode_go()
            and (self.groq_api_key or "").strip()
            and self.groq_free_plan_confirmed
            and self.groq_zdr_confirmed
        )

    @property
    def gemini_chat_fallback_active(self) -> bool:
        """Gemini: unico con LLM_PROVIDER=gemini; si no, respaldo tras Go."""
        if self.gemini_only:
            return bool(
                (self.gemini_api_key or "").strip()
                and self.gemini_free_plan_confirmed
            )
        if self.gemini_chat_fallback_enabled is not None:
            return self.gemini_chat_fallback_enabled
        return bool(
            self._primary_is_opencode_go()
            and (self.gemini_api_key or "").strip()
            and self.gemini_free_plan_confirmed
        )

    @property
    def openrouter_chat_fallback_active(self) -> bool:
        """OpenRouter :free, ultimo respaldo del chat: true/false o auto con clave."""
        if self.gemini_only:
            return False
        if self.openrouter_chat_fallback_enabled is not None:
            return self.openrouter_chat_fallback_enabled
        return bool((self.openrouter_api_key or "").strip())

    @property
    def opencode_free_chat_fallback_active(self) -> bool:
        """OpenCode free (Zen /zen/v1) tras Go y antes de Gemini.

        ``true`` = activo, ``false`` = apagado, ``auto`` (por defecto) =
        activo cuando el primario es OpenCode Go y hay clave Go de la
        plataforma. Nunca usa la clave de un tenant: los BYOK salen antes
        por su propio camino fail-closed.
        """
        if self.gemini_only:
            return False
        if self.opencode_free_chat_fallback_enabled is not None:
            return self.opencode_free_chat_fallback_enabled
        return bool(
            self._primary_is_opencode_go()
            and self.chat_go_subscription_enabled
            and (self.opencode_go_api_key or "").strip()
        )

    @model_validator(mode="after")
    def validate_production_llm_model(self) -> Self:
        """Falla el arranque si produccion usa un modelo no aprobado.

        Aprobados: los free verificados reales o el modelo de la suscripcion
        OpenCode Go del dueno (``deepseek-v4.1-flash``), y solo este ultimo si
        la suscripcion esta confirmada. Se revisan el modelo principal, el
        fallback, cada valor de ``LLM_MODEL_OVERRIDES`` y los miembros de la
        cascada. Un override silencioso a un modelo de pago desconocido rompe
        el arranque; la unica salida es el flag explicito
        ``OPENCODE_GO_ALLOW_UNVERIFIED_MODEL=true`` (nunca exime de las
        confirmaciones de plan gratuito de Gemini/OpenRouter).
        """
        if not self.is_production or not self.llm_enabled:
            return self
        requested = (self.llm_provider or "").strip().lower()
        if requested in {"auto", "opencode", "opencode_go"}:
            requested = "opencode-go"
        if requested == "gemini":
            if not (self.gemini_api_key or "").strip():
                raise ValueError(
                    "LLM_PROVIDER=gemini requires GEMINI_API_KEY in production"
                )
            if not self.gemini_free_plan_confirmed:
                raise ValueError(
                    "LLM_PROVIDER=gemini requires GEMINI_FREE_PLAN_CONFIRMED=true "
                    "in production"
                )
            return self
        if requested not in {"opencode-go", "cascade"}:
            return self
        # Import perezoso: app.llm.__init__ importa factory -> config, y un
        # import de nivel de modulo crearia un ciclo.
        from app.llm.model_aliases import (
            GO_SUBSCRIPTION_MODELS,
            VERIFIED_FREE_MODELS,
            is_owner_approved_model,
        )

        def _approved(model: str) -> bool:
            return is_owner_approved_model(model.strip(), self)

        # El ID de suscripción Go en la API Zen no hace de respaldo gratuito.
        # Ni siquiera el permiso de piloto rebaja la garantía de la pata free.
        if (
            requested == "opencode-go"
            and self.opencode_free_chat_fallback_active
            and self.opencode_free_model.strip() not in VERIFIED_FREE_MODELS
        ):
            raise ValueError("OPENCODE_FREE_MODEL must be a verified free model on the Zen route")

        for key, value in self.llm_model_overrides.items():
            if not _approved(str(value or "")):
                raise ValueError(
                    "LLM_MODEL_OVERRIDES is not an owner-approved model map in "
                    f"production: {key!r} -> {value!r}. Use a verified free model "
                    f"({', '.join(sorted(VERIFIED_FREE_MODELS))}) or the Go subscription "
                    f"model ({', '.join(sorted(GO_SUBSCRIPTION_MODELS))}); set "
                    "OPENCODE_GO_ALLOW_UNVERIFIED_MODEL=true only for an audited pilot."
                )

        if requested == "cascade":
            if not any(
                (value or "").strip()
                for value in (
                    self.gemini_api_key,
                    self.openrouter_api_key,
                    self.opencode_go_api_key,
                )
            ):
                raise ValueError(
                    "LLM_PROVIDER=cascade requires at least one provider key in production"
                )
            if (self.gemini_api_key or "").strip() and not self.gemini_free_plan_confirmed:
                raise ValueError(
                    "LLM_PROVIDER=cascade requires GEMINI_FREE_PLAN_CONFIRMED=true "
                    "when GEMINI_API_KEY is set"
                )
            if (self.openrouter_api_key or "").strip() and not (
                self.openrouter_model.strip().endswith(":free")
            ):
                raise ValueError(
                    "LLM_PROVIDER=cascade requires an OpenRouter :free model in "
                    f"production, got {self.openrouter_model!r}"
                )
            if (self.opencode_go_api_key or "").strip():
                if not _approved(self.opencode_go_model):
                    raise ValueError(
                        "LLM_PROVIDER=cascade requires an owner-approved OpenCode Go "
                        f"model in production, got {self.opencode_go_model!r}"
                    )
                fallback = self.opencode_go_fallback_model.strip()
                if fallback and not _approved(fallback):
                    raise ValueError(
                        "LLM_PROVIDER=cascade requires an owner-approved "
                        f"OPENCODE_GO_FALLBACK_MODEL in production, got {fallback!r}"
                    )
            return self

        if not _approved(self.opencode_go_model):
            raise ValueError(
                "OPENCODE_GO_MODEL is not an owner-approved model in production: "
                f"{self.opencode_go_model!r}. Use a verified free model "
                f"({', '.join(sorted(VERIFIED_FREE_MODELS))}) or the Go subscription "
                f"model ({', '.join(sorted(GO_SUBSCRIPTION_MODELS))}); set "
                "OPENCODE_GO_ALLOW_UNVERIFIED_MODEL=true only for an audited pilot."
            )
        fallback = self.opencode_go_fallback_model.strip()
        if fallback and not _approved(fallback):
            raise ValueError(
                "OPENCODE_GO_FALLBACK_MODEL is not an owner-approved model in "
                f"production: {fallback!r}. Leave it empty or use an approved model."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


# Los logs no deben contener claves de proveedores (query strings, cabeceras).
from app.core import log_redaction  # noqa: E402

log_redaction.install()
