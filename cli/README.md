# GerarAI CLI

Cliente de terminal de [GerarAI](https://gerarai.es): cartera, watchlist,
valoración, tesis, comunidad, ProPicks, foso (moat), noticias, screener y alertas sin abrir el
navegador. Node ≥ 20, **cero dependencias**.

## Instalación

Desde el repositorio (hoy):

```bash
git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI
npm install -g ./cli        # deja el comando `gerarai` en tu PATH
# o sin instalar global:
npx --package ./cli gerarai doctor
```

Publicación en npm: el paquete está listo (`publishConfig.access=public`,
versión 0.3.0) pero el scope `@gerarai` aún no existe en npm y publicarlo
exige la cuenta npm del propietario; hasta entonces, instalación desde el
repo como arriba. Cuando se publique será `npm install -g @gerarai/cli` /
`npx @gerarai/cli …`.

## Primeros pasos

```bash
gerarai doctor                          # salud del servidor y de tu clave/sesión
gerarai key set                         # pide la clave oculta (Ajustes → Conexiones → API pública)
gerarai whoami                          # clave y scopes (o sesión)
gerarai portfolio
gerarai watchlist --limit 10
gerarai valuation NVDA MSFT
gerarai compare NVDA MSFT GOOGL
gerarai company NVDA
gerarai thesis NVDA --out tesis-nvda.md
gerarai news NVDA --days 7
gerarai moat NVDA
gerarai screener --sector Technology --limit 10
gerarai screens                         # tus screeners guardados
gerarai screen 1 --limit 20             # resultados del screener 1
gerarai propicks --limit 10             # selección ProPicks vigente
gerarai alerts
gerarai community nvidia --limit 10     # feed de tesis (clave con community:read)
gerarai search nvidia
```

Toda salida admite `--json` para scripts y agentes (`gerarai valuation NVDA --json | jq`; también
vale `gerarai --json valuation NVDA`), incluidos `key set|clear`, `config set`, `--version` y la
ayuda. `gerarai help <comando>` (o `gerarai <comando> --help`) da la ayuda de un comando;
`gerarai --json --help` la da como objeto con comandos, opciones y códigos de salida, para
descubrir la superficie sin parsear texto. `-h`/`-v` equivalen a `--help`/`--version` y `--`
marca el fin de las opciones.

Códigos de salida: `0` éxito · `1` error de ejecución (red, HTTP, autenticación, configuración)
o resultado parcial · `2` error de uso. Es de uso (2) todo lo que se corrige cambiando los
argumentos: comando u opción desconocidos, opción sin valor o que no aplica a ese comando
(`--csv` en `portfolio`), argumentos de más (`company NVDA MSFT`), ticker o id inválidos,
`--limit`/`--days`/`--timeout` fuera de rango, más de 20 tickers en `valuation`/`compare`
(cada uno es una petición contra el límite de tu clave) y `--csv` junto a `--json`.
Nada de eso se ignora en silencio. Un resultado parcial conserva lo que sí salió y sale con
`1`: valoración con algún ticker en error o sin datos en `valuation`/`compare`/`company`, y
`doctor` con algún chequeo en error. Si `search` sin clave no puede consultar ni populares ni
cartera/watchlist, es error (`search_unavailable`, salida 1), no una lista vacía con salida 0.

### Errores para agentes y scripts

Con `--json`, si el comando falla antes de producir datos, stdout contiene
un objeto, por ejemplo:

```json
{
  "error": {
    "code": "rate_limited",
    "http_status": 429,
    "message": "Demasiadas peticiones (429) en /api/v1/portfolio",
    "hint": "Espera un minuto y reintenta."
  }
}
```

El texto humano se mantiene en stderr. Usa el código de salida para saber
si falló (2 para errores de uso, 1 para errores de ejecución o parciales) y
`error.code` para decidir cómo responder; no analices el mensaje traducido.
`http_status` puede ser `null` si no hay estado HTTP; `hint` puede ser `null`.
Por ejemplo: `unauthenticated` (401), `forbidden` (403), `not_found` (404),
`rate_limited` (429), `server_error` (5xx), `timeout` o `connection_failed`.
No hay reintentos automáticos. `--json` y `--csv` son incompatibles.

Si la salida ya contiene resultados (incluidas las valoraciones por lote y
las secciones de `company`), el formato se conserva: los bloques fallidos
mantienen su texto `error` y añaden `error_details` con los mismos cuatro
campos. Una respuesta parcial puede contener datos útiles: examina cada
bloque antes de descartar el resultado o volver a solicitar todo el lote.

## Autenticación: API key (recomendada) o sesión

Crea una clave en la web, en **Ajustes → Conexiones → API pública** (se
enseña una sola vez; en el servidor solo vive su hash). Elige los scopes que
necesites: `research:read`, `valuation:read`, `thesis:read`,
`watchlist:read`, `screener:read` y, solo si los quieres, `community:read`
(comunidad) y `portfolio:read` (cartera). Guárdala con `gerarai key set` (la pide oculta, sin dejarla en el historial; o la variable
`GERARAI_API_KEY`): los comandos compatibles usan la API pública v1
(`/api/v1/*`, solo lectura, límite por clave). `gerarai whoami` comprueba
la clave y muestra sus permisos, no el secreto. Revocarla en Ajustes la apaga
al instante.

Sin clave, `gerarai login` usa el inicio de sesión correo/contraseña de la
web (better-auth) y guarda la cookie de sesión en
`~/.config/gerarai/config.json` con permisos `0600`. La contraseña nunca se
guarda. Cuentas con verificación en dos pasos aún no están soportadas en el
CLI.

## Configuración

Fichero: `$XDG_CONFIG_HOME/gerarai/config.json` o
`~/.config/gerarai/config.json` (permisos `0600`).

| Variable de entorno       | Qué hace                                              |
| ------------------------- | ----------------------------------------------------- |
| `GERARAI_BASE_URL`        | URL base (defecto `https://gerarai.es`)               |
| `GERARAI_API_KEY`         | API key (manda sobre el fichero)                      |
| `GERARAI_SESSION_COOKIE`  | Cookie de sesión (CI/scripts; trátala como secreto)   |
| `GERARAI_CONFIG`          | Ruta alternativa del fichero de configuración         |
| `GERARAI_PASSWORD`        | Contraseña para `login` no interactivo (evítala: queda en el historial/entorno) |

Opciones globales: `--json`, `--base-url <url>`, `--timeout <segundos>`,
`--help`, `--version`.

## Comandos y endpoints

La clave solo se envía a rutas de la API pública v1 y la cookie solo a
rutas web. `news`, `moat`, `screener` y `alerts` siguen usando rutas web.
`screen` y `screens` requieren una clave con `screener:read`. El CLI no
sigue redirecciones. La URL base debe ser el origen final HTTPS de confianza
sin ruta ni parámetros. HTTP solo se admite en localhost para desarrollo.
Las credenciales guardadas quedan asociadas al origen donde se guardaron.
Cambiar la URL base no las transfiere. Los ajustes antiguos sin un origen
registrado para la clave o la cookie no se usan: vuelve a guardar la clave o
inicia sesión en el origen de confianza. Si quedó una URL base incompatible,
usa `gerarai config set base-url <url>` para corregirla sin conexiones, o
`--base-url <url>` para una sola ejecución. Corregir la URL no activa ni
reasigna las credenciales antiguas. Las variables `GERARAI_API_KEY` y
`GERARAI_SESSION_COOKIE` se aplican por decisión tuya a la URL base efectiva;
úsalas solo con un destino de confianza y no reutilices credenciales reales
contra servicios de desarrollo.

| Comando | Endpoint |
| ------- | -------- |
| `doctor` | Siempre `GET /api/health` y `GET /api/backend-status`. Comprueba `GET /api/v1/me` si hay clave y `GET /api/auth/get-session` si hay cookie. |
| `login` / `logout` | `POST /api/auth/sign-in/email`, `POST /api/auth/sign-out` |
| `whoami` | Con clave `GET /api/v1/me`; sin clave `GET /api/auth/get-session` |
| `search` | Con clave `GET /api/v1/companies?query=…&limit=…&offset=…`; sin clave, populares + cartera + watchlist |
| `company` | Con clave `GET /api/v1/companies/<ticker>` + `/valuation`; sin clave, cotización extendida + resúmenes |
| `valuation` / `compare` | Con clave `GET /api/v1/companies/<ticker>/valuation`; sin clave, `GET /api/valuation-summaries?symbols=…` |
| `thesis` | Con clave `GET /api/v1/companies/<ticker>/thesis?include_markdown=true`; sin clave, `GET /api/thesis-memo/<ticker>` |
| `moat` / `screener` | `GET /api/moat/ranking` (`sector`, `min_confidence`, `format=csv`) |
| `news` | `GET /api/companies/<ticker>/novedades?days=…` |
| `screens` / `screen <id>` | `GET /api/v1/screener/screens` y `GET /api/v1/screener/screens/<id>/matches?limit=…&offset=…` (clave con `screener:read`) |
| `watchlist` | Con clave `GET /api/v1/watchlist?limit=…&offset=…` (avisa si `has_more`); sin clave, vista previa `GET /api/home/watchlist?limit=…` (máx. 24) |
| `propicks` | `GET /api/v1/propicks?limit=…&offset=…` (clave con `research:read`; avisa si `has_more`) |
| `community [texto]` / `community-thesis <id> [--content]` | `GET /api/v1/community/theses?limit=…&offset=…` (avisa si `has_more`) y `…/theses/<id>` (clave con `community:read`) |
| `portfolio` | Con clave `GET /api/v1/portfolio` (scope `portfolio:read`); sin clave, `GET /api/home/portfolio` |
| `alerts` | `GET /api/alerts/overview` |

Ante un 401, revisa la clave en v1 o la sesión en las rutas web. Ante un 404,
revisa el ticker o si hay tesis publicada. Ante un 429, espera antes de
reintentar; ante un 5xx, usa `gerarai doctor`.

`gerarai thesis NVDA --json` conserva `ticker` y `markdown` y añade
`text_source`: `thesis_markdown` (texto completo devuelto por la API),
`executive_summary` (solo el resumen, si no hay Markdown) o `session_memo`
(memo de la sesión web). `thesis` contiene los metadatos de la API v1
(versión, fecha, fuente, puntuaciones y escenarios) sin repetir Markdown,
o `null` cuando el endpoint web solo devuelve texto. No interpretes el
resumen como la tesis completa. La salida humana y el formato de
`--out` no cambian.

## Desarrollo

```bash
cd cli
npm test        # node --test, sin red (fetch falso)
node bin/gerarai.mjs doctor
```

Estructura: `bin/gerarai.mjs` (entrada), `src/main.mjs` (parseo/ayuda),
`src/commands.mjs`, `src/client.mjs` (HTTP y errores), `src/config.mjs`,
`src/format.mjs` (tabla/JSON), `test/`.

## Límites conocidos

- Publicación en npm pendiente de la cuenta/scope del propietario (ver
  Instalación); desde el repo funciona igual.
- `screener` parte del ranking de fosos (sector/confianza en servidor;
  orden y `--min-score` en local). Tus screeners guardados y sus resultados
  van por `screens` / `screen <id>` con API key.
- `news`, `moat` y `alerts` siguen por rutas de sesión: la API v1 aún no
  tiene esos bloques.
- Login con verificación en dos pasos no soportado aún.

Esto es investigación, no asesoramiento financiero.
