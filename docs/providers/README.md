# Inventario de proveedores y degradado explícito

Auditoría 3 (2026-12-11), hueco P1 nº 7. Fuente de verdad en código:
`data-engine/app/providers/registry.py` (una ficha por proveedor:
qué da, cuota/límite, TTL/cadencia, fallback, qué pasa si cae).
Este documento es la vista legible de ese registro; un test
(`data-engine/tests/test_provider_inventory.py::test_readme_lista_todas_las_fichas`)
falla si una ficha no aparece aquí. **No edites esta tabla a mano
sin tocar el registro**: la tabla se genera a partir de él.

## Cómo se lee una ficha

| Columna | Significado |
|---|---|
| Cuota/límite | Lo que el proveedor permite. Sin cifra en el repo → «verificar» con dónde mirarlo. Nunca se inventa un número. |
| TTL/cadencia | Cada cuánto se ingiere o cuánto vive el dato servido. |
| Fallback | Respaldo declarado. «Ninguno» es una respuesta explícita, no un olvido. |
| Automático | `sí` solo si hay código que EJECUTA el respaldo (mismo criterio que `data_source_health.py`). |
| Si cae | Comportamiento observado o declarado. «Sirve último dato bueno» solo donde el código lo hace. |

## Macro (fuentes oficiales)

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `nyfed` | SOFR y medias SOFR | sin clave, sin límite publicado | diaria (día hábil); en vivo bajo demanda | ninguno | no | sin cifra, `no_disponible` con aviso |
| `fed_iorb` | Tipo IORB (H.15/PRATES) | sin clave, sin límite publicado | diaria (día hábil); ZIP PRATES bajo demanda | ninguno | no | sin cifra, `no_disponible` con aviso |
| `fed_h41` | Balance semanal Fed; liquidez neta | sin clave, sin límite publicado | semanal (jueves); en vivo bajo demanda | ninguno | no | sin cifra, `no_disponible` con aviso |
| `treasury` | Curva diaria de tipos del Tesoro (CSV) | sin clave, sin límite publicado | diaria; en vivo bajo demanda | ninguno | no | sin cifra, `no_disponible` con aviso |
| `treasury_auctions` | Resultados de subastas finalizadas | sin clave, sin límite publicado | tras cada subasta | ninguno | no | `unavailable` con aviso |
| `ecb` | Tipos del BCE, euríbor, bono AAA | sin clave, sin límite publicado | periódica oficial; en vivo | `cached_fx` (declarado, mecanismo inexistente) | no | sin cifra, `no_disponible` con aviso |
| `ecb_data` | Series del BCE Data Portal | sin clave, sin límite publicado | periódica oficial; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `bde` | Deuda PDE, déficit, bono ES 10a y FX oficial (Banco de España, tras flag; euríbor segregado) | sin clave, sin límite publicado; CC BY 4.0 por conjunto | diaria/trimestral oficial; apagado por defecto, caché 6 h | ninguno (FX espejo del BCE) | no | flag apagado o sin cifra, error explícito |
| `eurostat` | Paro y PIB del área euro y de España | sin clave, sin límite publicado | periódica oficial; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `ine` | IPC, PIB y EPA/paro de España (Tempus, tras flag) | sin clave; CC BY 4.0 citando al INE | mensual/trimestral; apagado por defecto | ninguno | no | error explícito (fail-closed) |
| `bls` | Paro, nóminas, CPI de EE. UU. | API pública v1 sin registro | mensual; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `bea` | PIB de EE. UU. (NIPA) | sin clave, sin límite publicado | trimestral; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `census` | Población, ingresos, vivienda (ACS) | sin clave, sin límite publicado | anual; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `cot_cftc` | Posicionamiento en 6 futuros | sin clave, sin límite publicado | semanal; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `oecd` | Paro armonizado (ES/DE/FR/UK/MX) | sin clave, sin límite publicado | periódica oficial; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `worldbank` | PIB, población, inflación, comercio | sin clave, sin límite publicado | anual; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `bis` | Tipos oficiales EE. UU./Reino Unido/zona euro (WS_CBPOL) | sin clave, sin límite publicado | diaria; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `boe` | Bank Rate oficial del Reino Unido (IADB, IUDBEDR) | sin clave, sin límite publicado; OGL v3.0 citando la fuente | diaria (día hábil); en vivo, caché 6 h | ninguno (el BIS republica el tipo UK con retraso, no automático) | no | sin cifra, `no_disponible` con aviso |
| `bundesbank` | Rendimiento del Bund a 10 años (API SDMX, BBSIS) | sin clave, sin límite publicado; reuso ESCB citando la fuente | diaria (día hábil); en vivo, caché 6 h | ninguno | no | sin cifra, `no_disponible` con aviso |
| `dbnomics` | Deuda pública % PIB ESP/DEU, último año cerrado (FMI WEO) | sin clave, sin límite publicado | WEO semestral; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `fred` | Series FRED | clave según plan; verificar en fred.stlouisfed.org | por serie; en vivo | ninguno | no | sin cifra, `no_disponible` con aviso |
| `fomc_calendar` | Calendario de reuniones FOMC | sin clave, sin límite publicado | por reunión | ninguno | no | sin calendario, con aviso |
| `bls_calendar` | Calendario de publicaciones BLS | sin clave, sin límite publicado | por dato | ninguno | no | sin calendario, con aviso |
| `official_fx` | Tipos de cambio oficiales (NBG, CBC) | sin clave, sin límite publicado | diaria | ninguno | no | sin tipo, con aviso |

Antigüedad macro: sin techo en el panel de salud; el servicio marca
`desfasado`/`sin_datos` con aviso literal
(`macro_source_registry.indicator_line`). El área macro es la que más
se movió en 3 días y la menos auditada: sin test de contrato ni alerta
cuando cambia un esquema, una URL o una serie (pendiente, ver abajo).

## Precios

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `yahoo_finance` | Cotizaciones, fundamentales, radar | sin API oficial; términos prohíben scraping sin permiso | en vivo bajo demanda | `alpha_vantage` (declarado, sin consumidores) | no | vacío o sin cifra; FMP/yahoo_intraday paradas semanas en oct-2026 sin aviso (hoy las cubre el watchdog de frescura) |
| `yahoo_quotesummary` | Insiders de Canadá y datos quoteSummary con crumb (no oficial; SEDI es la verdad manual) | sin API oficial; términos prohíben scraping sin permiso | ingesta programada de insiders CA; bajo demanda | ninguno | no | circuito propio: un 429 de crumb no degrada precios ni bloquea el chart |
| `twelvedata` | FX para ingesta | según plan contratado; verificar en twelvedata.com/pricing | ingesta FX periódica | ninguno | no | sin tipos nuevos; fallo registrado, no se inventa el último |
| `finnhub` | Perfiles y backfill | clave según plan; verificar en finnhub.io | backfill diario 04:50 | ninguno | no | backfill sin filas nuevas, fallo registrado |
| `fmp` | Cotizaciones y fundamentales | clave según plan; verificar en financialmodelingprep.com | en vivo; backfills periódicos | ninguno | no | vacío o sin cifra; parada semanas en oct-2026 sin aviso (hoy la cubre el watchdog de frescura) |
| `alpha_vantage` | Respaldo declarado de Yahoo | clave según plan; verificar | bajo demanda | ninguno | no | sin dato; el respaldo no se ejecuta |
| `marketstack` | SIN CONSUMIDOR en `main` | no aplicable; verificar plan si se reactiva | sin consumidor | ninguno | no | no aplicable |
| `stooq` | Cotizaciones | sin clave, sin límite publicado | bajo demanda | ninguno | no | sin dato; ficha excluida de la app (licencia) |
| `damodaran` | ERP y datos de valoración | sin clave, sin límite publicado | por publicación del autor | `settings_erp` | **sí** | WACC vuelve al ERP de settings declarando procedencia |
| `openfigi` | Identificadores FIGI | sin clave con throttling; verificar en openfigi.com | bajo demanda | ninguno | no | sin identificador, con aviso |

## Noticias

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `rss` | Titulares de emisores y medios | sin clave (pacing por feed) | barrido 15 min; seguidas 30 min | ninguno | no | sin titulares nuevos; fallo registrado |
| `gdelt` | Noticias globales (DOC 2.0) | sin clave; 429 por IP, Retry-After, máx. 2 reintentos | universo 6 h (~3 h/tenant); macro 1 h | Yahoo RSS + Google News RSS (carril por ticker) | **sí** | 429 tipado (`GdeltRateLimited`) con ventana; el carril por ticker sigue con RSS |
| `news_rag` | Búsqueda semántica de noticias (Qdrant `news_rag_v1`) | sin límite (almacén propio) | TTL 90 días, half-life 30 días | ninguno | no | APAGADO por defecto (`NEWS_RAG_ENABLED=false`): sin corpus |

## Filings

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `sec_edgar` | Filings, hechos XBRL, ownership | 10 req/s; User-Agent con contacto | refresco cada 4 h; backfill diario 03:40 | `hf_snapshot` (mirror en 401/403) | **sí** | mirror HF o sin hechos nuevos, fallo registrado |
| `esef` | Paquetes ESEF europeos | sin clave, sin límite publicado | ingesta periódica | `esef_snapshot` (snapshot local) | **sí** | ingesta desde snapshot o sin documentos nuevos |
| `cnmv` | Hechos relevantes y cortos (ES) | sin clave, sin límite publicado | diaria | ninguno | no | sin hechos nuevos, fallo registrado |
| `esma_firds` | Identidad ISIN/MIC/venue/LEI UE (testigo, tras flag) | sin clave, sin límite publicado; atribución a ESMA | full semanal + delta diario a caché local; apagado por defecto | ninguno | no | flag apagado o sin testigo, error explícito; discrepancias «en revisión» |
| `fr_inpi` | Cuentas consolidadas públicas francesas por SIREN | sin clave; 50.000/día observadas, no garantizadas | solo CLI, apagado; caché local 6 h, vacíos 15 min | ninguno | no | distingue falta de datos, cuota, caída y contrato inválido |
| `fca_nsm` | Documentos regulados (UK) | sin clave, sin límite publicado | periódica | ninguno | no | sin documentos nuevos, fallo registrado |
| `gleif` | Identidad LEI/nombre legal por ISIN o nombre (testigo ESEF) | sin clave, 60 req/min por usuario; datos CC0 1.0 | en vivo bajo demanda en la resolución de emisor ESEF; sin circuito de salud propio aún | ninguno | no | sin testigo LEI, error explícito (fail-closed); no se inventa identidad |
| `companies_house` | Filings de empresas británicas | clave según plan; verificar | periódica | ninguno | no | sin filings nuevos, fallo registrado |
| `house_ptr` | Operaciones de congresistas (US) | sin clave, sin límite publicado | cada 6 h | ninguno | no | sin disclosures nuevas, fallo registrado |
| `form13f_dataset` | Posiciones 13F en bloque | sin clave (dataset público) | trimestral | ninguno | no | sin dataset nuevo, fallo registrado |
| `form_nport_dataset` | Carteras de fondos N-PORT | sin clave (dataset público) | trimestral | ninguno | no | sin dataset nuevo, fallo registrado |
| `ir` | Comunicados y presentaciones de emisores | sin clave; términos de cada emisor | refresco 1 h | ninguno | no | sin comunicados nuevos, fallo registrado |
| `amf_vad` | Ventas en corto (AMF, FR) | sin clave; reutilización no comercial | periódica | ninguno | no | sin datos nuevos, fallo registrado |
| `tracefour` | Operaciones de directivos (PDMR, UK) | sin clave, sin límite publicado | periódica | ninguno | no | sin operaciones nuevas, fallo registrado |
| `subtel` | Decretos de telecomunicaciones (CL) | sin clave, sin límite publicado | diaria (24 h) | ninguno | no | sin decretos nuevos, fallo registrado |
| `nasdaq` | Calendario de resultados | sin clave, sin límite publicado | bajo demanda | ninguno | no | sin calendario, con aviso |
| `finra` | Volumen corto diario y posición quincenal | sin clave, sin límite publicado | diaria / quincenal | ninguno | no | sin datos de cortos, con aviso |

### Francia: contraste manual, no fuente automática de valoración

Desde `data-engine`: `GERARAI_FR_INPI_ENABLED=1 python -m app.services.fr_inpi_evidence 775670417`.
Usar solo un SIREN contrastado con el [registro francés](https://annuaire-entreprises.data.gouv.fr/entreprise/775670417).
Sin mapeo por ticker, escritura en base de datos, Cerebro, RAG ni UI.

[Ratios Financiers (BCE / INPI)](https://www.data.gouv.fr/datasets/ratios-financiers-bce-inpi),
Ministères économiques et financiers (DGE), RNCS / INPI. La
[licencia Etalab 2.0](https://www.data.gouv.fr/pages/legal/licences/etalab-2-0)
admite redistribución, también comercial, citando la fuente y su última
actualización (`dataset_modified`, no la fecha de consulta). El 13-12-2026
el portal indicaba 15-09-2026, sin frecuencia comprometida. Dos consultas
por SIREN en frío: metadatos y registros. Respetar las cabeceras de cuota.

Solo último cierre público consolidado ([tipo K del INPI](https://www.inpi.fr/sites/default/files/doc_tech_comptes_annuels_avril_2021_v1.8.pdf#page=8)).
Los importes en EUR son los originales, no verificados contra las cuentas
auditadas. Un cero queda señalado como `unverified_zero`; un nulo o un campo
ausente no se convierte en cero ni se sustituye por el año anterior.

## Cripto

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `kraken_market` | Precio y volumen spot + ticker en vivo | sin clave (API pública) | escáner 60 min; ticker por tick | Coinbase como contraste | no | si el ticker falla no se abre ni se cierra nada ese tick; `precio_fuente=sin_precio_vivo` |
| `coinbase_market` | Precio spot de contraste | sin clave (API pública) | por tick del escáner | ninguno | no | fila sin contraste; status `partial` con aviso |
| `okx_derivados` | Funding y open interest | sin clave (API pública) | por tick del escáner | ninguno | no | sin funding/OI ese tick; la señal no se inventa |
| `fng_alternative` | Fear & Greed Index | sin clave, sin límite publicado | diaria | ninguno | no | sin índice, con aviso |

## LLM

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `llm` | Respuestas del Cerebro y del chat | cuotas OpenCode Go + límites de cada backup; sin cifra en el repo | en vivo; respuestas de fallback nunca se cachean | OpenCode Go (`deepseek-v4.1-flash`) → OpenCode free → Gemini (solo plan gratuito confirmado), con `fallback_trail`; Groq/OpenRouter fuera de la cadena de plataforma | **sí** | 503/pausa honesta si todo falla; la respuesta por respaldo se marca («Respondido por respaldo (Gemini) porque OpenCode Go falló: \<motivo\>») |

## Almacén

| Proveedor | Qué da | Cuota/límite | TTL/cadencia | Fallback | Automático | Si cae |
|---|---|---|---|---|---|---|
| `qdrant` | Índices RAG (legacy 384, v2 e5-large, `news_rag_v1`) | sin límite (infra propia) | legacy sin TTL; `news_rag_v1` 90 días | `keyword_search` (`lexical_only`), solo en la búsqueda universal | **sí**, solo búsqueda universal | solo la búsqueda universal responde `lexical_only` con `vector_status=unavailable:<tipo>`; frontera unificada marca la pata degradada; el resto de llamadores del RAG legacy siguen fail-open (ver Pendiente) |
| `redis` | Caché y colas (Dramatiq) | sin límite (infra propia) | según clave | `in_memory_lru` (declarado, NO automático) | no | fail-open: sin Redis la función se ejecuta sin caché |

## Degradado explícito: contrato

1. **Nunca una respuesta vacía indistinguible de proveedor caído.**
   `app/providers/degradation.py` (`ProviderOutcome`, `outcome_for_search`)
   es el vocabulario común que distingue «sin evidencia» (vacío
   legítimo) de «proveedor caído» (vacío con error). Ojo al alcance:
   la búsqueda universal NO usa `ProviderOutcome`; su fallback es
   propio y solo cubre la búsqueda total: con Qdrant caído responde
   `vector_status=unavailable:<tipo>` y modo `lexical_only` (antes:
   `available` con cero filas). La frontera unificada y el contexto
   de tesis ya marcaban la pata degradada (`UnifiedResult.degraded`,
   #7727). Los demás llamadores del RAG legacy siguen fail-open (ver
   Pendiente).
2. **Servir último dato bueno solo con su fecha visible.**
   `ProviderOutcome(served_from="last_good")` exige `as_of`: un dato
   bueno sin fecha no se sirve. `stale_label()` produce
   «dato de 2026-12-10 (hace 1 día)»; sin fecha, «sin fecha», nunca
   presentado como fresco.
3. **Antigüedad por capa (panel de salud):** precios 4 días, noticias
   7 días, documentos 30 días, fundamentales 90 días sin escritura.
   El watchdog de frescura (60 min) alerta in-app al entrar en stale;
   el de salud (5 min) vigila los circuitos.

## Pendiente (no es código de esta PR)

- **Dar de alta en `data_source_health`:** `fed_iorb`,
  `treasury_auctions`, `twelvedata`, `marketstack`, `amf_vad`, `llm`
  tienen ficha aquí pero ningún circuito en vivo. El test
  `test_pendientes_de_alta_en_salud_declarados` pinea la lista: dar de
  alta un circuito es quitar una fila de ese test, no descubrir el hueco.
- **Cifrar las cuotas «verificar»:** Twelve Data, Finnhub, FMP, Alpha
  Vantage, FRED, Companies House, OpenFIGI y la cadena LLM no tienen
  cifra en el repo; hay que leer cada plan contratado y anotarlo aquí.
  No exige claves nuevas ni cambios de despliegue.
- **Fail-closed en los otros llamadores del RAG legacy:** `chat_service`,
  `knowledge_chat` y `recommendation_engine` siguen con el default
  fail-open (`[]` con warning). Esta PR convierte solo la búsqueda
  universal, que es la que expone `vector_status` al usuario.
- **Contrato de deriva de fuentes oficiales:** el área macro sigue sin
  test de contrato ni alerta cuando cambia un esquema, una URL o una
  serie (SOFR-IORB, subastas, H.4.1, FX, cripto).
- **`redis` fail-open:** sin Redis la función se ejecuta sin caché y la
  respuesta no lo marca. Pendiente de decidir si se marca o se cierra.
- **`marketstack`:** sin consumidor en `main`; reactivarlo exige
  decidir plan, clave y ficha de salud (ver `docs/ROTACION_CLAVES.md`).
