# GerarAI CLI

Cliente de terminal de [GerarAI](https://gerarai.es): cartera, watchlist,
valoración, tesis, foso (moat), noticias, screener y alertas sin abrir el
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
versión 0.2.0) pero el scope `@gerarai` aún no existe en npm y publicarlo
exige la cuenta npm del propietario; hasta entonces, instalación desde el
repo como arriba. Cuando se publique será `npm install -g @gerarai/cli` /
`npx @gerarai/cli …`.

## Primeros pasos

```bash
gerarai doctor                          # salud del servidor y de tu clave/sesión
gerarai key set gerar_live_…            # clave de Ajustes → Conexiones → API pública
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
gerarai alerts
gerarai search nvidia
```

Toda salida admite `--json` para scripts (`gerarai valuation NVDA --json | jq`).

## Autenticación: API key (recomendada) o sesión

Crea una clave en la web, en **Ajustes → Conexiones → API pública** (se
enseña una sola vez; en el servidor solo vive su hash). Elige los scopes que
necesites: `research:read`, `valuation:read`, `thesis:read`,
`watchlist:read`, `screener:read` y, solo si quieres la cartera,
`portfolio:read`. Guárdala con `gerarai key set <clave>` (o la variable
`GERARAI_API_KEY`): con clave, los comandos de datos usan la API pública v1
(`/api/v1/*`, solo lectura, límite por clave) y `gerarai whoami` enseña la
clave y sus scopes. Revocarla en Ajustes la apaga al instante.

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

Con API key, el CLI habla con la API pública v1 de gerarai.es
(documentada en https://gerarai.es/developers); sin clave, con las rutas de
sesión de la web. No hay backend expuesto aparte.

| Comando | Endpoint |
| ------- | -------- |
| `doctor` | `GET /api/health`, `GET /api/backend-status`, `GET /api/v1/me` (con clave) / `GET /api/auth/get-session` |
| `login` / `logout` / `whoami` | `POST /api/auth/sign-in/email`, `POST /api/auth/sign-out`, `GET /api/auth/get-session` |
| `search` | Con clave `GET /api/v1/companies?query=…`; sin clave, populares + cartera + watchlist |
| `company` | Con clave `GET /api/v1/companies/<ticker>` + `/valuation`; sin clave, cotización extendida + resúmenes |
| `valuation` / `compare` | Con clave `GET /api/v1/companies/<ticker>/valuation`; sin clave, `GET /api/valuation-summaries?symbols=…` |
| `thesis` | Con clave `GET /api/v1/companies/<ticker>/thesis?include_markdown=true`; sin clave, `GET /api/thesis-memo/<ticker>` |
| `moat` / `screener` | `GET /api/moat/ranking` (`sector`, `min_confidence`, `format=csv`) |
| `news` | `GET /api/companies/<ticker>/novedades?days=…` |
| `screens` / `screen <id>` | `GET /api/v1/screener/screens` y `GET /api/v1/screener/screens/<id>/matches` (clave con `screener:read`) |
| `watchlist` | Con clave `GET /api/v1/watchlist`; sin clave, `GET /api/home/watchlist?limit=…` |
| `portfolio` | Con clave `GET /api/v1/portfolio` (scope `portfolio:read`); sin clave, `GET /api/home/portfolio` |
| `alerts` | `GET /api/alerts/overview` |

Los errores son claros y con siguiente paso: 401 → `gerarai login`, 404 →
revisa el ticker o si hay tesis publicada, 429 → espera, 5xx → `doctor`.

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
