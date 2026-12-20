# GerarAI

**¿Qué ha cambiado desde que decidí seguir esta empresa?** GerarAI reúne fuentes oficiales, valoración determinista, tesis versionadas y cartera reconciliada en un mismo espacio para inversores particulares —operen en intradía, a corto, medio o largo plazo—. El perfil de plazo solo ajusta valores por defecto (rango de gráfico, tipo de alerta, cadencia de revisión) y no oculta módulos. Los datos llegan con el retraso de cada fuente y licencia, con la hora visible en cada precio, sin fingir tiempo real.

**[Abrir GerarAI (`gerarai.es/inicio`)](https://gerarai.es/inicio)** · **[Portada (`gerarai.es`)](https://gerarai.es)** · **[Demo pública sin cuenta](https://gerarai.es/demo)** · **[Developers / API](https://gerarai.es/developers)** · **[Estado del servicio](https://gerarai.es/estado)** · **[English](README.en.md)**

> **Versión:** `v0.8.0` (20 de diciembre de 2026) · Beta con acceso aprobado manualmente, sin cobro durante la beta (no requiere tarjeta). La demo pública muestra una ficha de ejemplo de Microsoft (`MSFT`) con datos públicos de la SEC. La portada en inglés está en [gerarai.es/en](https://gerarai.es/en).

[Módulos](#módulos) · [Novedades en v0.8.0](#novedades-en-v080) · [Qué incluye hoy](#qué-incluye-hoy) · [API, MCP y CLI](#api-pública-mcp-y-cli) · [Arranque rápido](#arranque-rápido) · [Configuración](#configuración) · [Arquitectura](#arquitectura) · [Pruebas](#pruebas)

1. **Empresa.** Busca un valor por nombre o símbolo. En su ficha, comprueba la fecha de los datos y qué información falta.
2. **Fuentes y tesis.** Contrasta las cuentas y los documentos con la valoración. Anota qué tendría que ocurrir para cambiar de opinión.
3. **Seguimiento y alertas.** Añade la empresa a tu lista sin comprarla. Define un aviso y vuelve a la tesis cuando cambie el dato que vigilas.
4. **Cartera.** Si ya tienes una posición, registra o importa las operaciones. Revisa su coste, peso y evolución junto a los motivos de tu decisión.

![Cartera de ejemplo en escritorio y móvil](docs/images/readme/hero.jpg)

<details>
<summary>Ver el recorrido con datos ficticios: cartera, fiscalidad y seguimiento</summary>

![Demostración con posiciones, borrador fiscal y lista de seguimiento](docs/images/readme/demo.gif)

[Ver posiciones](docs/images/readme/cartera-posiciones.jpg) · [Borrador fiscal](docs/images/readme/impuestos-irpf.jpg) · [Lista de seguimiento](docs/images/readme/watchlist.jpg)

</details>

## Módulos

| Módulo | Qué resuelve |
| --- | --- |
| **Inicio** | Vista diaria reconciliada con la cartera, alertas accionables contextualizadas, seguimiento de hitos de tesis y acceso rápido al trabajo pendiente. |
| **Cartera** | Patrimonio neto multicuenta y multidivisa, importación de Interactive Brokers Flex con conciliación e idempotencia, riesgo, dividendos, calendario y borrador fiscal español (IRPF y Modelo 720). |
| **Investigación y valoración** | Ficha de empresa con cuentas, documentos, noticias, insiders (Form 4 deduplicados), inversores 13F, valoración determinista con traza de cálculo, recomendaciones validadas y screener con precios fechados. |
| **Tesis y comunidad** | Tesis vivas versionadas con citas exactas y exportación a PDF/EPUB; subida de tesis propias, adopción en el Cerebro, fork, comentarios, me gusta, seguimiento de autores y cartera pública opt-in solo por pesos. |
| **Cerebro y expertos** | Respuestas con citas sobre cartera, tesis y biblioteca (RAG), traza de herramientas desplegable, screener en lenguaje natural y panel de expertos cuyo veredicto persiste como borrador de tesis. |
| **Estrategia y laboratorio** | Análisis factorial, escenarios, VaR, Monte Carlo, backtest sin lookahead, puntuación profesional, optimizador fiscal, detección de anomalías y superficie de Laboratorio con límites declarados. |
| **Finanzas personales** | Gastos, ingresos y ahorro en Plan con diagrama de flujo **Sankey** e historial único de movimientos junto a la cartera; incluye opción local independiente con CSV. |
| **API v1, MCP y CLI** | API pública de solo lectura (`/api/v1/*`) con OpenAPI 3.1, servidor MCP (**39 herramientas**) con contratos de salida y CLI `@gerarai/cli` sin dependencias para scripts y agentes. |

## Novedades en v0.8.0

Resumen verificado desde `v0.7.0` (`54a097fdd`, 3 dic 2026) hasta `origin/main` (`ae8a47878`, 20 dic 2026): **5.103 commits** en el rango completo (**4.004 en primera línea**) y **48 migraciones Alembic** nuevas (`0151` a `0198`). El detalle por PR está en [CHANGELOG.md](CHANGELOG.md).

- **API pública v1, MCP y CLI**: API de solo lectura con claves por usuario y scopes, contrato OpenAPI 3.1 importable, descubrimiento para agentes (`api-catalog` RFC 9727, `llms-full.txt`, `agent-tools.md`), servidor MCP de **39 herramientas** con contratos de salida y evidencia oficial fijada por versión, y CLI `@gerarai/cli` con errores JSON estables y parciales honestos.
- **Comunidad de tesis y perfiles públicos**: subida multi-formato de tesis, adopción en el Cerebro con sincronización de versiones y chequeo de correcciones citadas, fork editable, comentarios, me gusta, colecciones, notificaciones de foro y cartera pública opt-in (solo pesos).
- **Finanzas personales y experiencia adaptativa**: sección de gastos y ahorro con diagrama **Sankey** en Plan, niveles de experiencia Simple / Intermedio / Experto, tamaño de letra ajustable persistente, portada en inglés (`/en`), demo pública sin cuenta (`/demo`), página para desarrolladores (`/developers`) y estado unificado (`/estado`).
- **Fuentes personales e integraciones IA**: catálogo buscable y cifrado de catorce fuentes BYOK en Ajustes → Conexiones (con comprobación de conexión y precios de sesión en Alpaca y Twelve Data cuando se configura clave propia), y «Conectar OpenRouter» con un clic mediante OAuth PKCE.
- **Rigor de datos, biblioteca y alertas**: deduplicación de alertas automáticas y separación clara de criterios accionables, búsqueda en biblioteca por relevancia y pasaje exacto con drenaje acotado, inferencia de entradas pendientes de tesis con citas obligatorias, transcripciones oficiales en PDF, backtest y screener sin mezclar bases de precio, y herramientas del Cerebro para Sharpe de cartera real y opciones europeas deterministas.
- **Alineación de versión**: `package.json`, `package-lock.json`, `data-engine/pyproject.toml` y `data-engine/main.py` quedan alineados en `0.8.0`.

## Qué incluye hoy

### Cartera y decisión diaria

- **Inicio y Cartera con la misma cifra**: patrimonio neto reconciliado (posiciones + caja − deuda de margen), multicuenta y multidivisa, importación de Interactive Brokers Flex con conciliación e idempotencia, y exportación que cuadra con lo mostrado.
- **Riesgo y patrimonio**: concentración, exposiciones, estrés histórico, simulador What-If, dividendos, calendario de catalizadores y fiscalidad española (FIFO, regla de los dos meses, tipos BCE, borrador de IRPF y Modelo 720). Los informes fiscales son borradores sobre los datos importados.
- **Finanzas personales**: gastos y ahorro en Plan, con el flujo de caja en un diagrama Sankey (ingresos a la izquierda; ramas a gastos, ahorro e inversión) y el historial de movimientos junto a la cartera.
- **Alertas y seguimiento**: watchlist, alertas sobre cambios materiales (sin saturar la vista accionable con reglas automáticas no disparadas), oportunidades DCA, plan de inversión y cartera simulada, conectados con la tesis de cada empresa.

### Investigación y valoración

- **Ficha de empresa**: cuentas, documentos, noticias, insiders (Form 4 deduplicados antes de totales y señales), inversores 13F, cuellos de botella e hitos seguidos contra noticias y filings con fuente y fecha.
- **Valoración determinista**: motores por tipo de empresa con traza de cálculo, DCF inverso, margen de seguridad y potencial rotulados con su fórmula, Piotroski y Altman Z, y puerta de publicación del valor justo. Cuando un supuesto procede de inferencia sobre datos reales, la procedencia se declara donde la cifra decide.
- **Tesis vivas**: narrativa completa —empresa, historia, dirección, producto, clientes, competencia, situación actual, finanzas, foso, escenarios, riesgos, hitos y decisión— versionada, con citas exactas y PDF/EPUB legible que distingue fuente primaria de afirmación verificada.
- **Recomendaciones validadas**: seguimiento frente a SPY con intervalos de confianza del 95 %, panel histórico de acierto (n, empresas distintas y calibración) y screener con precios fechados, fuente declarada y tarjetas de valoración compactas.
- **Cerebro y expertos**: respuestas con citas sobre cartera, tesis y biblioteca; panel de expertos cuyo veredicto persiste como borrador de tesis. En producción el Cerebro usa **OpenCode Go con DeepSeek V4.1 Flash** como primario (chat, fondo, expertos y tesis), con OpenCode free y Gemini como respaldos gratuitos en chat, fondo, expertos y narrativas; si toda la cadena falla, la narrativa se omite y queda el resumen determinista, nunca un cambio de modelo sin constancia (el respaldo que responde queda nombrado en la traza). Clave propia (BYOK) para quien despliega su copia, y en la app **«Conectar OpenRouter» con un clic** (OAuth oficial, sin pegar la clave a mano) en Ajustes → IA.

### Estrategia, laboratorio y fuentes

- **Herramientas cuantitativas**: análisis factorial, escenarios, VaR, Monte Carlo, backtest sin lookahead, puntuación profesional, optimizador fiscal y detección de anomalías en alertas.
- **Laboratorio**: superficie visible para los motores diferenciadores, con sus resultados y límites declarados en la propia pantalla.
- **Fuentes con derechos claros**: SEC/EDGAR, BCE, Eurostat, Treasury, Frankfurter, Bank of England y Bundesbank, con panel de fuentes, salud de proveedores y catálogo de derechos. Las fuentes sin licencia de visualización verificada no se sirven a terceros; los precios muestran fecha y retraso de cada fuente.
- **Fuentes personales (claves propias, opcionales)**: en Ajustes → Conexiones → Fuentes personales cada espacio puede guardar cifradas sus claves de catorce fuentes de datos (FRED, EIA, Companies House, OpenFIGI, FMP, Finnhub, Tiingo, Twelve Data, Alpaca —clave y secreto—, Alpha Vantage, Massive, EODHD, Marketaux e Intrinio), con alta en la web oficial del proveedor y pegado al volver; sin clave propia se mantiene la vía de la plataforma. No todas consumen aún la clave del espacio (Alpha Vantage, Massive, EODHD, Marketaux e Intrinio hoy solo se guardan y se pueden comprobar; OpenFIGI y Tiingo dependen de lanzamientos manuales; Twelve Data y Alpaca alimentan el precio de la ficha EE. UU. en la sesión del dueño, declarando fuente/feed y hora, sin caché compartida) y la propia pantalla lo declara por fuente: detalle en [docs/fuentes-personales.md](docs/fuentes-personales.md).
- **Comunidad**: foro por cotizada con autorrelleno de ticker, nombre de usuario elegido al crear la cuenta y cambiable en Ajustes si está libre, seguimiento de inversores y autores, listas compartibles, reputación y moderación. La **cartera pública es opt-in** (solo con tu permiso explícito, solo para miembros con sesión) y muestra **solo pesos**, nunca importes ni posiciones en euros.

### Comunidad de tesis

- **Sube tu tesis** en PDF, DOCX, EPUB, HTML, MD, TXT, XLSX o CSV. Queda en tu biblioteca y se publica con visibilidad **privada** (solo tú), **pública** (comunidad) o **de pago** (precio fijado por el autor). El pago está **preparado pero no cobra**: activarlo exige cuenta de Stripe y revisión legal, así que hoy ninguna tesis de pago genera cargos ni derechos de acceso.
- **Adopta una tesis ajena en tu Cerebro**: se copia a tu biblioteca con su procedencia (autor, publicación, versión) y tu Cerebro la recupera y cita con el RAG habitual. Cuando el autor publica una **versión nueva**, la sincronización trae la versión y las correcciones; el chequeo de correcciones compara afirmaciones de la tesis con datos calculados y noticias posteriores, citando el fragmento y la fuente.
- **Fork, comentarios y me gusta**: bifurca una tesis pública a una copia propia editable que nace privada y diverge de la original, comenta y marca me gusta (uno por persona, reversible) y **sigue a autores** para ver sus publicaciones. Detalle en [docs/COMUNIDAD_TESIS.md](docs/COMUNIDAD_TESIS.md).

### API pública, MCP y CLI

- **API pública v1 de solo lectura** (`/api/v1/*`): claves `gerar_live_…` creadas en Ajustes → Conexiones → API pública (se enseñan una sola vez; en el servidor solo vive su hash), con **scopes** por bloque (`research:read`, `valuation:read`, `thesis:read`, `watchlist:read`, `screener:read`, `community:read` y `portfolio:read`, estos dos últimos solo si los pides), caducidad opcional y revocación inmediata. **Límite de ritmo** por clave (60 peticiones/minuto por defecto, configurable hasta 120) con cabeceras `X-RateLimit-*` y `429` con `Retry-After`. Contrato **OpenAPI 3.1** importable sin clave en [`/api/v1/openapi.json?format=raw`](https://gerarai.es/api/v1/openapi.json?format=raw) y página para desarrolladores con ejemplos en [gerarai.es/developers](https://gerarai.es/developers). Guía: [docs/api-publica.md](docs/api-publica.md).
- **Servidor MCP de solo lectura** (`POST /api/mcp`, apagado por defecto): **39 herramientas** estilo ROIC —maestro, screener estructurado y en lenguaje natural, tesis, valoración, ProPicks, moat, noticias, watchlist, alertas, DCA, métricas y cartera— con la misma clave API y sus scopes (solo se anuncian las herramientas de tus permisos) y límite de ritmo. Instalación en 1 clic para Cursor y VS Code (deep links), Claude Code (un comando) y Claude Desktop/Windsurf (puente stdio sin dependencias): [docs/MCP_SOLO_LECTURA.md](docs/MCP_SOLO_LECTURA.md).
- **CLI `@gerarai/cli`** (Node ≥ 20, cero dependencias): cartera, watchlist, valoración, tesis, comunidad, ProPicks, foso, noticias, screener y alertas desde la terminal, con `--json` para scripts. **Aún no está publicado en npm**: hoy se instala desde este repositorio (`npm install -g ./cli` tras clonarlo, o `npx --package ./cli gerarai doctor`). Guía: [cli/README.md](cli/README.md).
- **Screening en lenguaje natural en el Cerebro**: «busca bancos en euros con ROIC mayor del 12 %» se parsea a filtros y se ejecuta sobre datos registrados, diciendo qué se entendió y cuántas empresas quedaron fuera sin métrica.
- **Traza de herramientas**: cada respuesta del Cerebro muestra desplegable qué herramienta o ruta se llamó, con qué argumentos y qué salió.

### Experiencia

- Navegación por **hubs en acordeón** (Inicio, Cartera, Explorar, Mercados, Investigación, Estrategia y Comunidad), buscador global con Ctrl+K y plegado del lateral con Ctrl+B/Cmd+B.
- Explicaciones y avisos tras la viñeta **(i)** junto al título: la pantalla muestra primero la cifra y la decisión; el detalle queda a un toque, con táctil y teclado.
- **Niveles de experiencia Simple, Intermedio y Experto**, elegibles en el onboarding y ajustables desde el perfil: el mismo dato con distinta densidad (lenguaje llano y siguiente paso en Simple; detalle técnico de entrada en Experto). **Tamaño de letra ajustable y persistente** (94 %, 100 %, 113 % o 125 %). Demo pública sin cuenta en [/demo](https://gerarai.es/demo) y portada en inglés en [/en](https://gerarai.es/en).
- Interfaz en español (es-ES) con inglés (en) en paridad de claves, diseño con shadcn/ui + Radix + Tailwind v4 y reglas propias en [docs/FRONTEND_DESIGN_RULES.md](docs/FRONTEND_DESIGN_RULES.md): un CTA primario por vista, foco visible, suelo tipográfico, cifras tabulares y estados de carga/vacío/error por superficie.
- Rendimiento cuidado en backend y frontend: caché y singleflight, colas con Redis dimensionado, salud de proveedores y presupuestos de carga por página.

## De una pregunta a una tesis

Supón que una empresa vende más pero gana menos. Antes de revisar el precio objetivo, abre el último informe y busca qué explica la caída del margen. ¿Subieron los costes de forma puntual o cambió el negocio?

- En la **ficha**, compara periodos, unidades y supuestos de valoración. Si falta un dato, no lo interpretes como cero.
- Si tienes **Cerebro** configurado, pregúntale «¿Qué dice el último informe sobre los costes y qué parte es una estimación?». Comprueba las citas en los documentos originales.
- En la **tesis**, deja por escrito la hipótesis, el principal riesgo y qué cifra revisarás el próximo trimestre. Cuando llegue el informe, compara la nueva versión con la anterior.

Para observar una idea sin abrir una posición puedes usar **Seguimiento**, consultar **Oportunidades DCA** o revisar la [cartera simulada](docs/paper-trading.md). GerarAI no envía órdenes al bróker. La importación de Interactive Brokers Flex sirve para conciliar movimientos.

## Arranque rápido

Para ver solo gastos, ingresos y aportaciones sin arrancar la app, usa el [panel local de finanzas con CSV](docs/finanzas-local.md).

Desarrollo local: clona el repo y arranca el data-engine (FastAPI) y el frontend Next.js en tu máquina. La guía mantenida es [docs/development-setup.md](docs/development-setup.md). Producción es la VM Oracle de Nicolás; los usuarios entran por [gerarai.es/inicio](https://gerarai.es/inicio). Alta de esa VM: [docs/oracle-setup.md](docs/oracle-setup.md). Despliegue, migraciones y copias: [docs/deployment.md](docs/deployment.md).

Elige **una** de estas formas de arrancar en local. La primera permite probar la interfaz y la API sin contratar un proveedor de IA. La segunda ejecuta los servicios en contenedores y exige que el modelo esté configurado.

### Preparar una copia local

Necesitas Git y Docker con Compose v2 que admita `--wait`. Los comandos usan Bash y parten de un clon nuevo.

```bash
git clone https://github.com/nicogarrr/GerarAI.git
cd GerarAI
cp -n docker.env.example .env
```

En `.env`, sustituye `BETTER_AUTH_SECRET` y `RESEARCH_AUTH_SECRET` por **dos valores distintos** de al menos 32 caracteres. Puedes generarlos ejecutando `openssl rand -hex 32` dos veces. Mantén `APP_ENV=local` y los puertos en la interfaz local. Las contraseñas de desarrollo son públicas: no expongas estos servicios ni subas los archivos `.env`.

### A. Desarrollo sin clave de IA

Usa Node.js 22 con npm, Python 3.12 y `uv`. La [plantilla local](docker.env.example) usa SQLite para los datos de investigación. MongoDB gestiona las cuentas y Redis sirve para la caché y las colas.

Desde la raíz, copia la configuración **después** de editarla. Si ya hay un `data-engine/.env`, comprueba que `RESEARCH_AUTH_SECRET` coincida en ambos archivos.

```bash
cp -n .env data-engine/.env
docker compose config --quiet
docker compose up --wait mongodb redis
```

**Terminal 1 · API**

```bash
cd data-engine
uv sync --frozen --extra test --extra dev --no-install-project
source .venv/bin/activate
python -m alembic upgrade head
WORKERS_ENABLED=false python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 · Web**, desde la raíz:

```bash
npm ci
npm run dev -- --hostname 127.0.0.1
```

Abre <http://localhost:3000>. La API carga el catálogo de empresas. Tu cartera estará vacía hasta que registres o importes operaciones. Las cuentas nuevas requieren aprobación por defecto. Para probar el flujo con una cuenta ficticia, sigue la [guía de pruebas del navegador](docs/FRONTEND_TESTS.md).

Con esta configuración no hay trabajos programados ni generación con IA. Algunas funciones pueden consultar fuentes de datos externas. Para probar documentos y búsqueda vectorial, añade los servicios `minio` y `qdrant` de [Compose](docker-compose.yml) y revisa la [guía de desarrollo](docs/development-setup.md).

### B. Web y API en contenedores

Configura en el `.env` de la raíz el Cerebro con OpenCode Go, el primario en producción: `LLM_PROVIDER=opencode-go`, tu `OPENCODE_GO_API_KEY` y `OPENCODE_GO_MODEL=deepseek-v4.1-flash`. Gemini queda como respaldo gratuito opcional con `GEMINI_API_KEY` y `GEMINI_FREE_PLAN_CONFIRMED=true` (clave de un proyecto sin facturación). Desde la raíz:

```bash
docker compose config --quiet
docker compose up --build --wait frontend worker
docker compose ps
```

Compose inicia también las dependencias, incluido PostgreSQL. El [contenedor de la API](data-engine/Dockerfile) ejecuta las migraciones al arrancar. Abre <http://localhost:3000> cuando la web esté lista. Los datos de SQLite de la opción A no se trasladan a PostgreSQL.

### Comprobar el arranque

- `http://127.0.0.1:8000/health/live` indica si la API responde. **No confirma que haya datos ni que funcione la IA.**
- `http://127.0.0.1:8000/health/ready` comprueba, entre otras cosas, la base de datos y la configuración del modelo. Sin clave de OpenCode Go configurada devuelve **503** y `checks.llm` indica el motivo. En la opción A puedes seguir probando la interfaz. En la B esto bloquea el inicio de la web: revisa la configuración y repite el arranque.
- Para detener el entorno, usa `Ctrl+C` en los procesos locales y `docker compose stop` desde la raíz. Los volúmenes se conservan.

## Configuración

| Quieres usar | Qué debes comprobar |
| --- | --- |
| Cotizaciones, noticias y documentos | [Fuentes disponibles](docs/providers/README.md), cobertura por mercado, fechas y condiciones de uso. Algunas fuentes requieren una clave. |
| Tesis y preguntas con IA | Proveedor, modelo, cuota y documentos disponibles. Una configuración válida no garantiza que el proveedor responda. |
| Inicio de sesión con Google, Apple o GitHub | **No activo en producción**: faltan las credenciales OAuth en el entorno. El código está preparado (la cuenta nueva se crearía automáticamente aprobada) y el alta de credenciales y callbacks está en [docs/auth/oauth.md](docs/auth/oauth.md). |
| Alertas fuera de la app | Sin canal externo activo por defecto: el [canal de Telegram](docs/TELEGRAM_BOT.md) está desactivado y crear una alerta no lo activa. Las alertas se consultan dentro de GerarAI. |
| Fiscalidad española | Revisa la integridad de las operaciones importadas y los tipos de cambio. Los informes son borradores, no declaraciones presentadas. |

## Arquitectura

- **[Web](app)** · Next.js, React y TypeScript. Better Auth guarda cuentas y sesiones en MongoDB. El servidor web firma las peticiones a la API.
- **[Motor de investigación](data-engine)** · FastAPI y SQLAlchemy. La valoración y los cálculos de cartera se ejecutan en código. El modelo de lenguaje ayuda a interpretar los documentos.
- **[Procesos en segundo plano](data-engine/app/workers)** · Dramatiq y Redis coordinan tareas. En el compose local, MinIO guarda documentos; en producción los guarda Garage. Qdrant mantiene el índice vectorial.

[Diseño del sistema](docs/ARCHITECTURE.md) · [API](docs/api.md) · [Privacidad y conservación](docs/PRIVACY_AND_DATA_RETENTION.md) · [Despliegue](docs/deployment.md)

## Pruebas

Desde la raíz, con las dependencias de la web instaladas:

```bash
npm run lint
npm run typecheck
npm run test:unit
npm run test:guards
```

Consulta las [pruebas de interfaz y navegación](docs/FRONTEND_TESTS.md), los [criterios de calidad](docs/QUALITY_GATES.md) y el [flujo de integración continua](.github/workflows/ci.yml). Usa bases de datos desechables para las pruebas.

## Contribuir

[Guía de contribución](CONTRIBUTING.md) · [Instrucciones para agentes](AGENTS.md) · [Visión del producto](docs/PRODUCT_VISION.md) · [Historial de cambios](CHANGELOG.md)

Para comunicar una vulnerabilidad, sigue la [política de seguridad](SECURITY.md) en lugar de abrir una incidencia pública.

## Licencia

Copyright © 2025 Nicolás Iglesias García. [GNU Affero General Public License v3.0](LICENSE) · [Avisos de terceros](THIRD_PARTY_NOTICES.md). Esa licencia cubre el código publicado hoy en este repositorio.

**Beta y app final**: GerarAI está en beta con acceso aprobado manualmente y **no cobraremos durante la beta** (sin tarjeta; los planes de pago están preparados pero no activos). Cuando salga la app final **tampoco será open source**, y la beta gratuita no promete gratuidad eterna.

Las capturas usan datos ficticios y se enmarcaron siguiendo [Stageshow](https://github.com/benjitaylor/skills/tree/main/stageshow), de Benji Taylor (MIT).

<a name="disclaimer"></a>

## Aviso legal

GerarAI es una herramienta de investigación, no asesoramiento financiero, legal ni fiscal. Las cotizaciones pueden llegar con retraso y la IA puede equivocarse. Contrasta los datos con sus fuentes antes de tomar una decisión.
