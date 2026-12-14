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
| `NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS` | Barra de pestañas/listas (persistencia en navegador por cuenta) |
| `NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED` | Hora y fuente junto a cada precio (Inicio, Cartera, ficha, screener) |
| `ALERTAS_COMBINADAS_ENABLED` (front) | Panel de alertas combinadas/cruce de medias en `/alerts` |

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

## Cableadas pero apagadas a propósito

Ahora llegan a los contenedores; encenderlas es solo variable en la VM.

| Flag | Motivo exacto para no encenderla |
|---|---|
| `MCP_SOLO_LECTURA_ENABLED` (+cartera) | Exige token propio ≥32 (`MCP_SOLO_LECTURA_TOKEN`) y tenant declarado para cartera. Sin token responde 503. |
| `ASISTENTA_LECTURA_ENABLED` | Exige secretos espejo en Asistenta y chat vinculado confirmado. |
| `VALUATION_ALERTS_ENABLED`, `EARNINGS_ALERTS_ENABLED` | Emiten alertas en-app (y correo en earnings) sin opt-in por usuario: riesgo de ruido masivo ya visto en Alertas. Encender tras triaje/opt-in. |
| `CNMV_OIR_INGESTION_ENABLED` | Cuota de polling CNMV no acreditada y licencia desconocida (`private_use`, nunca corpus compartido). |
| `NEWS_RAG_ENABLED` | Sin corpus ingerido: la colección `news_rag_v1` no existe; encender sin ingesta no responde. |
| `RAG_HYBRID_ENABLED` | Sparse BM25 exige reindexar la colección antes; sin reindex, ingesta/búsqueda quedan a medias. |
| `KNOWLEDGE_RAG_ENABLED` | El piloto no pasó precisión de citas ni abstención (ver `config.py`); además exige margen de memoria que el backend no tiene. |
| `RESEARCH_PRECOMPUTE_ENABLED`, `SECOND_ORDER_LLM_ENABLED`, `THESIS_NARRATIVE_LLM_ENABLED`, `CAVA_THESIS_DEBATE_ENABLED` | Gasto LLM: cuota agotada; encender quema cuota sin respuesta. |
| `THESIS_LEAN_SEAL_ENABLED`, `THESIS_LEAN_GATE_ENABLED` | Exigen toolchain Lean 4 instalado en la VM; la puerta además bloquea publicar si no compila. |
| `PUBLIC_DEALS_ENABLED` | API+UI+tool existen, pero no hay job de ingesta ni entrada en navegación: encender sirve una sección vacía. Falta ingesta+nav. |
| `PUBLIC_MARKET_DATA_ENABLED` | Repositorio sin consumidor: falta el resolver que lo lea. |
| `GERARAI_ESMA_FIRDS_ENABLED` | Falta job y superficie (testigo ISIN/MIC); no debe ir al RAG. |
| `GERARAI_FR_INPI_ENABLED` | Solo CLI por SIREN; falta mapa emisor-SIREN revisado y superficie. |
| `PUBLIC_CONTRACTS_TED_ENABLED` | TED no publica fin de contrato fiable ni proveedor en oportunidades; solo lo consume un script. |
| `GERARAI_SOURCE_CONTRAST_ALERTS` | Persiste alertas de discrepancia: comportamiento nuevo, encender tras medir volumen. |
| `CAVAAI_ENABLE_DEEP_PRICE_BACKFILL` | Backfill Yahoo de 2 años: riesgo ToS pendiente de decisión. |
| `CAVAAI_ENABLE_STRATEGY_LAB` | Escritura del laboratorio de estrategias tras flag; lecturas ya abiertas. |
| `ERROR_WATCHER_ENABLED`, `ERROR_WATCHER_AUTOFIX_ENABLED`, `ERROR_EVENTS_RETENTION_ENABLED`, `RETENTION_JOB_ENABLED` | Avisos por Telegram al propietario, autoarreglo y borrados: decisión operativa; la retención nace en simulacro. |
| `NEW_ACCOUNT_QUOTA_ENABLED` + `ALLOW_AUTO_APPROVE` | Autoaprobación de cuentas: decisión de seguridad del dueño, se activan juntas. |
| `ANALYST_CONSENSUS_OPEN_TO_ALL` | Licencia Finnhub gratuita de uso personal: solo con licencia comercial. |
| `CRIPTO_MARKET_OPEN_TO_ALL`, `CRIPTO_ESCANER_ACTIVO` | Términos Kraken/Coinbase limitan la visualización a uso personal. |
| `IBKR_DEDICATED_SYNC_ENABLED` | Exige consumidor dedicado y presupuesto de memoria medido; el token Flex es de una cuenta. |
| `I18N_GENERATION_ENABLED` | Cambia prompts y validadores a es/en: falta QA de generación en inglés. |
| `PRICING_PAGE_ENABLED` | Página de precios: exige parte comercial (pago, términos, SLA) aprobada. |
| `NEXT_PUBLIC_ANALYTICS_AGGREGATE_ENABLED` + `ANALYTICS_AGGREGATE_ENABLED` | Analítica agregada sin IP/usuario y con opt-out, pero es decisión de privacidad. Cableada en build y servidor. |
| `FREE_SOURCES_DBNOMICS_IMF_ENABLED` | Reuso comercial del FMI WEO pide permiso previo. BCE/Eurostat/BIS/Treasury/Frankfurter ya se activaron en la VM (P4). |
| `OPTIONS_CHAIN_RICH_ENABLED` | Sin consumidor y dato OPRA sin licencia de redistribución. |
| `PLAN_CURRENCY_ENFORCED` | Reinterpreta despliegues existentes del plan; exige migración/decisión. |
| `TELEGRAM_*`, `WEB_PUSH_ENABLED`, `INSIDER_ALERTS_ENABLED`, `LANGFUSE_ENABLED`, `THESIS_GO_ENABLED` | Exigen token/claves VAPID/claves propias del dueño; ya cableadas en compose. |

## Huecos de cableado que no son un flag

- `/hoy` y `/resumenes` no están en la navegación lateral ni en el
  catálogo de rutas: encendidas, solo se llega por URL directa o desde
  enlaces internos. Falta entrada en el hub Mercados con claves i18n.
- `/deals` tampoco está en navegación (ver `PUBLIC_DEALS_ENABLED`).
- Productores `parcial`/`sin_consumidor` del registro de cableado
  (`data-engine/app/providers/wiring_registry.py`, `KNOWN_GAPS`): la
  lista viva y decreciente está ahí, con motivo por productor.
