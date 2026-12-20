# Flags y cableado: inventario y qué está encendido

Orden de Nicolás (2026-12-14): revisar flags apagadas y cableado pendiente
y encender todo. «Todo» no incluye lo que exige credenciales, derechos o
licencias, datos personales o que puede romper producción: eso queda
catalogado abajo con su motivo exacto.

Hallazgo principal de la auditoría (main `bfc96faa`): el backend y los
workers no tienen `env_file` en `docker-compose.prod.yml`; solo reciben
las variables listadas en los mapas `environment`. La mayoría de flags no
estaban en ningún mapa, así que ponerlas en `.env.production` de la VM no
encendía nada. Lo mismo en el frontend con las `NEXT_PUBLIC_*` de build:
sin `ARG` en el `Dockerfile` no podían encenderse en producción.

## Encendidas en esta PR

Frontend, por defecto en código con apagado de emergencia `=0/false/off`
(mismo patrón que `DIFERENCIADORES_P13_ENABLED`, los diferenciadores P13,
que ya nacían encendidos):

| Flag | Superficie |
|---|---|
| `PULSO_HOY_ENABLED` | `/hoy` (pulso de índices, solo lectura) |
| `RESUMENES_SESION_ENABLED` | `/resumenes` (IA solo a petición) |
| `OBJETIVOS_FIRE_ENABLED` | Tarjeta FIRE/rebalanceo en `/plan` |
| `PAPER_EQUITY_CURVE_ENABLED` | Curva de capital en cuenta demo |
| `NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED` | Hora y fuente junto a cada precio (Inicio, Cartera, ficha, screener) |
| `ALERTAS_COMBINADAS_ENABLED` (front) | Panel de alertas combinadas/cruce de medias en `/alerts` |
| `FREE_SOURCES_ENABLED` + `FREE_SOURCES_ECB_MRO_ENABLED` + `FREE_SOURCES_EUROSTAT_UNEMPLOYMENT_ENABLED` | Treasury/Frankfurter y tipo BCE/paro Eurostat por horizonte (CC BY 4.0 citando fuente, sin clave). BIS y DBnomics/FMI siguen tras su flag propio exacto `=1` |
| `SUPPORT_FEEDBACK_ENABLED` | Formulario de soporte en Ayuda; sin SMTP el endpoint sigue respondiendo 503 honesto |

Backend, por defecto en `docker-compose.prod.yml` (`x-app-env`, llega a
backend, workers y scheduler; se apaga con la variable en la VM):

`ALERTAS_COMBINADAS_ENABLED`, `SESSION_BRIEFINGS_ENABLED` (cada usuario
lo activa además en Alertas), `THESIS_WATCH_ENABLED`,
`THESIS_CHANGE_CLOSED_ALERT_GUARD_ENABLED`,
`WHATIF_AGGREGATE_DUPLICATE_POSITIONS_ENABLED`,
`PORTFOLIO_SCOPE_DECLARATION_ENABLED`,
`VALUATION_NEGATIVE_SCENARIO_ND_ENABLED`,
`THESIS_COMPLETENESS_GATE_ENABLED`,
`THESIS_PROFESSIONAL_STANDARD_ENABLED`, `THESIS_DISCOVERY_SWEEP_ENABLED`,
`THESIS_PDF_READABILITY_ENABLED`, `THESIS_PDF_EXPERT_SECTION_ENABLED`,
`CNMV_PS_SURFACE_ENABLED`, `SHORTS_WATCHLIST_REFRESH_ENABLED`,
`EDGAR_YAHOO_CONTRAST_ENABLED`, `BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED`,
`DATA_LINEAGE_V2` (bloquea en la exportación campos sin derechos),
`CURVA_PAPER_ENABLED` y `OBJETIVOS_FIRE_ENABLED` (motor puro de la
curva paper y los objetivos FIRE, en línea con su superficie front),
`GERARAI_BDE_MACRO_ENABLED=1` y `GERARAI_INE_MACRO_ENABLED=1` (CC BY 4.0
citando la fuente, sin clave, solo pregunta directa al Cerebro).

Ya encendidas antes y verificadas en código/compose: diferenciadores P13
(`/portfolio/laboratorio`), X-ray de cartera (`PORTFOLIO_XRAY`, apagado
solo con `=0`), alertas DCA (`DCA_ALERTS_ENABLED` con defecto `true` en
compose), ESEF semanal (job de snapshots en el scheduler; el reuso por
canal sigue sin validar, ver abajo) y equipo de expertos
(`EXPERT_TEAM_ENABLED` cableado en compose con defecto `0`: producción
lo enciende con `=1` en la VM; su ejecución en vivo depende de la cuota
LLM).

## Encendidas por defecto en código (2026-12-15)

Orden de Nicolás: los defaults de `data-engine/app/core/config.py` nacen
encendidos (antes solo compose los encendía, y varios ni eso). Apagar sigue
siendo una variable en la VM (`=false`).

| Flag | Alcance seguro |
|---|---|
| `ALERTAS_COMBINADAS_ENABLED` | Motor + panel en `/alerts` sin puerta env en la UI |
| `VALUATION_ALERTS_ENABLED` | Solo canal base `in_app` |
| `EARNINGS_ALERTS_ENABLED` | Solo canal base `in_app` (sin correo por defecto) |
| `DCA_ALERTS_ENABLED` + `DCA_ALERT_TRIMS` | Código encendido con recortes; canal base `in_app` |
| `THESIS_WATCH_ENABLED`, `THESIS_CHANGE_CLOSED_ALERT_GUARD_ENABLED` | Hitos de tesis viva + dedup de avisos cerrados |
| `WHATIF_AGGREGATE_DUPLICATE_POSITIONS_ENABLED`, `PORTFOLIO_SCOPE_DECLARATION_ENABLED`, `VALUATION_NEGATIVE_SCENARIO_ND_ENABLED` | Agregación/declaración de ámbito y escenarios negativos como N/D |
| `THESIS_COMPLETENESS_GATE_ENABLED`, `THESIS_PROFESSIONAL_STANDARD_ENABLED`, `THESIS_DISCOVERY_SWEEP_ENABLED`, `THESIS_PDF_READABILITY_ENABLED` | Puertas de calidad/legibilidad de tesis (rotulan, no bloquean descarga) |
| `I18N_GENERATION_ENABLED` | Cabecera `X-GerarAI-Language` es/en (conjunto cerrado, cae a es) en rutas privadas autenticadas; sin cabecera, preferencia del tenant o español |
| `DATA_LINEAGE_V2`, `BRAIN_OFFICIAL_CLOSE_CONTRAST_ENABLED`, `EDGAR_YAHOO_CONTRAST_ENABLED` | Bloqueo de campos sin derechos en exportación y contrastes etiquetados |
| `CNMV_PS_SURFACE_ENABLED`, `CNMV_OIR_INGESTION_ENABLED`, `SHORTS_WATCHLIST_REFRESH_ENABLED` | Superficie PS, ingesta OIR con pacer (1 GET/tenant/corrida) y refresco diario de cortos |
| `CRIPTO_ESCANER_ACTIVO` | Solo tenant personal (fijado en el actor); `CRIPTO_MARKET_OPEN_TO_ALL` sigue `false` |
| `RETENTION_JOB_ENABLED`, `ERROR_EVENTS_RETENTION_ENABLED` | Solo dry-run/simulacro: cuentan, no borran |

Siguen apagadas a propósito: credenciales, licencias/derechos, cuota LLM,
RAG sin ingesta, puerta Lean, jobs SEC y analítica (tabla siguiente).

## Cableadas pero apagadas a propósito

Ahora llegan a los contenedores; encenderlas es solo variable en la VM.

| Flag | Motivo exacto para no encenderla |
|---|---|
| `MCP_SOLO_LECTURA_ENABLED` | **Encendida por defecto (2026-12-16)** en código y compose: se anuncia en landing/developers/discovery y exige clave API de Ajustes (401 sin credencial); la cuenta y los permisos salen de los scopes de la clave, incluida `portfolio:read` para cartera. Token de operador opcional, solo maestro. Apagar con `=false` (404). Ver [MCP de solo lectura](./MCP_SOLO_LECTURA.md). |
| `ASISTENTA_LECTURA_ENABLED` | Exige secretos espejo en Asistenta y chat vinculado confirmado. |
| `NEWS_RAG_ENABLED` | Sin corpus ingerido: la colección `news_rag_v1` no existe; encender sin ingesta no responde. |
| `RAG_HYBRID_ENABLED` | Sparse BM25 exige reindexar la colección antes; sin reindex, ingesta/búsqueda quedan a medias. |
| `KNOWLEDGE_RAG_ENABLED` | Encendida en la VM de producción (`=1`, índice parcial declarado); en el repo sigue apagada por defecto para no encender un despliegue sin índice ni margen de memoria. No quitar la variable de la VM. |
| `RESEARCH_PRECOMPUTE_ENABLED`, `SECOND_ORDER_LLM_ENABLED`, `THESIS_NARRATIVE_LLM_ENABLED`, `CAVA_THESIS_DEBATE_ENABLED` | Trabajos adicionales con coste de cuota. El cambio de proveedor no los activa. Comprobar cuota y presupuesto antes de habilitarlos. |
| `THESIS_LEAN_GATE_ENABLED` | La puerta bloquea publicar si no compila; el sello opcional (`THESIS_LEAN_SEAL_ENABLED`) va encendido con Lean 4.36 en la imagen y no bloquea. |
| `PUBLIC_DEALS_ENABLED` | API+UI (`/deals`)+tool Cerebro existen, pero no hay job de ingesta programado ni entrada en navegación: encender hoy sirve una sección vacía. Falta cablear ingesta+nav antes de encender. |
| `PUBLIC_MARKET_DATA_ENABLED` | Repositorio sin consumidor: falta el resolver que lo lea. |
| `GERARAI_ESMA_FIRDS_ENABLED` | Falta job y superficie (testigo ISIN/MIC); no debe ir al RAG. |
| `GERARAI_FR_INPI_ENABLED` | Solo CLI por SIREN; falta mapa emisor-SIREN revisado y superficie. |
| `PUBLIC_CONTRACTS_TED_ENABLED` | TED no publica fin de contrato fiable ni proveedor en oportunidades; solo lo consume un script. |
| `GERARAI_SOURCE_CONTRAST_ALERTS` | Persiste alertas de discrepancia: comportamiento nuevo, encender tras medir volumen. |
| `CAVAAI_ENABLE_DEEP_PRICE_BACKFILL` | Backfill Yahoo de 2 años: riesgo ToS pendiente de decisión. |
| `CAVAAI_ENABLE_STRATEGY_LAB` | Compose inyecta `0` por defecto. Solo gatea crear prerregistros. Las lecturas, la auditoría manual (`POST /runs`) y el lote diario programado (tras las ingestas y al arrancar si falta el veredicto) no dependen de la variable (con el flag a 0 el lote nunca corría y Estrategia quedaba sin veredicto salvo clic). Los 7 ETF del panel se ingieren a diario solo para tenants con clave Tiingo BYOK; sin clave la página declara el motivo y las series rezagadas. Si faltan series, la auditoría devuelve `datos_pendientes`. |
| `ERROR_WATCHER_ENABLED`, `ERROR_WATCHER_AUTOFIX_ENABLED` | Avisos por Telegram al propietario y autoarreglo: decisión operativa. Las retenciones ya corren en simulacro (arriba); salir del dry-run sigue siendo decisión del operador. |
| `NEW_ACCOUNT_QUOTA_ENABLED` + `ALLOW_AUTO_APPROVE` | Autoaprobación de cuentas: decisión de seguridad del dueño, se activan juntas. |
| `ANALYST_CONSENSUS_OPEN_TO_ALL` | Licencia Finnhub gratuita de uso personal: solo con licencia comercial. |
| `CRIPTO_MARKET_OPEN_TO_ALL` | Términos Kraken/Coinbase limitan la visualización a uso personal; el escáner corre solo para el tenant personal. |
| `IBKR_DEDICATED_SYNC_ENABLED` | Exige consumidor dedicado y presupuesto de memoria medido; el token Flex es de una cuenta. |
| `PRICING_PAGE_ENABLED` | Apagada: `/precios` es la página de beta gratuita sin planes ni cifras. Encenderla publica planes previstos; exige decisión comercial del dueño. |
| `NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED` + `ANALYTICS_AGGREGATE_ENABLED` | Analítica agregada sin IP/usuario y con opt-out, pero es decisión de privacidad. Cableada en build y servidor. |
| `FREE_SOURCES_DBNOMICS_IMF_ENABLED` | Reuso comercial del FMI WEO pide permiso previo. BCE/Eurostat/BIS/Treasury/Frankfurter ya se activaron en la VM (P4). |
| `OPTIONS_CHAIN_RICH_ENABLED` | Sin consumidor y dato OPRA sin licencia de redistribución. |
| `PLAN_CURRENCY_ENFORCED` | Reinterpreta despliegues existentes del plan; exige migración/decisión. |
| `TELEGRAM_*`, `WEB_PUSH_ENABLED`, `INSIDER_ALERTS_ENABLED`, `LANGFUSE_ENABLED`, `THESIS_GO_ENABLED` | Exigen token/claves VAPID/claves propias del dueño; ya cableadas en compose. |
| `BILLING_ENABLED` | Cobro dormido y doble llave (flag + Stripe completo): checkout/portal/webhook no cobran en beta y `/api/billing/status` ya no devuelve precios ni límites con el cobro apagado (2026-12-16). Encender exige cuenta Stripe del titular y parte legal/comercial aprobada; no purgar la infraestructura preparada sin decisión del dueño. |
| `ACCESS_REQUEST_TTL_ENABLED` | Borrado por TTL de solicitudes de acceso en Mongo: retención/borrado es decisión del dueño. |
| `PASSKEYS_ENABLED` | Solo existe en el plan de seguridad; no hay código que encender (exige dominio). |
| `SEC_DOCUMENT_JOBS_ENABLED` | Apagada a propósito: la SEC bloquea la IP de producción (403) y esos jobs envenenaban la cola; la metadata entra por el espejo HF. |
| `TELEGRAM_APPROVAL_ENABLED` | Aprobación de tesis por Telegram: exige bot/chat del dueño configurados. |
| `LLM_DAILY_CAP_EUR`, `LLM_MONTHLY_CAP_EUR`, `LLM_FREE_ONLY` | En el entorno común de API y workers. Topes estimados 1,50/40 € y restricción a gratuitos desactivada por defecto. No equivalen al saldo de Go. |
| `LLM_RUN_GUARD_*` | Cableado en Compose, inactivo por defecto. Un límite de peticiones positivo para tesis exige Redis, límites de tokens y listas de modelos y hosts. `REQUIRED=true` bloquea también el chat sin un guard activo. |
| `GEMINI_CHAT_FALLBACK_ENABLED`, `OPENCODE_FREE_CHAT_FALLBACK_ENABLED`, `OPENCODE_GO_ALLOW_UNVERIFIED_MODEL` | Tras Go: OpenCode free y luego Gemini con plan gratuito confirmado. Sin Groq ni OpenRouter en esa cadena. Mantener el permiso de modelos no verificados apagado. Ver [proveedores y reversión](AI_PROVIDER_STRATEGY.md#cost-and-reliability). |
| `RETRIEVAL_DIAGNOSTICS_ENABLED`, `KNOWLEDGE_RAG_DOCLING_OCR`, `CACHE_PREWARM_TOP_N`, `MEMORY_DIAGNOSTICS_ENABLED` | Diagnóstico/OCR/precalentado: herramientas de operación, no funcionalidad de usuario. |
| `AUTH_RATE_LIMIT_ENABLED` | Ya encendida en producción por `NODE_ENV/APP_ENV=production`; el flag solo la fuerza fuera de producción. |

## Huecos de cableado que no son un flag

- `/hoy` y `/resumenes` ya están en el hub Mercados (hijas en el menú
  lateral y en el catálogo de rutas con hub `/mercados`, etiqueta =
  título de cada página). El laboratorio P13
  (`/portfolio/laboratorio`, `DIFERENCIADORES_P13_ENABLED` encendido por
  defecto) ya estaba enlazado como hijo de Cartera.
- `/deals` tampoco está en navegación (ver `PUBLIC_DEALS_ENABLED`).
- Productores `parcial`/`sin_consumidor` del registro de cableado
  (`data-engine/app/providers/wiring_registry.py`, `KNOWN_GAPS`): la
  lista viva y decreciente está ahí, con motivo por productor.

## Revisión 2026-12-16 (flags apagadas y huérfanos)

Encendida en esta revisión: `MCP_SOLO_LECTURA_ENABLED` (arriba).
Corregido sin encender nada: `/api/billing/status` deja de anunciar
precios/límites en beta gratuita.

Siguen apagadas con motivo verificado en código/compose, agrupadas:
credenciales/canales del dueño (`TELEGRAM_*`, `WEB_PUSH_ENABLED`+VAPID,
SMTP, `LANGFUSE_ENABLED`, `THESIS_GO_ENABLED`, OAuth Google/GitHub/Apple
sin secretos en la VM, `ASISTENTA_LECTURA_ENABLED`), licencias/derechos
(`ANALYST_CONSENSUS_OPEN_TO_ALL`, `CRIPTO_MARKET_OPEN_TO_ALL`,
`PUBLIC_MARKET_DATA_ENABLED`, `OPTIONS_CHAIN_RICH_ENABLED`,
`CAVAAI_ENABLE_DEEP_PRICE_BACKFILL`, `FREE_SOURCES_DBNOMICS_IMF_ENABLED`),
cuota LLM (`RESEARCH_PRECOMPUTE_ENABLED`, `SECOND_ORDER_LLM_ENABLED`,
`THESIS_NARRATIVE_LLM_ENABLED`, `CAVA_THESIS_DEBATE_ENABLED`,
`EXPERT_TEAM_ENABLED` —este último encendido en la VM—), RAG sin
ingesta/reindex (`NEWS_RAG_ENABLED`, `RAG_HYBRID_ENABLED`), decisiones de
seguridad/privacidad/comercial (`NEW_ACCOUNT_QUOTA_ENABLED`+`ALLOW_AUTO_APPROVE`,
analítica agregada, `ACCESS_REQUEST_TTL_ENABLED`, `PRICING_PAGE_ENABLED`,
`BILLING_ENABLED`, `PLAN_CURRENCY_ENFORCED`, `GERARAI_PAID_THESES_ENABLED`),
operación (`ERROR_WATCHER_*`, retenciones fuera de dry-run,
`SEC_DOCUMENT_JOBS_ENABLED` por bloqueo SEC de la IP, `IBKR_DEDICATED_SYNC_ENABLED`,
`CAVAAI_ENABLE_STRATEGY_LAB` solo prerregistros, `GERARAI_SOURCE_CONTRAST_ALERTS`)
y sin superficie completa (`PUBLIC_DEALS_ENABLED`, `GERARAI_ESMA_FIRDS_ENABLED`,
`GERARAI_FR_INPI_ENABLED`, `PUBLIC_CONTRACTS_TED_ENABLED`, `PASSKEYS_ENABLED` sin código).
`SESSION_BRIEFINGS_ENABLED` ya va forzado en el swap de la VM y con
opt-in por usuario; no tocar. CLI `@gerarai/cli` existe en `cli/` sin
publicar en npm (falta cuenta/scope del dueño).
