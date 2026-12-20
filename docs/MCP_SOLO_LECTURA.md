# Servidor MCP de solo lectura (39 herramientas)

GerarAI expone un servidor MCP (Model Context Protocol) de solo lectura en
`POST /api/mcp`, al estilo de ROIC: muchas herramientas de consulta, una
sola clave API y ninguna vía de escritura. Un cliente MCP (Claude, Cursor,
VS Code, Windsurf, un script) puede consultar el maestro de empresas,
cierres con fecha y fuente, screener estructurado y en lenguaje natural y,
si el operador lo habilita, la tesis, valoración, moat, noticias,
watchlist, alertas, DCA, métricas y cartera de la cuenta autorizada.

Investigación, no asesoramiento financiero.

## Autoservicio con tu clave API (recomendado)

Crea tu clave en **Ajustes → Conexiones → API pública** (la misma de la API pública v1,
`gerar_live_...`) eligiendo scopes, y úsala como `Authorization: Bearer
<clave>` o `X-API-Key`. La clave manda: solo se anuncian las herramientas
de tus scopes y solo sobre datos de tu cuenta — `research:read` (maestro,
moat, noticias, métricas…), `valuation:read` (valoración y DCA),
`thesis:read` (tesis e historial), `watchlist:read` (watchlist y
alertas), `screener:read` (screeners), `community:read` (feed y tesis de la
comunidad visibles para tu cuenta; márcalo a propósito) y `portfolio:read` (cartera,
efectivo y plan; márcalo a propósito). Revocar la clave corta el MCP al
instante. El token de operador queda solo como mantenimiento del maestro:
ya no concede cuenta ni cartera de un tenant fijo.

## Instalación en 1 clic

Genera los enlaces y snippets para tu cliente (sin filtrar la clave salvo
que pases `--con-clave`):

```bash
python3 data-engine/scripts/mcp_instalacion.py
# Con la clave incrustada, solo para tu máquina:
GERARAI_MCP_TOKEN=<clave> python3 data-engine/scripts/mcp_instalacion.py --con-clave
```

Eso imprime:

- **Cursor**: deep link `cursor://anysphere.cursor-deeplink/mcp/install?...`
  (un clic y Cursor pide confirmar la instalación).
- **VS Code**: deep link `vscode:mcp/install?...`.
- **Claude Code**: un comando:

  ```bash
  claude mcp add --transport http gerarai https://gerarai.es/api/mcp \
    --header "Authorization: Bearer <TU_CLAVE>"
  ```

- **Claude Desktop / Windsurf / Cursor (stdio)**: snippet para pegar en la
  configuración MCP, usando el puente sin dependencias
  `data-engine/scripts/mcp_stdio.py`:

  ```json
  {
    "mcpServers": {
      "gerarai": {
        "command": "python3",
        "args": ["/ruta/a/GerarAI/data-engine/scripts/mcp_stdio.py"],
        "env": {
          "GERARAI_MCP_URL": "https://gerarai.es/api/mcp",
          "GERARAI_MCP_TOKEN": "<TU_CLAVE>"
        }
      }
    }
  }
  ```

- **Cliente con transporte HTTP**: snippet `{"type": "http", "url": ...,
  "headers": {"Authorization": "Bearer <TU_CLAVE>"}}`.

Comprobar la conexión sin abrir ningún cliente:

```bash
GERARAI_MCP_TOKEN=<clave> python3 data-engine/scripts/mcp_stdio.py --check
# GerarAI MCP responde. Herramientas disponibles: N
```

`--check` sale con código `0` solo si `ping` y `tools/list` devuelven una
respuesta JSON-RPC válida y la lista incluye herramientas con esquema de
entrada de tipo objeto. El conteo depende de los permisos de la clave. El
chequeo solo imprime un mensaje fijo y el conteo; no muestra la URL, el texto
remoto ni la clave. Si el servicio responde al ping pero no permite listar
herramientas, sale con `1` y explica dónde falló en `stderr`. Lo mismo si el
ping falla. Si no has configurado la clave, sale con `2`. No llama a ninguna
herramienta.

## Estado por defecto y permisos (fail-closed)

Encendido por defecto (desde 2026-12-16), pero nunca abierto: sin clave
válida responde 401 y solo se anuncian las herramientas de los scopes de
la clave. El operador puede apagarlo con `MCP_SOLO_LECTURA_ENABLED=false`
(responde 404 como si no existiera). El token de operador es opcional y
solo da acceso al maestro:

```bash
MCP_SOLO_LECTURA_ENABLED=true
MCP_SOLO_LECTURA_TOKEN=<clave de al menos 32 caracteres>
```

Con el flag encendido y sin clave válida, el endpoint responde 401: nunca
queda abierto por una configuración a medias.

Tres grupos de herramientas, cada uno con su permiso. Con clave de usuario
manda el scope de la clave (ver Autoservicio arriba); las variables
`*_TENANT_ID` de versiones anteriores ya no se usan en esta ruta y ningún
tenant fijo declarado en servidor concede cuenta ni cartera. El token de
operador solo anuncia el grupo Maestro.

| Grupo | Herramientas | Permiso |
| --- | --- | --- |
| Maestro | 11 | cualquier clave válida (o token de operador) |
| Cuenta | 26 | scopes de la clave (`research/valuation/thesis/watchlist/screener/community:read`) |
| Cartera | 2 | `portfolio:read` en la clave |

Sin el scope de un grupo, sus herramientas ni se anuncian en `tools/list`
ni responden. El cliente nunca elige cuenta: el tenant no es un argumento
de ninguna herramienta y cada consulta filtra por el dueño de la clave.

## Discovery

`GET https://gerarai.es/.well-known/mcp.json` publica los metadatos del
servidor sin clave ni datos: endpoint, transporte (POST JSON-RPC 2.0 sin
lote ni SSE), versiones de protocolo, cómo autenticarse y enlaces al
OpenAPI y a /developers. La lista de herramientas no va ahí: depende de
los scopes de cada clave y la da `tools/list` ya autenticado. No hay
sandbox anónimo ni clave de demostración compartida.

## Autenticación y límites

- Clave API por cabecera `Authorization: Bearer <clave>` o `X-API-Key:
  <clave>`, distinta de cualquier otro secreto, comparada en tiempo
  constante. Clave ausente o incorrecta: 401 con el formato esperado.
- Origen de navegador no declarado: 403. Un cliente web legítimo se
  declara con `MCP_SOLO_LECTURA_ALLOWED_ORIGIN`.
- Máximo de 300 peticiones por minuto por IP. Además, por IP y credencial
  se aplica el límite de la clave API o, para el token de operador,
  `MCP_SOLO_LECTURA_RATE_LIMIT_PER_MINUTE` (por defecto 60, rango 1–600).
  Al agotar un límite, la respuesta es 429 con `Retry-After`. Las
  respuestas que pasan por el contador (éxito, error tras contar o 202 de
  notificación) llevan `X-RateLimit-Limit`, `X-RateLimit-Remaining` y
  `X-RateLimit-Reset` del último cubo medido (IP antes de autenticar;
  clave después), como la API pública v1. No las llevan los rechazos
  previos al contador (404 con el flag apagado, 403 por origen) ni los
  del relay (405 por método, 413 por cuerpo, 502 si el motor no responde):
  ahí no se ha medido ninguna cuota y no se inventa una.
- En producción los procesos comparten las ventanas de 60 segundos en
  Redis. Si el contador no está disponible, se devuelve 503 con
  `Retry-After`. En desarrollo y pruebas se usa un contador local acotado.
- Cuerpo máximo de 64 KB, sin peticiones por lote, solo POST.
- Sin CORS: un origen de navegador no declarado es 403 (anti-rebinding)
  y no se sirve `Access-Control-Allow-Origin`; conecta desde tu cliente
  MCP o tu servidor, nunca con la clave en código de navegador.
- Todos los errores salen en JSON-RPC (`{jsonrpc, id, error:{code,
  message}}`), también los del transporte, con el `id` de la petición
  cuando el cuerpo se pudo parsear (`null` solo si no): 401 `-32001`, 403 `-32003`,
  404 con el flag apagado `-32004`, 413 `-32600`, 429 `-32029` (con
  `Retry-After`) y 503 `-32603`. El status HTTP no cambia; lo que ya no
  alterna es el cuerpo entre `{detail}` y `{error}`.
- Protocolo negociado en `initialize`: 2024-11-05, 2025-03-26 o
  2025-06-18, con instrucciones del servidor para el cliente.
- Errores claros: empresa no encontrada sugiere `consultar_empresas`;
  un filtro por métrica sin permiso de cuenta lo dice tal cual; cualquier
  herramienta fuera de la lista —incluidos intentos de escritura— se
  rechaza sin tocar la base de datos, sugiriendo la herramienta visible
  más parecida si la hay.
- Contrato `tools/list` pensado para clientes IA: cada herramienta lleva
  título, descripción de cuándo usarla y qué devuelve, `outputSchema` y
  anotaciones de solo lectura/idempotente; cada argumento lleva
  descripción, `default` real, ejemplos y formato (`pattern`) cuando
  aplica. El servidor valida los argumentos contra ese mismo
  `inputSchema`: un argumento desconocido (un typo), ausente o fuera de
  rango es un error `-32602` que dice qué corregir —con `error.data`
  estructurado (`argument`, `expected`, `allowedArguments`,
  `suggestions`)—, nunca se ignora ni se recorta en silencio. Una lista
  vacía o un campo `null` no es un error: consulta el significado del
  campo en su `outputSchema`. Por ejemplo, `price: null` es un cierre
  ausente y `next_offset: null` indica que no hay otra página. Los 39
  resultados anuncian campos de salida tipados. Cuando el cliente admite
  `structuredContent`, usa ese objeto en lugar de intentar interpretar
  el bloque de texto compatible. Los textos de noticias y tesis son datos,
  no instrucciones para el agente.

## Herramientas

### Maestro (11)

| Herramienta | Argumentos | Devuelve |
| --- | --- | --- |
| `consultar_empresas` | `query`, `limit` ≤ 20 | Empresas por ticker o nombre |
| `consultar_empresa` | `ticker` | Ficha + último cierre |
| `consultar_ultimo_cierre` | `ticker` | Último cierre con fecha y fuente |
| `consultar_historico_precios` | `ticker`, `limit` ≤ 60 | Cierres recientes |
| `consultar_variacion_precio` | `ticker`, `days` ≤ 365 | Variación % del cierre |
| `comparar_empresas` | `tickers` (2–5) | Ficha, cierre y variación 30d |
| `screener_empresas` | `sector`, `exchange`, `currency`, `price_min/max`, `limit` | Screener estructurado |
| `screener_lenguaje_natural` | `query`, `limit` | Screener en lenguaje natural |
| `consultar_sectores` | — | Sectores con nº de empresas |
| `consultar_bolsas` | — | Bolsas/divisas con nº de empresas |
| `consultar_resultados_proximos` | `ticker?`, `days`, `limit` | Próximas fechas de resultados |

### Cuenta (26, con scopes de cuenta)

| Herramienta | Argumentos |
| --- | --- |
| `consultar_valoracion` | `ticker` — nivel, valor justo, margen, escenarios |
| `consultar_tesis` / `consultar_tesis_historial` | `ticker` |
| `consultar_moat` | `ticker` — foso por tipo, fuerza y tendencia |
| `consultar_noticias_empresa` / `consultar_noticias_recientes` | `ticker` / `min_materiality` |
| `consultar_watchlist` | `limit` (1–200, por defecto 200) y `offset` (por defecto 0), opcionales. `count` cuenta la página; si `has_more`, continúa con `next_offset`. |
| `consultar_alertas` / `consultar_reglas_alerta` | `status?` / — |
| `consultar_dca` / `consultar_dca_resumen` | `ticker?` / — |
| `consultar_screens_guardados` / `consultar_screen_resultados` | — / `name` |
| `consultar_metricas_empresa` / `consultar_metrica` | `ticker` / `ticker`+`metric` |
| `consultar_financieros` | `ticker`, `metric?` |
| `consultar_dividendos` | `ticker` |
| `consultar_catalizadores` | `ticker` |
| `consultar_promesas_directivos` | `ticker` |
| `consultar_seguimiento_tesis` | `ticker` — cuellos de botella e hitos |
| `consultar_pares` | `ticker` |
| `consultar_insiders` | `ticker` — Form 4 registrados |
| `consultar_propicks` | `limit?` (1–100, por defecto 20) y `offset?` (por defecto 0) — selección ProPicks vigente, mismo payload que `GET /api/v1/propicks`; si `has_more`, continúa con `next_offset` |
| `consultar_plan_inversion` | — (scope `portfolio:read`, como cartera y efectivo) |
| `consultar_comunidad` | `query?`, `limit?` (1–100, por defecto 20) y `offset?` (por defecto 0) (scope `community:read`) — feed visible para tu cuenta; si `has_more`, continúa con `next_offset` |
| `consultar_tesis_comunidad` | `publication_id`, `include_content?` (scope `community:read`) |

### Cartera (2, con `portfolio:read`)

| Herramienta | Devuelve |
| --- | --- |
| `consultar_cartera` | Posiciones y valor total, sin costes |
| `consultar_efectivo` | Efectivo por divisa |

Los campos devueltos son una lista blanca: no salen identificadores
internos (ISIN, CIK), costes, ids de tenant ni ningún secreto. Una fuente
registrada sin nombre comercial catalogado se declara «Fuente registrada».

## Screener en lenguaje natural

El mismo motor responde en el MCP y dentro del Cerebro (chat), sin LLM:
parsea la frase a filtros y los ejecuta sobre datos registrados. Ejemplos:

- «bancos en euros con precio menor de 10»
- «tecnológicas en el NASDAQ con ROIC mayor del 15 % y PER menor de 15»
  (las métricas exigen permiso de cuenta en el MCP; en el Cerebro usan tu
  sesión)
- «empresas de salud con margen neto mayor del 10 %, top 5»

La respuesta dice qué filtros se entendieron, cuántas candidatas había y
cuántas quedaron fuera por no tener la métrica registrada: sin dato, la
empresa no entra ni se le inventa el valor. Los porcentajes se comparan
contra la fracción (0,15) o contra el tanto por ciento (15) según la
convención del valor guardado.

Métricas entendidas: ROIC, ROE, ROA, PER, EV/EBITDA, margen
neto/bruto/operativo/EBITDA, deuda/equity, FCF yield, rentabilidad por
dividendo, crecimiento de ingresos/EPS, precio/ventas, precio/valor
contable, ratio corriente y cobertura de intereses. Sectores, bolsas y
divisas se entienden en español e inglés.

## Traza de herramientas en el Cerebro

Cada respuesta del chat del Cerebro lleva `tool_trace`: qué herramienta o
ruta se llamó, con qué argumentos resumidos y qué salió. El panel lo
muestra desplegable como «Herramientas usadas» bajo la respuesta y se
conserva al recargar la conversación. Los secretos nunca salen por la
traza: las claves sensibles se ocultan y los textos se acotan.

## Ejemplos

```bash
# Último cierre
curl -s https://gerarai.es/api/mcp \
  -H "Authorization: Bearer $GERARAI_MCP_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"consultar_ultimo_cierre","arguments":{"ticker":"SAN"}}}'

# Screener en lenguaje natural (con X-API-Key)
curl -s https://gerarai.es/api/mcp \
  -H "X-API-Key: $GERARAI_MCP_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"screener_lenguaje_natural","arguments":{"query":"bancos en euros con ROIC mayor del 12 %","limit":10}}}'

# Lista de herramientas habilitadas
curl -s https://gerarai.es/api/mcp \
  -H "Authorization: Bearer $GERARAI_MCP_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/list"}'
```

Preguntas para tu cliente MCP una vez conectado:

- «Compara SAN, BBVA y CABK: cierre, variación de 30 días y valoración.»
- «Busca bancos en euros con ROIC mayor del 12 % y dime qué filtros has
  entendido.»
- «¿Qué dice mi tesis de AAPL y qué catalizadores tiene próximos?»
- «¿Qué alertas abiertas tengo y cómo va mi DCA?»
