# De la pantalla a su fuente

Mapa de los siete flujos prioritarios, leído en el código de la revisión 43ee86c2. Las rutas y tablas de abajo describen el cableado, no certifican datos actuales ni validan todas las pantallas. Repetir el smoke con cuenta de QA tras el despliegue.

| Pantalla | Acción / destino backend | Fuente y autoridad | Criterio de smoke de solo lectura |
|---|---|---|---|
| Inicio (`/inicio`) | `PersonalizedOverview` llama a `/api/home/portfolio`, `/alerts`, `/watchlist` y `/thesis` bajo `/api/home`; las secciones usan las acciones de las pantallas de detalle | Agregados de Cartera, Watchlist, Alertas y tesis; cada bloque tiene su propio estado | Tras cargar, comparar los agregados con el detalle; no convertir una caída en cartera vacía |
| Cartera (`/portfolio`) | `portfolio.actions.ts`: `/api/portfolio/summary`, `/positions`, `/transactions`, `/snapshots` dentro del mismo prefijo | `positions`, `transactions`, `portfolio_daily_snapshots`; cuenta de QA y divisa base | Cuadrar posiciones, precio, fecha, divisa, y separar ausencia de dato de valor cero |
| Watchlist (`/watchlist`) | `watchlist.actions.ts`: `/api/watchlist`, `/api/watchlist/metrics/{ticker}`, `/api/watchlist/thesis-coverage` | `watch_items`, empresas y cierres, versiones de tesis; reglas del tenant aparte | Mismo emisor, cotización y moneda que ficha; una tesis no disponible no es una compra evitada |
| Ficha (`/research/{ticker}`) | `research.actions.ts`: `/api/companies/{ticker}/snapshot`, más endpoints por panel | `companies`, `market_prices` y datos dependientes del panel, como `financial_facts`, `news_events` | Comparar ticker y bolsa antes de cruzar cifras; distinguir precio del modelo, último cierre y cotización actual |
| Biblioteca (`/knowledge`) | `research-tools.actions.ts`: `/api/knowledge/documents/page`, `/search` bajo `/api/knowledge/documents`, `/api/knowledge/collections`; `knowledge-chat.actions.ts`: `/api/knowledge/chat` | `knowledge_documents`, `knowledge_chunks`, búsqueda legacy Qdrant y respaldo SQL; no confundir con v2 unificado del Cerebro | Listado y cita apuntan a un documento legible y permitido; caso sin evidencia y aislamiento de colección |
| Tesis (`/research/{ticker}/tesis`) | `research.actions.ts`: `/api/thesis/{ticker}/latest`, `/versions`, `/history` bajo el mismo prefijo | `thesis_versions`; estados de publicación, snapshots de valoración y fuentes de la versión | Abrir una publicada ya existente; comparar estado y fuentes con ficha y verificar modo factual/LLM sin generar |
| Alertas (`/alerts`) | `alerts.actions.ts`: `/api/alerts` para disparos y `/api/alerts/rules` para reglas | `alert_rules`, `research_alerts`, `alert_deliveries`; preferencia de canal no prueba entrega | Ver reglas y disparos existentes; ninguna entrega de prueba ni creación de reglas |

Cerebro es transversal: el chat usa `/api/chat`; guía de ticker usa `/api/research/assistant`; Biblioteca usa `/api/knowledge/chat`. Comparar fuente, emisor, fecha y abstención entre modos sin suponer que usan el mismo recorrido.

## Cómo reconciliar emisores sin barra

Ejecutar `data-engine/scripts/export_price_gap_30d.sql` solo tras el despliegue, fuera de backups, con `psql -X -q -v ON_ERROR_STOP=1 -f ... > gaps.csv` contra una copia identificada o con permiso de lectura. No incluye carteras ni posiciones. La fecha de corte UTC es explícita en todas las filas. Cada fila conserva la última fecha con registro, la última barra con `close > 0`, su fuente y la evidencia de baja si existe. Cuenta de referencia original: 190 sin registro en 30 días, antes de exigir cierre positivo. El CSV puede arrojar más casos al excluir ceros, y es una foto posterior, no un backfill del corte antiguo.

Clasificar primero bajas que ya tienen evidencia primaria. Para el resto no se inventa una causa: confirmar si el instrumento es elegible para el proveedor (el auditor `audit_close_coverage.py` ya documenta el perímetro de yfinance), y contrastar la bolsa y un valor par de la misma sesión. Distinguir suspensión confirmada, símbolo sin mapeo, proveedor que rechaza/unidad no verificable, lote fallido y ausencia sin evidencia. No sustituir una barra diaria por un spot. No cambiar el estado del emisor desde este informe.

## Inventario de rutas de `app/(root)`

67 archivos de página. La matriz anterior traza siete flujos; los demás quedan como inventario de cola, **sin endpoint/fuente auditados ni ejecución de QA**. Los grupos Next no forman parte de la URL.

- `/alerts` (matriz)
- `/calendar/dividendos`
- `/calendar/ipos`
- `/calendar`
- `/calendar/resultados`
- `/calendar/suscripcion`
- `/corporate-actions`
- `/cripto`
- `/cuellos`
- `/discover`
- `/export`
- `/inicio` (matriz)
- `/insider`
- `/inversores/[slug]`
- `/inversores/aprender`
- `/inversores/canales`
- `/inversores/cartas/[id]`
- `/inversores/cartas`
- `/inversores/conceptos/[slug]`
- `/inversores/conceptos`
- `/inversores`
- `/inversores/videos`
- `/knowledge` (matriz)
- `/knowledge-graph`
- `/macro-calendar`
- `/mercados`
- `/moderacion`
- `/ownership`
- `/paper-trading`
- `/plan`
- `/politicos`
- `/portfolio/intelligence`
- `/portfolio` (matriz)
- `/portfolio/riesgo`
- `/portfolio/stress`
- `/portfolio/what-if`
- `/propicks/estrategias`
- `/propicks`
- `/recomendaciones`
- `/research/[ticker]/decision-lessons`
- `/research/[ticker]/driver-assumptions`
- `/research/[ticker]/filings`
- `/research/[ticker]/financial-terminal`
- `/research/[ticker]/informe`
- `/research/[ticker]/management-credibility`
- `/research/[ticker]` (matriz)
- `/research/[ticker]/share-capital`
- `/research/[ticker]/shorts`
- `/research/[ticker]/tesis` (matriz)
- `/research/assistant`
- `/screener/fosos` (antes `/research/moat-ranking`, redirect permanente)
- `/research/news`
- `/research`
- `/research/sources`
- `/risk`
- `/screener`
- `/screeners/[screenId]`
- `/screeners`
- `/search`
- `/security`
- `/settings`
- `/stocks/[symbol]`
- `/taxes/cosecha`
- `/taxes`
- `/temas`
- `/track-record`
- `/watchlist` (matriz)
