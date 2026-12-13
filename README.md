# GerarAI

<p><img src="docs/images/gerarai-logo.png" alt="GerarAI" width="220" /></p>

**Investigación de inversión que mantiene juntos la evidencia de cada empresa, su valoración, las tesis versionadas y las decisiones de cartera.**

[![CI](https://github.com/nicogarrr/GerarAI/actions/workflows/ci.yml/badge.svg)](https://github.com/nicogarrr/GerarAI/actions/workflows/ci.yml)
[![Coverage](https://github.com/nicogarrr/GerarAI/actions/workflows/coverage.yml/badge.svg)](https://github.com/nicogarrr/GerarAI/actions/workflows/coverage.yml)
[![CodeQL](https://github.com/nicogarrr/GerarAI/actions/workflows/codeql.yml/badge.svg)](https://github.com/nicogarrr/GerarAI/actions/workflows/codeql.yml)
[![License: AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)
[![Live app](https://img.shields.io/badge/live-gerarai.duckdns.org-green)](https://gerarai.duckdns.org)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-black?logo=next.js)](package.json)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](data-engine/pyproject.toml)

> **Estado:** v0.7.0 en producción en [gerarai.duckdns.org](https://gerarai.duckdns.org) (acceso por solicitud), auditoría interna **A29: 0,854** sobre lo desplegado y verificado (producción `main-c971f7f2`, readiness 7/7). Interfaz en español (es-ES) con inglés (en) a la par en claves de traducción; código y APIs en inglés.
> Última actualización de este documento: 13 de diciembre de 2026.
> **No es asesoramiento financiero.** Ver [aviso legal](#aviso-legal).
> English summary: [README.en.md](README.en.md).

## Un vistazo

<p><img src="docs/images/readme/hero.jpg" alt="GerarAI: resumen de cartera en escritorio y móvil, con datos de ejemplo" width="100%" /></p>

**Tu cartera, tus tesis y tu borrador fiscal español en un solo sitio.** Capturas reales de la interfaz con una cartera inventada de ejemplo.

<p><img src="docs/images/readme/demo.gif" alt="Recorrido por GerarAI: resumen de cartera, posiciones, informe fiscal y seguimiento" width="100%" /></p>

<table>
  <tr>
    <td width="33%"><img src="docs/images/readme/cartera-posiciones.jpg" alt="Posiciones de cartera con coste medio, valor y plusvalía latente" /></td>
    <td width="33%"><img src="docs/images/readme/impuestos-irpf.jpg" alt="Borrador de informe IRPF con FIFO y regla de los dos meses" /></td>
    <td width="33%"><img src="docs/images/readme/watchlist.jpg" alt="Lista de seguimiento con señales y análisis por valor" /></td>
  </tr>
  <tr>
    <td><b>Cartera</b><br/>Posiciones con coste medio, valor y plusvalía en euros.</td>
    <td><b>Fiscalidad (IRPF)</b><br/>Borrador de plusvalías y dividendos con FIFO y regla de los dos meses.</td>
    <td><b>Seguimiento</b><br/>Los valores que sigues, con su análisis y señales.</td>
  </tr>
</table>

<sub>Capturas reales de una ejecución local con la cuenta de pruebas E2E y datos inventados (Northwind, Contoso, Fabrikam, Acme, Litware). Sin datos reales de usuarios.</sub>

## Qué es y para quién

GerarAI es la memoria de un inversor a largo plazo. No es otro terminal de mercado ni una fábrica de DCF: es donde viven las razones por las que tienes o sigues cada empresa, junto a la evidencia que sostiene la tesis, la que la contradice y cómo cambia todo eso con el tiempo.

Está pensado para el inversor particular en España que quiere responder, con cifras probadas, a tres preguntas: qué tengo y cuánto vale, por qué lo tengo y qué tendría que pasar para cambiar de opinión, y qué me toca declarar.

Tres principios gobiernan el código:

- **Nada inventado.** Cada cifra lleva su procedencia (`OFICIAL`, `INFERIDO`, `SIN_DATOS`). Si un proveedor falta o falla, la cobertura se muestra como no disponible en vez de rellenarse. Un aviso cerrado no reaparece con la misma evidencia: solo con evidencia nueva.
- **Números deterministas, prosa generativa.** Valoración, señales y fiscalidad se calculan en código con traza de cálculo. El texto de un LLM nunca sustituye a la cifra ni a su fuente.
- **Una sola cifra.** Inicio y Cartera leen la misma cartera con el mismo ámbito rotulado; la ficha y la valoración usan el mismo dato para la misma métrica. Si dos pantallas discrepan, es un bug, no una interpretación.

El razonamiento completo de producto está en [docs/PRODUCT_VISION.md](docs/PRODUCT_VISION.md).

## Estado actual (13 de diciembre de 2026)

La nota es una auditoría interna con rúbrica fija (datos 25 %, Cerebro 20 %, UX 15 %, motor 15 %, rendimiento 10 %, fiabilidad 10 %, código 5 %) y solo puntúa lo **desplegado y verificado**: fusionar una PR no sube la nota hasta que está en producción y medida.

| Área | A29 |
| --- | ---: |
| Datos | 0,875 |
| Cerebro | 0,80 |
| UX | 0,915 |
| Motor | 0,83 |
| Rendimiento | 0,855 |
| Fiabilidad | 0,845 |
| Código | 0,86 |
| **Total** | **0,854** |

**Desplegado y verificado en producción** (`main-c971f7f2`): menú único sin navegación superior duplicada; textos explicativos tras la viñeta (i) en todas las pestañas en vez de ruido permanente; duplicados eliminados con guards de regresión; Insider en una sola vista (señales y filings unificados, compras recientes de Cisneros en ASTS de 2026 incluidas y valor de Vodafone corregido); Recomendaciones sin error ni texto interno visible y más rápida (lote 4,12 s → 1,70 s); Vídeos, Canales y la pestaña Fuentes retiradas con redirección (las fuentes viven en la ficha de cada acción); margen y contenedor consistentes en toda la app; aviso del Cerebro una sola vez y en lenguaje claro.

**Fusionado en `main` (`c9c9267d`) y aún sin desplegar**, declarado como tal y sin puntuar: deadline del Cerebro, mejoras UX/i18n/iconos, rendimiento de Insider/ProPicks/seguimiento, retención de imágenes, cifra única de cartera en todas las pantallas y duplicado de Estrés fuera. El despliegue espera un check humano de Tailscale para acceder a la VM y verificar disco y backups; producción sigue sana mientras tanto.

**Techo honesto:** el Cerebro está sin cuota del proveedor LLM hasta el **lunes 14 de diciembre a las 01:00 CET** (respaldo limitado declarado, sin fingir respuestas) y falta verificación con sesión en navegador real de varias pantallas. Sin eso no hay 1,0 que valga, y no se infla.

## Funcionalidades

### Cartera que cuadra

- Posiciones, efectivo y deuda de margen con ámbito rotulado y cuadre al céntimo entre Inicio y Cartera; XIRR, concentración, riesgo y escenarios de estrés (What-If de tipos, divisa y concentración con atribución por posición que suma).
- **Importación con conciliación previa**: extractos de bróker (Interactive Brokers Flex y banca española, entre otros) se previsualizan y concilian contra el extracto antes de confirmar; la confirmación es atómica y reimportar lo mismo no duplica.
- **Importación por captura**: una captura de tu bróker se extrae con visión (con tu propia clave, BYOK) o con OCR local si no hay clave, se coteja por intervalos de redondeo y se confirma en una vista previa editable que distingue lo leído de lo inferido. La imagen no se conserva salvo petición expresa.
- Exportación a Excel (hojas que cuadran al céntimo, con fórmulas y protección anti formula-injection), CSV y JSON.

### Tesis vivas, narrativas y con evidencia

- **Tesis versionadas** con auditoría de afirmaciones enlazadas a evidencia a favor y en contra, reglas de invalidación medibles y publicación manual con puerta de calidad: sin bloques núcleo (introducción de la empresa, historia, directivos y gobierno, finanzas, valoración, riesgos, fuentes) el informe sale rotulado como borrador incompleto, nunca como profesional.
- **Estilo narrativo**: la tesis se cuenta como texto cohesionado que explica la lógica de la empresa —qué hace, cómo gana dinero, qué tiene que salir bien y qué puede romperlo— con las cifras dentro del argumento y las noticias relevantes integradas en el relato, para que quien no conoce la empresa lo entienda todo sin salir del documento. PDF completo con índice, gráficos, grupo de expertos y bibliografía enlazada con cita exacta.
- **Cuellos de botella e hitos por tesis** (producción, lanzamiento, permisos, capacidad, clientes, financiación): todo lo que entra —noticias, filings, hechos relevantes— se contrasta contra la versión publicada y avisa solo con evidencia nueva, con la cita exacta y la decisión a tomar. Tú decides; no vigilas.
- **Sello Lean 4** (tras flag, apagado por defecto): la aritmética y la lógica de la tesis se formalizan y compilan; el sello dice «aritmética y lógica verificadas, supuestos a la vista», nunca «tesis verdadera». Incluye puerta de publicación opcional y supuestos rivales de cada experto compilados aparte.

### Valoración y ficha de empresa

- Motores deterministas por tipo de empresa (DCF, SOTP, pre-ingresos, bancos, aseguradoras, REITs, holdings, materias primas) con traza de cálculo, escenarios bajista/base/alcista con supuestos y puente valor de empresa → capital con dilución.
- Ficha con veredicto y cifra primero, tu posición y peso, qué cambió, valoración con rango y supuestos, finanzas en lenguaje llano con glosario («qué significa» cada métrica) y fuentes como anexo plegado.
- Gráfico con eventos por día: tocar un punto abre «Qué pasó ese día» con cierre, variación y eventos con fuente y enlace.
- Foso (moat) con evidencia a favor y en contra, cobertura de evidencia declarada y «no evaluable» con motivo cuando no hay datos.
- Insiders (SEC Form 4 con detección de compras en grupo; CNMV para emisores españoles), cortos y participaciones significativas.

### Cerebro (copiloto con fuentes)

- Chat fundamentado en tu cartera, seguimiento, tesis, biblioteca de conocimiento y herramientas deterministas (Sharpe, griegas, ranking por margen de seguridad), con respuestas citadas, confianza calculada en el backend y abstención cuando no hay fuentes verificadas.
- **Grupo de expertos**: varios expertos analizan en paralelo y un juez conserva solo afirmaciones con cita; el veredicto persiste como borrador de tesis. Su ejecución real depende de la cuota del proveedor LLM configurado.
- Proveedor por defecto OpenCode Go, con tu propia clave (BYOK: Claude, OpenAI, Gemini, OpenRouter u OpenCode). Sin cuota o sin clave, el Cerebro lo declara y degrada a respaldo limitado o modo determinista; nunca finge una respuesta.
- Es investigación con el porqué, las fuentes, la confianza y los riesgos. **No es asesoramiento financiero.**

### Seguimiento, descubrimiento y alertas

- Lista de seguimiento con resumen de sobrevalorados/infravalorados según valor justo publicable, precio, variación, cierre anterior, etiquetas de datos reales (mínimo/máximo de 52 semanas, resultados próximos, peso en cartera) y accesos a Noticias, Detalles y Análisis.
- Screener sobre fundamentales almacenados, ProPicks con reglas previas, costes e índice comparable declarados (sin publicar comparaciones en moneda local contra un índice en dólares), calendarios de resultados, dividendos y macro.
- Alertas por precio, noticias, resultados y cambio de tesis, dentro de la app y fuera (email, push y Telegram cuando están configurados; apagados por defecto hasta que el operador los activa).
- Señales DCA por niveles deterministas sin look-ahead, con historial de aciertos por valor.

### Opciones y Public Deals (educación, tras flag)

- **Opciones**: recorrido interactivo call/put en lenguaje llano, laboratorio de payoff con pérdida máxima siempre visible, griegas como «qué te mueve el precio», estrategias (covered call, put protectora, collar, spreads, iron condor) con riesgo máximo en cada tarjeta y panel sobre tu posición real. Educación, nunca recomendación; las primas son hipotéticas declaradas mientras no haya licencia de display de la cadena.
- **Public Deals** (tras flag, apagado por defecto): operaciones de fusión en efectivo de EE. UU. desde EDGAR, explicadas para principiantes —cuánto ganas si cierra, qué debe pasar para que cierre y qué puede salir mal— con checklist de condiciones y riesgos con fuente. Sin licencia de display del precio no se muestra cotización ni spread en vivo.

### Fiscalidad española

- Motor fiscal fail-closed: FIFO entre brókeres, regla de los dos meses, dividendos con cambio oficial del BCE, doble imposición por convenio y borrador de Modelo 720.
- Informe en PDF para ti o tu gestor. Es un borrador de trabajo, no una declaración presentada; solo ve lo que has importado.

### Biblioteca de conocimiento (RAG)

- Documentos PDF/Markdown, doctrina de inversión y tesis publicadas indexados con búsqueda híbrida (Qdrant y modelos de embeddings locales, sin API de embeddings de pago).
- Lo nuevo no se indexa solo por arte de magia: cada productor declara sus consumidores y un registro con test falla si algo nace sin consumidor o lee de una vía muerta.

## El recorrido de investigación

1. Abre la ficha de una empresa y mira su cobertura de datos y fuentes.
2. Revisa la valoración determinista y su traza; el valor justo solo se publica si el modelo es publicable.
3. Lee la tesis narrativa: introducción, historia, directivos, situación actual con noticias, escenarios, riesgos e invalidación.
4. Decide y guarda la decisión con importe y peso; el sistema vigila los hitos y te avisa solo con evidencia nueva.
5. Importa tu extracto o captura, concilia y deja que cartera, tesis y fiscalidad lean la misma cifra.

**Alcance:** Interactive Brokers Flex es una vía de importación y conciliación, no una interfaz de órdenes. El paper trading es simulado, nunca órdenes reales. Los informes fiscales son borradores. La disponibilidad y el coste de cada proveedor dependen de tu configuración.

## Arquitectura

```mermaid
flowchart LR
    U([Navegador]) --> FE

    subgraph Frontend["Frontend (VM Oracle · docker-compose.frontend.yml)"]
        FE["Next.js 16<br/>App Router · server actions"]
    end

    FE -- "sesiones" --> MDB[(MongoDB<br/>Better Auth)]
    FE -- "HMAC /api/*" --> API

    subgraph Backend["Backend (Docker Compose)"]
        API["FastAPI data-engine"]
        WK["Workers Dramatiq<br/>+ scheduler"]
        PG[(PostgreSQL<br/>fuente de verdad)]
        RD[(Redis<br/>colas · caché)]
        QD[(Qdrant<br/>índice vectorial)]
        OS[(Garage / MinIO<br/>documentos originales)]
        API --> PG
        API --> RD
        API --> QD
        API --> OS
        RD --> WK
        WK --> PG
    end

    API --> DP["Datos de mercado y filings<br/>SEC EDGAR · CNMV · ESEF · Finnhub · Yahoo · FRED · BCE"]
    API --> LLM["Proveedores LLM<br/>OpenCode Go por defecto · BYOK"]
```

- **Frontend** (raíz del repo): Next.js 16, React 19, TypeScript, Tailwind CSS 4, Radix/shadcn, Recharts y Lightweight Charts. Autenticación con Better Auth y MongoDB. PWA instalable.
- **Backend** (`data-engine/`): FastAPI, SQLAlchemy 2 y Alembic sobre Python 3.12, workers Dramatiq y scheduler sobre Redis.
- **Almacenamiento**: PostgreSQL es la fuente de verdad; Qdrant es un índice semántico reconstruible; el almacenamiento de objetos guarda los documentos originales.
- **Frontera de confianza**: el frontend llama a la API con peticiones firmadas HMAC (ventana de 300 segundos; el tenant es el usuario autenticado).

Detalle: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Arranque rápido

### Requisitos

- Docker con Docker Compose v2
- Node.js 22 y npm, para el frontend fuera de Docker
- Python 3.12 y [uv](https://docs.astral.sh/uv/), para el backend fuera de Docker

### Opción A: todo con Docker

```bash
git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI
cp docker.env.example .env        # rellena las claves que necesites (ver Configuración)
docker compose up --build
```

En otra terminal, migraciones y taxonomía pública de empresas:

```bash
docker compose exec backend python -m alembic upgrade head
docker compose exec backend python -m app.seed
```

Abre <http://localhost:3000>. La semilla instala solo la taxonomía global; nunca crea carteras ni datos de usuario.

| Servicio | Puerto |
| --- | --- |
| Frontend (Next.js) | 3000 |
| Backend (FastAPI) | 8000 |
| MongoDB | 27017 |
| PostgreSQL | 5432 |
| Redis | 6379 |
| Qdrant | 6333 (6334 gRPC) |
| MinIO API / consola | 9002 / 9003 |

Todos los puertos se enlazan a `127.0.0.1` por defecto.

### Opción B: frontend y backend en local

Infraestructura con Docker:

```bash
cp docker.env.example .env
docker compose up -d mongodb postgres redis qdrant minio
```

Backend (lee `.env` de su directorio; `RESEARCH_AUTH_SECRET` idéntico en ambos):

```bash
cd data-engine
cp ../docker.env.example .env
uv sync --frozen --extra test --extra dev --no-install-project
source .venv/bin/activate
python -m alembic upgrade head
python -m app.seed
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Frontend, desde la raíz en otra terminal:

```bash
npm ci
npm run dev
```

Otras opciones: `.devcontainer/` para GitHub Codespaces y `arrancar_gerarai.bat` en Windows.

## Configuración

Todo se configura por variables de entorno. Plantillas: [`docker.env.example`](docker.env.example) (local/Docker) y [`.env.production.example`](.env.production.example) (producción). Nunca subas un `.env` real; genera secretos con `openssl rand -base64 32`.

Configuración mínima para un primer arranque local:

```env
MONGODB_URI=mongodb://root:<password>@127.0.0.1:27017/cavaai?authSource=admin
BETTER_AUTH_SECRET=<openssl rand -base64 32>
BETTER_AUTH_URL=http://localhost:3000
RESEARCH_AUTH_SECRET=<openssl rand -base64 32>
FMP_BACKEND_URL=http://127.0.0.1:8000
```

Con solo eso, la app funciona con fuentes locales (SEC EDGAR, Yahoo, Stooq) y el chat desactivado hasta configurar un proveedor LLM. Añade `FINNHUB_API_KEY` y la clave de tu proveedor para cotizaciones/noticias y Cerebro.

| Variable | Para qué | Obligatoria |
| --- | --- | --- |
| `MONGODB_URI`, `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL` | Sesiones (Better Auth) | Sí |
| `RESEARCH_AUTH_SECRET` | Secreto HMAC compartido frontend/backend (32+ caracteres) | Sí |
| `FMP_BACKEND_URL` | URL del data-engine (nombre histórico) | Sí |
| `APP_ENV`, `DATABASE_URL`, `CORS_ORIGINS` | Backend; producción valida en estricto y rechaza SQLite y `*` | Producción |
| `REDIS_URL`, `WORKERS_ENABLED` | Colas y workers | Producción |
| `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET` | Documentos originales | Producción |
| `SEC_USER_AGENT` | Identificación ante SEC EDGAR (política de acceso justo) | Recomendada |
| `LLM_ENABLED`, `LLM_PROVIDER`, `OPENCODE_GO_API_KEY` | Cerebro y proveedor LLM | Opcional |
| `FINNHUB_API_KEY`, `FMP_API_KEY`, `FRED_API_KEY`, … | Proveedores de datos opcionales | Opcional |
| `IBKR_FLEX_TOKEN`, `IBKR_FLEX_QUERY_ID` | Importación Interactive Brokers | Opcional |
| `TELEGRAM_*`, `SMTP_*` | Alertas fuera de la app (apagadas por defecto) | Opcional |
| `EXPERT_TEAM_ENABLED` | Grupo de expertos (apagado por defecto) | Opcional |
| `PUBLIC_DEALS_ENABLED` | Public Deals (apagado por defecto) | Opcional |

La lista completa está en los ficheros de ejemplo. Las funcionalidades nuevas nacen tras flag apagado; encenderlas es una decisión expresa del operador.

## Fuentes de datos

Cada integración tiene condiciones y límites propios; verifica los términos vigentes de cada proveedor antes de activarlo. Esta tabla no es una garantía de precio.

| Fuente | Uso | Acceso | Licencia |
| --- | --- | --- | --- |
| SEC EDGAR | XBRL, 10-K/10-Q/20-F, Form 4, 8-K, proxies | Gratis, sin clave | Datos públicos de EE. UU.; identifícate con `SEC_USER_AGENT` y respeta los límites. |
| CNMV | Hechos relevantes, participaciones, cortos (España) | Gratis | Documentos del emisor; uso según términos de la CNMV. |
| ESEF (filings.xbrl.org) | Financieros estructurados europeos | Gratis, sin clave | Los filings son de los emisores; revisa los términos. |
| Banco de España / Eurostat / INE | Macro española y europea | Gratis | Atribución; el euríbor tiene licencia propia (EMMI) y flag separado. |
| BCE | Tipos de cambio oficiales del euro | Gratis, sin clave | Reutilización libre con atribución. |
| FRED | Series macro | Clave gratuita | Términos de FRED; algunas series con copyright de terceros. |
| Finnhub | Cotizaciones, perfiles, noticias, calendarios | Nivel gratuito con clave | Términos y límites de su nivel gratuito. |
| Yahoo Finance | Índices, cotización de respaldo, fundamentales | Gratis, sin clave | Endpoints **no oficiales**, sin SLA, uso personal; se rotula «no oficial» en la app y se contrasta contra EDGAR cuando hay discrepancia. |
| Stooq | Precios históricos | Gratis, sin clave | Uso personal, sin SLA. |
| Damodaran Online | Prima de riesgo y entradas de WACC | Gratis | Conjuntos académicos públicos. |

## Tests y puertas de calidad

Las puertas son deterministas y fail-closed: ninguna depende de muestreo de un LLM y una cifra que no se puede medir es un fallo, no un aprobado. Definiciones y runners: [docs/QUALITY_GATES.md](docs/QUALITY_GATES.md) y [AGENTS.md](AGENTS.md).

Backend, desde `data-engine/`:

```bash
uv sync --frozen --extra test --extra dev --no-install-project
ruff check .
pyright                                   # 0 errores
APP_ENV=test pytest -q -p no:warnings
python scripts/run_valuation_evals.py     # también run_llm_evals.py, run_ingest_evals.py, run_rag_evals.py
```

Frontend, desde la raíz:

```bash
npm run lint
npm run typecheck
npm run test:unit                         # Vitest + Testing Library
npm run test:guards                       # guards de regresión de la interfaz
npm run test:e2e                          # Playwright
npm run generate:openapi                  # el cliente no puede derivar del backend
git diff --exit-code -- data-engine/openapi.json lib/research/openapi.generated.ts
```

CI además comprueba paridad de dependencias, una sola cabeza de Alembic con ida y vuelta de migraciones en Postgres, auditorías de cadena de suministro y E2E de API y navegador. Coverage, CodeQL, Gitleaks y SBOM van en workflows separados. Nota honesta: si Actions está bloqueado por facturación, los checks quedan pendientes —pendiente no es aprobado— y la puerta real son los tests locales.

## Despliegue

- **Producción actual**: una VM Oracle Cloud con frontend Next.js tras Caddy ([`docker-compose.frontend.yml`](docker-compose.frontend.yml)) y backend completo ([`docker-compose.prod.yml`](docker-compose.prod.yml): Caddy, PostgreSQL, Redis, Qdrant, Garage/MinIO, API, workers y scheduler) con health checks y reinicios automáticos. Runbooks en [docs/frontend-oracle.md](docs/frontend-oracle.md) y [docs/oracle-setup.md](docs/oracle-setup.md).
- Migraciones siempre explícitas (`alembic upgrade head`), con ensayo previo cuando tocan índices grandes.
- Los puertos de base de datos nunca se exponen en público; los secretos viven solo en el entorno de despliegue.
- Backups y simulacro de restauración: [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md). Rotación de claves: [docs/ROTACION_CLAVES.md](docs/ROTACION_CLAVES.md).
- `vercel.json` queda como vía de respaldo; `render.yaml` es experimental y no soportado.

## Estructura del proyecto

```text
.
├── app/            Páginas Next.js (App Router) y rutas API
├── components/     Componentes de interfaz
├── lib/            Server actions, cliente firmado de la API, lógica compartida
├── hooks/          Hooks de React
├── data-engine/    Backend FastAPI: rutas, servicios, valoración, workers, Alembic, tests, evals
├── e2e/            Especificaciones Playwright
├── tests/          Tests unitarios de frontend
├── scripts/        Guards, diagnósticos y herramientas
├── docs/           Arquitectura, runbooks, políticas y ADR
├── docker/, infra/ Contenedores e infraestructura
└── public/         Activos estáticos
```

## Estado y límites declarados

- **Cerebro sujeto a cuota**: sin cuota del proveedor LLM hasta el lunes 14 de diciembre de 2026 a las 01:00 CET; el panel lo declara una sola vez, ofrece respaldo limitado y no finge respuestas. La ejecución en vivo del grupo de expertos —cableado y encendido en producción— depende de esa cuota.
- **Lote fusionado sin desplegar**: `main` va por delante de producción (ver «Estado actual»); esas mejoras no se dan por vivas ni puntúan hasta desplegarlas y verificarlas. Disco, backups y contenedores de la VM quedan por re-verificar tras el check de Tailscale.
- **Flags apagados por defecto**: Public Deals, sello Lean, visión en importación por captura, alertas fuera de la app y varias fuentes nuevas nacen apagados; activarlos exige decisión del operador y, donde aplica, licencia de datos.
- **Licencias de datos**: Yahoo es no oficial y de uso personal; mostrar cotización o cadena de opciones en vivo a terceros exige licencia de display verificada. Sin ella se enseñan términos oficiales y primas citadas, no precios ejecutables.
- **Fiscalidad**: borrador sobre lo importado; no sustituye a tu gestor ni a la AEAT.
- **Cobertura**: fuerte en EE. UU. (SEC) y España (CNMV/BME); el resto de Europa vía ESEF es parcial.
- **Precios**: sin cobro activado. Antes de cobrar hacen falta, entre otras cosas, dictamen legal sobre el Cerebro con cartera (riesgo de asesoramiento MiFID) y licencia de datos de display.

## Roadmap

- Desplegar el lote fusionado en `main` tras el check de Tailscale, verificar disco/backups/readiness y re-auditar (A30) solo con lo desplegado.
- Cerebro en vivo al volver la cuota (lunes 14, 01:00 CET): pregunta real, veredicto de expertos persistido, datos/UX/móvil con sesión y evaluación de recuperación en producción.
- Tesis estándar narrativo para todas las empresas, con descubrimiento automático de geografía, filiales, joint ventures, acuerdos y últimas noticias.
- Una sola cifra en todas las superficies y guards de regresión en verde.
- Alertas fuera de la app activadas (Telegram, email, push) y dominio propio.
- Cobertura europea más amplia y app móvil instalable en tiendas.

Historial de versiones: [CHANGELOG.md](CHANGELOG.md).

## Contribuir

Lee [CONTRIBUTING.md](CONTRIBUTING.md): PRs pequeñas de un solo tema, CI verde y ningún secreto en los commits. Los agentes automatizados deben leer también [AGENTS.md](AGENTS.md).

## Seguridad

No abras issues públicos para vulnerabilidades. Repórtalas en privado como describe [SECURITY.md](SECURITY.md).

## Licencia

Copyright © 2025 Nicolás Iglesias García. Licencia [GNU Affero General Public License v3.0](LICENSE). Si ejecutas una versión modificada como servicio en red, la AGPL te obliga a ofrecer su código fuente a sus usuarios.

Las imágenes de `docs/images/readme/` se enmarcaron siguiendo [Stageshow](https://github.com/benjitaylor/skills/tree/main/stageshow) de Benji Taylor (MIT); no se incluye marca ni arte de terceros.

## Aviso legal

GerarAI es una herramienta personal de investigación. Nada de lo que muestra es asesoramiento financiero, de inversión, legal ni fiscal. Los datos de mercado pueden venir retrasados, incompletos o erróneos según el proveedor, y el texto generado por IA puede contener errores. Los informes fiscales son borradores que deben revisarse antes de declarar. Haz tu propia investigación y consulta a un profesional cualificado antes de decidir.
