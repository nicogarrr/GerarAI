# API pública de GerarAI (v1)

API de **solo lectura** para leer tus datos de GerarAI desde scripts, hojas
de cálculo o un LLM. Página para usuarios: <https://gerarai.es/developers>.
Contrato para importar: `GET https://gerarai.es/api/v1/openapi.json?format=raw`
(sin clave). La misma ruta sin `format=raw` conserva el envoltorio `{data, meta}`.
Cada operación declara su esquema de respuesta 200 tipado (con ejemplo),
los errores con su ejemplo y cabeceras, y `operationId` estable: un cliente
generado desde el documento no recibe ya un `{data, meta}` sin campos.
Discovery del servidor MCP: `GET https://gerarai.es/.well-known/mcp.json`
(metadatos públicos, sin clave ni datos). Catálogo de APIs (RFC 9727):
`GET https://gerarai.es/.well-known/api-catalog` (linkset
`application/linkset+json` con la descripción OpenAPI, el discovery MCP y
la documentación; también anunciado con cabecera `Link` en `/`, `/en` y
`/developers`). Contexto completo para LLM en un solo fichero:
<https://gerarai.es/llms-full.txt> (índice corto:
<https://gerarai.es/llms.txt>).

La API interna Next.js ↔ FastAPI (HMAC) es otra cosa: ver `docs/api.md`.
Esta v1 no expone ningún endpoint interno tal cual; cada bloque tiene su
payload propio, acotado al dueño de la clave.

## Claves

- Se crean en **Ajustes → Conexiones → API pública** (máximo 10 activas).
- Formato `gerar_live_<prefijo>.<secreto>`. El secreto se enseña **una sola
  vez**; en base de datos solo vive su SHA-256 y el prefijo público.
- **Scopes** por bloque: `research:read`, `valuation:read`, `thesis:read`,
  `portfolio:read`, `watchlist:read`, `screener:read`, `community:read`.
  Por defecto se conceden todos menos `portfolio:read` y `community:read`
  (cartera y comunidad se piden a propósito).
- Caducidad opcional (1–3650 días) y revocación inmediata desde Ajustes.
  Una clave revocada o caducada responde `401 unauthorized`, igual que una
  clave inventada.
- Cada clave solo ve los datos de su cuenta. No existe parámetro para pedir
  datos de otro usuario; un screener o una tesis de otra cuenta es `404`.

## Autenticación y límites

```bash
export GERARAI_API_KEY="gerar_live_…"
curl -H "Authorization: Bearer $GERARAI_API_KEY" \
  "https://gerarai.es/api/v1/companies/MSFT/valuation"
# también: -H "X-API-Key: $GERARAI_API_KEY"
```

- Límite por clave: 60 peticiones/minuto por defecto (configurable al
  crearla, máximo 120). Límite por IP: 300/minuto (60/minuto para el
  OpenAPI sin clave). Ventana deslizante en Redis; en producción, si Redis
  cae, la API responde `503 rate_limit_unavailable` antes que servir sin
  límite.
- **Sin CORS, a propósito**: no se sirve `Access-Control-Allow-Origin`.
  Es una API servidor-a-servidor; llama desde tu backend o tu script y
  nunca pongas la clave en código de navegador. La cookie de sesión de
  la web no autentica esta API: solo vale la clave (Bearer o `X-API-Key`,
  dos formas de mandar el mismo secreto, no dos secretos).
- **Sin sandbox anónimo**: el OpenAPI, `/developers` y el discovery MCP
  son públicos para que puedas generar tu cliente y ver ejemplos, pero
  los datos exigen tu clave; no hay clave de demostración compartida.
- `X-Request-Id` identifica la respuesta. Las cabeceras `X-RateLimit-Limit`,
  `X-RateLimit-Remaining` y `X-RateLimit-Reset` reflejan el último límite
  medido en esa petición (IP o clave), también en los errores que pasan
  por el contador. No las llevan los rechazos del relay previos al
  contador (raíz `GET /api/v1` 404, 405 por método, 400 `invalid_path`,
  502 si el motor no responde): ahí no se ha medido ninguna cuota y no se
  inventa una. Al superar el límite: `429` con `Retry-After`; reintentar
  durante el 429 no extiende la ventana.

## Respuestas y errores

Éxito: `{ "data": {…}, "meta": { "request_id": "…" } }` salvo el
documento OpenAPI con `format=raw`, que conserva el ID en `X-Request-Id`.
Error: `{ "error": { "code": "…", "message": "…", "request_id": "…" } }`
con códigos estables: `unauthorized` (401), `forbidden_scope` (403),
`not_found` (404), `method_not_allowed` (405, la v1 es solo GET),
`invalid_path` (400, segmento `.`/`..` en la ruta),
`key_limit_reached` (409 al crear claves), `validation_error` (422),
`rate_limited` (429), `internal_error` (500), `engine_unavailable` (502/503)
o `rate_limit_unavailable` (503). Si falla el contador de OpenAPI, no hay cabeceras de cuota ni `Retry-After`; se conserva `X-Request-Id`. Si recibes `Retry-After`, espera los segundos
indicados antes de reintentar.

## Endpoints

| Endpoint | Scope | Qué devuelve |
|---|---|---|
| `GET /api/v1/openapi.json?format=raw` | — | Este contrato en OpenAPI 3.1, listo para importar |
| `GET /api/v1/me` | cualquiera | Nombre, scopes y límite de tu clave |
| `GET /api/v1/companies?query=&sector=&limit=50&offset=0` | `research:read` | Empresas del universo (ticker, nombre, bolsa, divisa, sector…) |
| `GET /api/v1/companies/{ticker}` | `research:read` | Ficha básica de una empresa |
| `GET /api/v1/companies/{ticker}/valuation` | `valuation:read` | Escenarios de tu tesis publicada y salidas del modelo |
| `GET /api/v1/companies/{ticker}/thesis?include_markdown=false` | `thesis:read` | Tu última tesis publicada: resumen, hipótesis, catalizadores, invalidación, probabilidades y notas |
| `GET /api/v1/portfolio` | `portfolio:read` | Tu cartera: posiciones y valor en EUR (sin totales parciales) |
| `GET /api/v1/propicks?limit=20&offset=0` | `research:read` | Selección ProPicks vigente: run (fecha, universo, aptas) y picks por rank con score/métricas; `shared: true` si es la selección pública de otro workspace porque tu cuenta aún no tiene run utilizable; sin run, `run: null` y lista vacía |
| `GET /api/v1/watchlist?limit=500&offset=0` | `watchlist:read` | Tu watchlist ordenada por símbolo |
| `GET /api/v1/screener/screens` | `screener:read` | Tus screeners guardados y sus criterios |
| `GET /api/v1/screener/screens/{screen_id}/matches?limit=100&offset=0` | `screener:read` | Coincidencias activas por ticker; `total` cuenta todas, `returned` solo esta página. Si `has_more`, continúa con `next_offset` mientras no cambien las coincidencias. |
| `GET /api/v1/community/theses?query=&limit=50&offset=0` | `community:read` | Feed de tesis de la comunidad visible para tu cuenta: públicas/de pago y las tuyas, nunca privadas ajenas |
| `GET /api/v1/community/theses/{publication_id}?include_content=false` | `community:read` | Detalle y correcciones; con `include_content=true`, texto acotado a 20.000 caracteres solo si puedes leerla entera (`content_truncated` declara el corte) |

Cada payload lleva `source: "GerarAI"` y su `api_path` para citarlo.

Para interpretar las respuestas:

- **Valoración:** `current_price` es el precio guardado en la tesis; conserva
  su `price_as_of` y `price_currency`. No lo trates como precio en directo,
  ni uses `company_currency` para sustituir una moneda de valoración ausente.
  `thesis` o `model_outputs` pueden faltar. `expected_value` y las
  probabilidades son valores guardados, no recalculados ni renormalizados.
- **Tesis:** devuelve la última versión publicada de tu cuenta, no un borrador.
  El campo `markdown` se omite si no pides `include_markdown=true`.
- **Coincidencias de screener:** usa `matches_api_path` del screener
  y sigue `next_offset` solo si `has_more` es verdadero. Una lista
  vacía con 200 significa que no hay filas en esa página; 404 significa que
  ese screener no existe o no es accesible para esa clave. Los resultados
  son los guardados por el screener, no mediciones en directo.


La raíz `GET /api/v1` no es un endpoint de datos: responde `404 not_found`
con el error estándar (`code`, `message`, `request_id`), como el resto de
la v1. Un `offset` más allá del total devuelve una página vacía con
`has_more: false`, también con valores enormes.

En `companies`, `total` cuenta todas las coincidencias y `returned` solo
esta página. Si `has_more` es `true`, pasa `next_offset` como `offset`
para leer la siguiente; si no, `next_offset` es `null`.

En ProPicks y en el feed de comunidad, `total` cuenta todas las
coincidencias y `returned` solo esta página. Si `has_more` es `true`, pasa
`next_offset` como `offset` para leer la siguiente; si no, `next_offset` es
`null`. El orden de ProPicks es por rank; el del feed, por actualización
descendente (con búsqueda, primero el ticker exacto): si el feed cambia
entre peticiones, vuelve a empezar para evitar desplazamientos.

En la watchlist, `total` sigue siendo el número de filas **de la respuesta**.
`limit` admite de 1 a 500 y `offset` empieza en 0. Si `has_more` es `true`,
pasa `next_offset` como `offset` para leer la siguiente página. De lo contrario
`next_offset` es `null`. El orden es por símbolo; si la lista cambia entre
peticiones, vuelve a empezar para evitar desplazamientos entre páginas.

## Ejemplos

JavaScript:

```js
const response = await fetch("https://gerarai.es/api/v1/watchlist", {
  headers: { Authorization: `Bearer ${process.env.GERARAI_API_KEY}` },
});
const { data } = await response.json();
console.log(data.items);
```

Python:

```python
import os, requests

response = requests.get(
    "https://gerarai.es/api/v1/portfolio",
    headers={"Authorization": f"Bearer {os.environ['GERARAI_API_KEY']}"},
    timeout=15,
)
print(response.json()["data"]["posiciones"])
```

## Bloques en la ficha (API / Sheets / CSV / Copiar para LLM)

Cada bloque de datos de la ficha y la valoración lleva botones estilo ROIC:
**API** copia el curl del bloque contra esta v1, **Sheets** copia TSV para
pegar en Google Sheets/Excel, **CSV** descarga la tabla y **Copiar para
LLM** / **JSON** copian el bloque con su fuente, su fecha y su `api_path`.

Investigación, no asesoramiento financiero. Los datos pueden llevar
retraso según la fuente.
