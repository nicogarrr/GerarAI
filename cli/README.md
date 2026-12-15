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

Cuando se publique en npm será `npm install -g @gerarai/cli` /
`npx @gerarai/cli …` (aún no publicado).

## Primeros pasos

```bash
gerarai doctor                          # salud del servidor y de tu sesión
gerarai login --email tu@correo.es      # contraseña por terminal oculta
gerarai whoami
gerarai portfolio
gerarai watchlist --limit 10
gerarai valuation NVDA MSFT
gerarai compare NVDA MSFT GOOGL
gerarai company NVDA
gerarai thesis NVDA --out tesis-nvda.md
gerarai news NVDA --days 7
gerarai moat NVDA
gerarai screener --sector Technology --limit 10
gerarai alerts
gerarai search nvidia
```

Toda salida admite `--json` para scripts (`gerarai valuation NVDA --json | jq`).

## Autenticación: sesión hoy, API key preparada

GerarAI **aún no emite claves de API de usuario**. La autenticación real es
la sesión de tu cuenta: `gerarai login` usa el mismo inicio de sesión
correo/contraseña de la web (better-auth) y guarda la cookie de sesión en
`~/.config/gerarai/config.json` con permisos `0600`. La contraseña nunca se
guarda. Cuentas con verificación en dos pasos aún no están soportadas en el
CLI.

`gerarai key set <clave>` guarda una API key y la envía como
`Authorization: Bearer` + `X-API-Key` en cada petición, lista para cuando
exista la API pública con claves; el servidor actual la ignora, así que hoy
no sustituye al login.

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

El CLI habla con la superficie HTTP pública de gerarai.es (las mismas rutas
que usa la web). No hay backend expuesto aparte.

| Comando | Endpoint |
| ------- | -------- |
| `doctor` | `GET /api/health`, `GET /api/backend-status`, `GET /api/auth/get-session` |
| `login` / `logout` / `whoami` | `POST /api/auth/sign-in/email`, `POST /api/auth/sign-out`, `GET /api/auth/get-session` |
| `search` | `GET /api/search/popular` + `GET /api/search/priority` (filtrado local; aún no hay búsqueda por texto pública) |
| `company` | `GET /api/companies/<ticker>/extended-quote` + `GET /api/valuation-summaries` |
| `valuation` / `compare` | `GET /api/valuation-summaries?symbols=…` |
| `thesis` | `GET /api/thesis-memo/<ticker>` (Markdown publicado) |
| `moat` / `screener` | `GET /api/moat/ranking` (`sector`, `min_confidence`, `format=csv`) |
| `news` | `GET /api/companies/<ticker>/novedades?days=…` |
| `watchlist` | `GET /api/home/watchlist?limit=…` |
| `portfolio` | `GET /api/home/portfolio` |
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

- Sin claves de API de usuario en el servidor todavía (ver arriba).
- `search` filtra populares/cartera/watchlist: falta endpoint público de
  búsqueda por texto.
- `screener` parte del ranking de fosos (sector/confianza en servidor;
  orden y `--min-score` en local): falta un screener general público.
- Login con verificación en dos pasos no soportado aún.

Esto es investigación, no asesoramiento financiero.
