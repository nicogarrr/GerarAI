# Motor de recomendaciones de inversión

El cerebro de GerarAI puede recomendar qué estudiar usando **todos** los
datos que ya tiene el repo. Es investigación, no asesoramiento financiero:
cada recomendación lleva el aviso «Not financial advice» y explica qué dato
sostiene cada afirmación, con su fuente.

> **Not financial advice** — Esto es investigación, no asesoramiento financiero.

## Dónde vive

| Pieza | Fichero |
|---|---|
| Motor (puro, determinista, sin LLM) | `data-engine/app/services/recommendation_engine.py` |
| API (solo lectura) | `data-engine/app/api/routes/recommendations.py` (`GET /api/recommendations/{ticker}`, `GET /api/recommendations?tickers=A,B`) |
| Acciones del frontend | `lib/actions/recommendations.actions.ts` (`getRecommendation`, `getRecommendations` por lotes) y `lib/actions/ticker-context.actions.ts` (`getTickerContext`: tickers de cartera + watchlist) |
| Vista de ranking | `app/(root)/recomendaciones/page.tsx` + `components/research/RecommendationsRanking.tsx` (ranking de cartera + watchlist: veredicto, puntuación, confianza como cobertura, hueco principal; ruta en `ROUTE_CATALOG`, hub `/research`) |
| Tests | `data-engine/tests/test_recommendation_engine.py`, `data-engine/tests/test_recommendation_engine_bordes.py` (bordes de cada umbral) |
| Guard de honestidad | `scripts/recommendations-honesty-guard.test.ts` |
| Textos | `lib/i18n/messages/{es,en}/recommendations.json` |

## Fuentes (reutilizadas, no duplicadas)

Verificación hecha en `main` (26820ba) contra la revisión del cerebro/RAG
de 2026-12-07 (`workspace/your_files/revision-cerebro-rag-biblioteca.md`):
el motor usa **solo las fuentes que de verdad aportan datos**; las apagadas
o no cableadas se declaran en `disabled_sources` en cada respuesta, no se
simulan.

| Dato | Fuente en el repo | Estado |
|---|---|---|
| Valor justo único (tesis o motor) | `fair_value_service.resolve_fair_values` | Activa. Cobertura propia baja: solo 15 de 48 posiciones tienen tesis publicada, así que muchos tickers saldrán `sin_base` hasta cerrar esa cobertura |
| Qué invalidaría la tesis | `thesis_invalidation_rules.syncable_thesis_rules` + `describe_rule` | Activa |
| Precio de mercado | `cached_market_data.CachedMarketDataService.get_latest_price` | Activa |
| Noticias de la empresa | `NewsEvent` persistidos (con fuente y URL); ingesta programada (`refresh_news`) | Activa. Las noticias **no** entran en Qdrant ni en valoración: el motor las lee directamente, no vía RAG |
| Screener | `SavedScreenMatch` persistidos; `ScreenerService.run_saved` corre en el refresco de mercado | Activa |
| Cartera | `cached_portfolio_valuation` (resumen de posiciones) | Activa |
| Nivel DCA | `dca_level_reader.read_dca_levels` sobre `DcaSignalState`, escrito por `dca_signal_service` | Activa |
| Alertas de nivel de entrada | `ResearchAlert`; evaluación programada cada 5 min (`alert_rule_evaluation`) | Activa |
| Insider | `InsiderTransaction` (Form 4, `ca_insider_ingestion` en workers) | Activa |
| Catalizadores | `catalyst_calendar_service.build_catalysts` alimentado solo con tablas guardadas: `EarningsDate` (refresco programado), `DividendRecord`, `CorporateAction` | Activa (tras corregir la primera versión, que lo llamaba con listas vacías y siempre salía vacío) |
| RAG legacy | `rag.RAGIndex.search` (colección `portfolio_research_documents`) | **Apagada por defecto**: solo se busca si `CAVAAI_ENABLE_VECTOR_CHAT=1`, el mismo interruptor que usa `chat_service`. Apagada, queda en `disabled_sources` |
| RAG de conocimiento | `knowledge_rag` (`knowledge_rag_v1`) | **Apagado**: `KNOWLEDGE_RAG_ENABLED=false` por defecto, API 503, sin corpus real ni piloto ejecutado. El motor no lo consulta |
| Doctrina / biblioteca (RAG v2 e5-large) | índice descrito en el frontend (3.020 puntos, 586 documentos) | **No cableado** para recomendaciones: el backend no expone una búsqueda por ticker para el motor; la contradicción v2 vs `knowledge_rag` apagado sigue sin verificarse en producción |
| Equipo de expertos | `expert_team` | **Apagado**: `EXPERT_TEAM_ENABLED=false` por defecto y no escribe `ThesisVersion` |
| Consenso de analistas | `analyst_targets_service` | **No cableado** en el adaptador: solo se acepta ya resuelto por quien llama. El control de consenso sí existe en la puerta de publicación de tesis, pero el motor no lo consulta |
| Institucional 13F | `ManagerHolding` guarda CUSIP + nombre del emisor y el repo prohíbe inferir tickers: el adaptador **no** afirma posiciones 13F por ticker; el motor acepta el bloque solo cuando quien llama lo aporta ya resuelto (p. ej. `brain_13f_tools`) | No cableado por ticker |

Cada fuente va en su propio `try/except` en `build_inputs`: si una falla,
ese bloque queda en `SIN_DATOS` y el resto sigue. El adaptador no recalcula
el motor de valoración (usa lo persistido) y no usa LLM: la puntuación es
determinista y la explicación sale de plantillas.

## Regla de puntuación y confianza (máx. 100)

| Bloque | Puntos | Regla |
|---|---|---|
| Valoración | 0–35 | Curva continua con rendimientos decrecientes (`_VALUATION_ANCHORS`, rec-v2; umbrales de veredicto rec-v3): 0% → 9; +15% → 20; +30% → 26; +50% → 30; +100% → 35 (único máximo); por encima de +100% el potencial es extremo y no se publica ni puntúa (bloqueo `extreme_upside`). Sin saltos ni saturación desde el 30% |
| Tesis publicada vigente | 0–10 | 10 solo si `thesis_status` es `published`. Un borrador o una tesis archivada no puntúa y se cita como «Tesis (estado: borrador) vN», nunca como «publicada» |
| Consenso de analistas | 0–10 | Curva continua sobre el upside del objetivo medio (0% → 2; +5% → 5; +15% → 8; +30% → 10); un objetivo por debajo del precio o una recomendación de venta/reducción (vender, reducir, sell, reduce, underperform, underweight) no puntúa. 5 si solo hay recomendación no negativa |
| Screener | 0–10 | Por nº de screens que casa: 1 → 4; 2 → 7; 3 → 9; 4+ → 10 |
| Catalizadores próximos | 0–10 | Por nº de catalizadores **futuros fechados y únicos** en 90 días: 1 → 4; 2 → 7; 3 → 9; 4+ → 10. Uno pasado o sin fecha no puntúa, no completa el bloque y se declara en `risks`; las claves inglesas conocidas se leen en castellano y NASDAW se lee NASDAQ |
| Noticias / análisis | 0–5 | 5 si hay noticia positiva, 2 si hay noticias no negativas; solo noticias negativas (o ninguna) = 0 y se citan como riesgo |
| Insider | 0–5 | 5 solo si las compras superan a las ventas; compras == ventas = 0 |
| Institucional 13F | 0–5 | 5 si viene resuelto como compra neta |
| Nivel DCA | 0–5 | nivel ≥ 3 → 5; 2 → 3; 1 → 1; recorte → 0 |
| Cartera | 0–5 | 5 si está en cartera sin sobrepeso (> 10% → 2) |

**Confianza (0–1):** fracción de los 10 bloques de datos presentes, con
tope 0,6 si el valor justo está desactualizado (`stale`) y 0,5 si no es
publicable. La discrepancia entre modelos también topa (rec-v3): cifra
canónica fuera de su propio rango de escenarios → tope 0,5
(`model_discrepancy`) y veredicto máximo `vigilar`; rango muy ancho
(>100 % de la cifra), avisos del modelo o inputs estimados → tope 0,6
(`wide_scenario_range` / `model_warnings` / `estimated_inputs`), sin
cerrar la puerta de potencial. Antes el motor descartaba
`scenario_range`/`warnings`/`estimated_inputs` de la lectura canónica y
la recomendación no bajaba confianza aunque la ficha declarara los
modelos incoherentes. **No es una probabilidad de acierto**: la vista la presenta como
«N de 10 bloques de datos» y muestra el tope cuando aplica
(`confidence_cap` / `confidence_cap_reason` en `to_dict()`).

**Desglose expuesto en `to_dict()`:** `score_components` (puntos por bloque,
claves `valoracion`, `tesis`, `analistas`, `screener`, `catalizadores`,
`noticias`, `insider`, `institucional`, `dca`, `cartera`; suman la
puntuación), `confidence_blocks_present` (bloques presentes, en el orden de
`DATA_BLOCKS`), `confidence_blocks_total` (10), `confidence_cap` y
`confidence_cap_reason` (`stale_fair_value` / `not_publishable` /
`fair_value_not_plausible` / `model_discrepancy` / `wide_scenario_range` /
`model_warnings` / `estimated_inputs` / `null`).
El tope es un techo aplicable, no un recorte: la confianza puede estar por
debajo sin que el techo «muerda», y el veredicto se capa a `vigilar` siempre
que el valor justo esté desactualizado o no sea publicable.

**Calidad frente a completitud:** `quality_score` (0–100) normaliza los
bloques de señal (valoración, analistas, noticias, insider, institucional,
DCA; máx. 65) y `completeness_score` (0–100) es la cobertura de bloques;
`score_groups` reparte el total entre señal y presencia/contexto (tesis,
screener, catalizadores, cartera; máx. 35). Datos completos con señal floja
y señal fuerte con huecos se leen distinto, y la fila del ranking lo pinta.
Noticias, screens, alertas, citas y frases del porqué se deduplican por
texto normalizado; cada cita lleva `as_of`/`period` cuando la fuente los
declara y, si no, el detalle dice «sin fecha/periodo declarado».

**Puerta única de valoración (antes de puntuar):** solo un valor justo
`publishable is True` explícito, vigente (no `stale`), plausible (banda
0,2x–5x) y en divisa comparable genera potencial y puntos de valoración.
Sin clave `publishable`, con `None` o con cualquier valor que no sea el
booleano `True` no es publicable (fail-closed). Es la misma puerta que
oculta el margen de seguridad en la ficha (`safetyMargin`): sin puerta no
hay margen, ni potencial, ni 35/35 en ninguna superficie; la cifra
orientativa o antigua se cita etiquetada y nada derivado se publica. La
vista repite la puerta (`valuationDecisionGrade`) para respuestas
antiguas/cacheadas y ordena lo que no la pasa tras lo publicable vigente.

**Cero explicado:** si ningún ticker llega a `estudiar`, la página pinta el
embudo secuencial con conteos por filtro (evaluadas → publicable → vigente
→ plausible → potencial ≥15% → puntuación ≥50 con corroboración ≥15
fuera de valoración → confianza ≥50%,
`recommendationFunnel`); si no hay empresas o el motor no responde, pinta
los conteos del universo (cartera/watchlist/únicas/consultadas/devueltas/
sin empresa) y, en fallo, reintento manual. En frío el lote no bloquea:
el motor responde `pending` al instante, calcula en fondo por trozos
(primero 10, luego de 25 en 25) y sirve parciales fechados
(`pending`/`partial`/`computed`/`total`) hasta completar; la vista pinta
el parcial útil y reintenta sola unos segundos. Inicio precalienta el
mismo universo tras responder (`warmRecommendations` en `after()`), así
que al abrir la página el lote suele estar caliente (fresco 120 s) o con
parcial. Una copia completa vencida se sirve fechada (`stale` + `as_of`)
mientras refresca en fondo y la página declara su fecha.

**Veredictos** (acciones de investigación, nunca órdenes):

- `estudiar`: puntuación ≥ 50, corroboración ≥ 15 puntos fuera del bloque de valoración, confianza ≥ 0,5 y upside ≥ 15% (rec-v3). El 65 anterior suponía los 10 bloques cableados; analistas (10) e institucional (5) no lo están en el adaptador y cartera (5) solo suma si se tiene, así que el techo real de una watchlist era 80 y un caso corroborado típico (50–60) nunca llegaba: 0 para estudiar pese a potenciales altos. La corroboración impide que el potencial solo baste por completitud. Si el valor justo está desactualizado, no es publicable o discrepa de su rango de escenarios, el tope es `vigilar`. Con la puerta completa (publicable, vigente, plausible, sin discrepancia entre modelos, divisa comparable), `study_blockers` lista cada filtro que impide «estudiar» en orden de embudo (incluida la puntuación/corroboración rec-v3 como `score_below_threshold`) y `study_blocker_reason`/`what` dan el primero en llano, con el motivo de no publicable del servicio de valor justo cuando existe: un potencial orientativo alto en otra pantalla no cuenta hasta publicar la valoración, y se dice.
- `vigilar`: puntuación ≥ 40.
- `no_prioritaria`: resto.
- `sin_base`: sin valor justo.

## Límites (honestidad fail-closed)

- **Sin valor justo no hay recomendación.** El veredicto es `sin_base`,
  la puntuación es `None` y la confianza 0: jamás se inventa un potencial.
- **Un dato ausente es `SIN_DATOS`**, nunca un valor supuesto.
- **Sin fuentes RAG no se cita nada.** Las citas RAG son solo los
  documentos que devuelve `RAGIndex.search`, y solo se busca si
  `CAVAAI_ENABLE_VECTOR_CHAT=1`. El RAG de conocimiento y el equipo de
  expertos están apagados y se declaran en `disabled_sources` en cada
  respuesta: la recomendación dice qué no pudo consultar, no lo esconde.
- **13F sin inferencia de tickers.** Ver la tabla de fuentes.
- **El motor no persiste nada ni ejecuta órdenes.** `build_recommendation`
  es una función pura sobre `RecommendationInputs`; la API es `GET` y no
  escribe. Las recomendaciones son investigación: no son órdenes de compra
  ni de venta.
- **Coste 0.** Sin LLM y sin servicios de pago nuevos; reutiliza datos ya
  persistidos o en caché.

## Hecho en 2026-12-11 (UX-4/UX-5, auditoría 4)

- La vista de ranking vuelve: `/recomendaciones` ya no redirige a `/research`
  y muestra el ranking de cartera + watchlist con veredicto, puntuación,
  confianza como cobertura de datos y hueco principal por ticker, usando la
  API por lotes y cableando `getRecommendation`/`getRecommendations`
  (antes sin llamadores). La ruta está en `ROUTE_CATALOG` (hub `/research`,
  sin entrada en el menú lateral).
- `to_dict()` expone `_score_components` y la cobertura de confianza; la
  confianza se explica como «N de 10 bloques de datos», nunca como
  probabilidad de acierto, con el tope visible si aplica.

## Fase 2 (pendiente, fuera de esta PR)

- Consenso de analistas resuelto en el adaptador (hoy solo vía parámetro).
- Análisis de alertas (`alert_analysis_service.read_analysis`) por ticker.
- Ejecutar el piloto del RAG de conocimiento y, si pasa, cablearlo en el
  motor con su propio gate (hoy apagado y declarado).
- Cerrar la cobertura de tesis propias (33 de 48 posiciones sin tesis
  publicada): es el mayor límite real del motor, porque sin tesis ni
  valoración del motor no hay recomendación.
- Historial de recomendaciones (persistir solo como registro de
  investigación, nunca como hecho) y seguimiento de aciertos.
