# Checklist de revisión y despliegue

**Estado vigente: 0.7.0 (tag `v0.7.0`, 3-dic-2026).** El cierre de esta
release está en [`docs/RELEASE_0.7.md`](RELEASE_0.7.md): 373 tesis publicadas,
338 decisiones completas y 0 bloqueadas sin causa; fiscalidad IBKR y Telegram
pendientes de datos del propietario (mensaje del propio tag). El tag apunta a
`54a097f` (`release: 0.7.0 (#6738)`, 3-dic-2026 17:14 UTC) y el frontend
declara `0.7.0` en `package.json`. Producción: `gerarai.es` (Oracle);
al escribir `docs/RELEASE_0.7.md` servía `main-18cc190d` (#6732, 3-dic-2026) y
el propio documento dice que el despliegue se re-verifica tras el merge: el
commit desplegado hoy no se ha vuelto a verificar aquí (el endpoint
`/api/health` responde `ok` pero no publica versión ni commit). En `main`,
el backend `data-engine` también declara `0.7.0` en `main.py`,
`pyproject.toml` y `openapi.json`. Esto confirma la versión del código, no
qué commit está desplegado. Nada de lo integrado después del tag se
presenta aquí como desplegado. Solo se crea una nueva etiqueta o release cuando Nico lo pida.

**Histórico — 0.6.1, nunca etiquetada ni desplegada.** La versión anterior en
preparación era **0.6.1**, sobre `main` = `c192ea94b` (19-nov-2026, 00:19 CET).
El rango `v0.6.0..HEAD` tenía entonces **320 commits** (262 en primera línea:
131 `fix`, 44 `feat`, 42 `test` y 22 `perf`). No existe tag `v0.6.1` (tags de
versión consultados el 7-dic-2026: `v0.5.0`, `v0.6.0`, `v0.7.0`); 0.6.1 nunca
fue una release. Todo lo que sigue en este documento con fecha 19-nov-2026 o
anterior describe ese corte histórico, no 0.7.0.

Histórico (tag `v0.6.0`, 15-nov-2026). El tag `v0.6.0` se validó de forma **acotada**, según el mensaje del propio tag:
el corte se preparó en #5441 (merge `102e8d5a`), se etiquetó sobre el SHA
desplegado en producción y se verificaron `worker-kpis` presente y healthy en
`deploy-effective.json`, Alembic en `0135` tras `upgrade head` y un smoke acotado
verde con cuenta de auditoría. **Límites conocidos del tag:** sin smoke con la
cuenta del propietario; primera carga en frío con timeouts recuperados;
validación acotada, no exhaustiva.

El inventario de abajo conserva su fecha histórica y no demuestra el estado actual.
Los estados con fecha 14-nov-2026 o anterior son históricos: aunque se hayan
cumplido en el tag, no acreditan el estado de 0.6.1 y deben re-verificarse en
cada despliegue. Cada nuevo despliegue requiere revisar CI, auditoría, backups y
el entorno real.

Estado al escribirlo: 27-oct-2026, cabeza Alembic `0082`.
Actualizado 19-nov-2026: cabeza Alembic `0138` (35 migraciones nuevas desde la
etiqueta v0.5.0, que iba por `0103`). Comprobado por lectura de los ficheros de
migración: una sola cabeza `0138_facts_tenant_company_idx`, 138 revisiones
únicas, 0 `down_revision` huérfanas y cadena `0135 → 0136 → 0137 → 0138`.
**No se ejecutó Alembic**; el round trip y el estado en producción siguen sin
verificar aquí y requieren backup previo en cada despliegue. Actualizado
7-dic-2026 (solo por lectura de los ficheros de migración, sin ejecutar
Alembic): cabeza única `0159_analyst_consensus_nullable`, 159 revisiones, 0
`down_revision` huérfanas, cadena completa de 159 y prefijos sin duplicar.

Histórico (19-nov-2026): **CI en rojo en `c192ea94b`** (19-nov-2026): la auditoría registró 7 de 8
workflows en `failure`; la consulta de solo lectura al actualizar este documento
muestra 8 de 9 runs fallidos (el único `success` es el smoke no bloqueante
«user-flows E2E»). Los jobs terminan en ~2 s con `steps: []` y sin logs:
**sin runner / fallo de infraestructura de CI, no verificado como fallo de
código**. No hay ningún run verde del HEAD que se pueda presentar como evidencia.
El estado de CI de `main` posterior al 19-nov-2026 no se ha consultado en esta
revisión (7-dic-2026).

Histórico: en el tag v0.6.0 (15-nov-2026, `60d7e8f1`) la cabeza Alembic era
`0135` (32 migraciones nuevas) y su mensaje registra `worker-kpis` presente y
healthy. Estado reportado el 13-nov-2026 (ya superado por el tag): el
`deploy-effective.json` de producción omitía `worker-kpis` (15 servicios sin él)
aunque `docker-compose.prod.yml` lo define; en la sección 3 queda como verificado
en el despliegue del tag, a re-verificar en cada deploy.

**Recuento a 27-oct-2026 18:50 (CET), `main` = `239e68de`** (incluye #2476):

| # | Bloqueante | Estado | Evidencia |
|---|---|---|---|
| 1 | Divisas | En `main`. Sin comprobar en producción (no desplegado) | #2331, #2325, #2365, #2339, #2431, #2437, #2419, #2376 |
| 2 | Rotar claves | **No hecho. Solo Nico.** No se ha comprobado si las antiguas siguen activas | `docs/ROTACION_CLAVES.md` (#2332) |
| 3 | Cola de PRs y `main` en verde | Cola en `main`. **Verde sin demostrar**: ningún run de CI de `main` de la tarde ha terminado en success (4 failure, 8 cancelled). Fallos reales en el run `f203dcf3`: guards `scripts/*.test.ts` (7, ya corregidos en una PR aparte) y otros jobs aún sin reproducir en local | run 40544205846 |
| 4 | Trimestres y TTM | En `main` | #2342, #2350, #2448 |
| 5 | gitleaks | En `main` (solo commits nuevos; el historial sigue con claves) | #2269 |

Las casillas de abajo no se marcan sin un run en verde del commit de `main` que se vaya a etiquetar.

## 0. Inventario de revisión (corte histórico)

| # | Qué | Quién | Dónde |
|---|---|---|---|
| 1 | **Divisas correctas**: divisa de reporte en cada dato, peniques → libras (CGEO.L), ratios ADR (BABA 1 ADS = 8 acciones), tipo de cambio de cada fecha y bloqueo si las monedas no cuadran | agentes, revisión de Nico | PRs del frente de divisas (p. ej. #2331) |
| 2 | **Rotar las claves filtradas** en el historial (MongoDB Atlas, Better Auth, 3 de Gemini, Finnhub, FMP, Twelve Data, Alpha Vantage, Polygon, Marketstack) | **solo Nico** | `docs/ROTACION_CLAVES.md` (#2332) |
| 3 | **Cola de PRs mergeada** (fórmulas, XIRR, IRPF, DCA, conexiones) y `main` en verde | capitán de merges | sección 1 |
| 4 | **Fundamentales trimestrales y TTM** | agentes | #2342 (TTM) y su continuación en la ficha |
| 5 | **gitleaks** en CI y pre-commit | agentes | #2269 |

No bloquea pero conviene antes de anunciarla: purga del historial (opcional,
decisión de Nico, sección 4 de `docs/ROTACION_CLAVES.md`).

**Secret scanning y Push protection YA están activos en GitHub** (verificado el
19-nov-2026 con `gh api repos/nicogarrr/GerarAI`): `secret_scanning=enabled`,
`secret_scanning_push_protection=enabled` y
`dependabot_security_updates=enabled`. Matiz: `secret_scanning_non_provider_patterns`
y `secret_scanning_validity_checks` siguen `disabled`. Queda como decisión de
Nico valorar esos dos refuerzos; no presentar el escaneo como «sin activar».

## 1. CI en verde

- [ ] El check obligatorio **«CI gate (single required check)»** en verde en el
      último commit de `main`. Agrega: Python dep parity, Frontend quality, Auth
      store smoke (Mongo), Backend lint (ruff + pyright), Backend quality (pytest),
      Evals, OpenAPI generated client drift, Postgres migration round trip, ARM64
      smoke, Dependency audits, Research API E2E, Browser E2E y Dead code.
      Solo cuenta como verde un conjunto no vacío de resultados `success`.
      Un job obligatorio omitido (`skipped`) o sin resultado también bloquea.
- [ ] En el mismo commit, también en verde: CodeQL, Coverage, Restore drill,
      Ingest precision evals, SBOM + escaneo de imágenes y (tras #2269) Gitleaks.
- [ ] Sin tests intermitentes conocidos. El último visto en `main` (plazo total del
      chat, run de `c78fcec3`) se arregla en #2319.
- [ ] Ninguna PR abierta de la cola queda en rojo por un fallo que también esté en `main`.

Nota: las casillas de esta sección quedan **sin marcar**. El estado de los checks
en `c192ea94b` sí se ha consultado (19-nov-2026, `gh api .../actions/runs`), pero
es rojo por infraestructura: 8 de 9 runs en `failure`, con jobs de ~2 s y
`steps: []`, sin logs. Solo el smoke no bloqueante «user-flows E2E» está en
`success`. Es un **sin runner / fallo de infraestructura de CI, no verificado como
fallo de código**; no equivale a una comprobación de los checks ni permite marcar
ninguna casilla. Re-verificar cuando vuelva a haber runners.

Comprobación rápida:

```bash
gh run list --branch main --workflow ci.yml --limit 5
gh pr checks <número>          # para cada PR de la cola
```

## 2. Una sola cabeza Alembic

- [ ] `cd data-engine && uv run alembic heads` imprime **una sola línea**. CI lo
      comprueba en «Postgres migration round trip» (`alembic heads | wc -l`) y en
      `tests/test_alembic_chain.py` (prefijos de 4 dígitos sin repetir).
- [ ] Cada migración nueva tiene `downgrade` y pasa el round trip upgrade → downgrade → upgrade.

**Tabla histórica, obsoleta.** La tabla de migraciones en PRs abiertos se
escribió cuando `main` acababa en `0082`; ya no describe el estado actual:

| Número | PR | Nota histórica |
|---|---|---|
| `0083_dca_signal_states` | #2310 | #2318 iba apilada encima (misma migración) |
| `0084_knowledge_document_ticker` | #2312 | |
| `0085_thesis_invalidation_rules` | #2315 | |
| `0086_journal_transaction_link` | diario ↔ IBKR (en preparación) | |

Hoy `0159_analyst_consensus_nullable` está mergeada y es la única cabeza (159
revisiones, 0 huérfanas, cadena completa de 159), comprobado el 7-dic-2026 por
lectura de ficheros sin ejecutar Alembic. Histórico: el 19-nov-2026 la cabeza
era `0138_facts_tenant_company_idx` (138 revisiones, cadena `0135 → 0138`).
La regla de renumeración sigue vigente
para migraciones futuras: si se mergean en otro orden, la que llegue después se
renumera (nombre de fichero, `revision` y `down_revision` apuntando a la cabeza
real de `main`) antes de mergearla. Nunca dos ficheros con el mismo prefijo.

- [ ] Antes de desplegar en producción: backup de Postgres (ver
      `docs/BACKUP_RESTORE.md`) y `alembic upgrade head` probado sobre una copia
      restaurada. Referencia histórica del 18-oct-2026: 22 migraciones
      (`0061` → `0082`) más las de la cola de entonces; el recuento actual es
      `0159` como cabeza única (7-dic-2026) y debe re-verificarse en cada despliegue.

## 3. Smoke e2e

Local / CI:

- [ ] `npm run test:e2e` (Playwright: Research API E2E y Browser E2E) en verde.
- [ ] `npm run lint`, `npm run typecheck`, `npm run test:routes`.
- [ ] Workflow «QA e2e (solo lectura)» en verde contra el despliegue.

Tras desplegar (a mano, 10 minutos, con tu usuario):

- [ ] `GET <data-engine>/health/ready` → 200.
- [ ] Login y logout (Better Auth + Mongo). Tras rotar `BETTER_AUTH_SECRET` habrá que volver a entrar.
- [ ] Ficha de **AAPL**: cotización, fundamentales (TTM rotulado cuando entre #2342), valoración con su fuente.
- [ ] Ficha de **BABA** y de **CGEO.L**: precio y valor justo en la **misma divisa y unidad** (ni ×7 ni ×100).
- [ ] Cartera: importación IBKR y XIRR coherente; informe IRPF del año abre sin errores.
- [ ] Watchlist con un ticker con sufijo (SAN.MC) que aparezca como seguido.
- [ ] Cerebro (chat): una pregunta con ticker responde con fuentes, o con el aviso
      «La respuesta tardó demasiado…» si el proveedor no responde, nunca un error.
- [ ] Alertas: crear una de precio y ver que se evalúa; Telegram/correo si están configurados.
- [ ] Biblioteca: subir un PDF pequeño y verlo indexado.
- **Estado en el tag v0.6.0: `worker-kpis` desplegado y healthy**. Verificado en el
      despliegue del tag según el mensaje de `v0.6.0`; **re-verificar en cada deploy**.
      Ya no es un gate de cierre pendiente para 0.6.0. El deploy efectivo del tag incluía
      el servicio (1 hilo, prefetch 1, 1 GiB, 0.40 CPU, healthcheck
      `kpi_consumer_health`) y la cola drenaba: `LLEN kpis` bajando tras el arranque.
      Histórico: el 13-nov el `deploy-effective.json` lo omitía (15 servicios sin él);
      en cada despliegue posterior se comprueba de nuevo.
      **Orden de arranque**: antes de activar `worker-kpis` debe estar mergeada #5570
      («402 como diferimiento»; mergeada el 13-nov): con la cuota de Go agotada, el backlog
      de ~500 KPIs quemaría sus 5 intentos si el worker arranca sin ella. Relacionadas
      (ambas mergeadas el 13-nov): #5568 (el barrido `recompute_fundamental_metrics` no se
      corta con la cola KPI llena) y #5569 (watchdog: kpis sin consumidor se alerta
      explícitamente).

## 4. Variables de entorno por despliegue

Referencia completa: `.env.production.example` y `docker.env.example`. Ninguna
se versiona con valor real.

### Frontend Next.js (VM Oracle, `https://gerarai.es`)

En producción las variables del frontend van en `.env.frontend.production` de la
VM (runbook: `docs/frontend-oracle.md`). `FMP_BACKEND_URL` NO hace falta:
`docker-compose.frontend.yml` la fuerza a `http://backend:8000` (red interna).

| Variable | Obligatoria | Nota |
|---|---|---|
| `BETTER_AUTH_SECRET` | sí | **nueva tras la rotación** (`openssl rand -base64 32`) |
| `BETTER_AUTH_URL` | sí | URL pública de la app (`https://gerarai.es` en la instalación actual) |
| `MONGODB_URI` | sí | **nueva tras la rotación** de la contraseña de Atlas |
| `RESEARCH_AUTH_SECRET` | sí | **el mismo valor que en el backend** (firma las llamadas al data-engine) |
| `FMP_BACKEND_URL` | no hace falta en la VM | el compose del frontend la fuerza a `http://backend:8000` |
| `FINNHUB_API_KEY`, `FINNHUB_BASE_URL` | sí | clave **rotada** |
| `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_SUPPORT_EMAIL` | sí | nuevas desde la 0.9 |
| `APP_ENV` | sí | `production` |
| `ALLOW_PUBLIC_SIGNUP`, `REQUIRE_EMAIL_VERIFICATION`, `AUTH_RATE_LIMIT_ENABLED` | recomendadas | decide registro abierto o no |
| `ALPHA_VANTAGE_API_KEY`, `FRED_API_KEY`, `NEWSAPI_KEY`, `MARKETAUX_API_KEY` | opcionales | sin ellas el panel muestra «sin datos» |
| `E2E_AUTH_BYPASS` | **nunca** en producción | solo tests |

### Backend data-engine (VM Oracle, `.env.production`)

Producción usa `docker-compose.prod.yml` con `.env.production` en la VM
(`docs/oracle-setup.md`). `render.yaml` es experimental y sin soporte.

| Variable | Obligatoria | Nota |
|---|---|---|
| `APP_ENV` | sí | `production` (activa las validaciones de arranque) |
| `RESEARCH_AUTH_SECRET` | sí | igual que en el frontend |
| `DATABASE_URL` | sí | Postgres con usuario y contraseña propios (SQLite y credenciales por defecto se rechazan al arrancar) |
| `REDIS_URL`, `QDRANT_URL` | sí | |
| `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_ACCESS_KEY`, `OBJECT_STORAGE_SECRET_KEY` (acepta alias `MINIO_*`) | sí | en producción van a Garage (S3); claves por defecto rechazadas |
| `GARAGE_RPC_SECRET`, `GARAGE_ACCESS_KEY`, `GARAGE_SECRET_KEY` | sí | almacenamiento Garage (genera con `openssl rand -hex`) |
| `REDIS_PASSWORD` | sí | `docker-compose.prod.yml` no arranca Redis sin ella; solo letras y números |
| `TELEGRAM_LINK_SECRET` | opcional | vinculación de cuentas de Telegram |
| `COMPANIES_HOUSE_API_KEY`, `EIA_API_KEY` | opcionales | fuentes de datos adicionales |
| `CORS_ORIGINS` | según uso | por defecto solo `localhost`; pon el dominio del frontend si el navegador llama directo al data-engine (Next lo llama desde el servidor con firma). `*` se rechaza |
| `SEC_USER_AGENT` | sí | nombre + correo real (la SEC bloquea sin contacto; `example.com` se rechaza) |
| `FINNHUB_API_KEY`, `FMP_API_KEY` | sí | claves **rotadas** |
| `LLM_ENABLED`, `LLM_PROVIDER`, `OPENCODE_GO_API_KEY`, `OPENCODE_GO_BASE_URL`, `OPENCODE_GO_MODEL` | sí, si hay IA | solo modelos aprobados de 0 €; el arranque rechaza los demás |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `GEMINI_CHAT_FALLBACK_ENABLED`, `GROQ_CHAT_FALLBACK_ENABLED` | opcionales | respaldos del chat; Gemini con la clave **rotada** |
| `LLM_SETTINGS_ENCRYPTION_KEY` | recomendada | cifra las claves LLM que guarda cada usuario en Ajustes |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | opcionales | avisos por Telegram |
| `SMTP_*`, `ALERT_EMAIL_TO` | si hay avisos por correo | |
| `DCA_ALERTS_ENABLED`, `DCA_ALERT_CHANNELS` | recomendadas | por defecto `false` y `in_app` |
| `OPENCODE_FREE_BASE_URL`, `OPENCODE_FREE_MODEL`, `OPENCODE_FREE_CHAT_FALLBACK_ENABLED` | opcionales | respaldo LLM gratuito |
| `WORKERS_ENABLED` | sí | el compose la fuerza a `"false"` en el servicio backend: workers y scheduler corren en servicios separados |
| `RETENTION_JOB_ENABLED`, `RETENTION_DRY_RUN`, `ACCESS_REQUEST_RETENTION_DAYS` | recomendadas | retención de datos (privacidad) |

### Dos workers de API: límites HTTP y cooldowns de proveedor

El compose usa dos procesos Uvicorn por defecto. Con Redis disponible, los
límites HTTP de producción usan el mismo contador por identidad, IP y tipo de
ruta entre ambos procesos; no se dividen entre workers. Si Redis falla, las
escrituras y las rutas caras responden 503. Las lecturas GET/HEAD no caras
pueden seguir con un contador **por proceso**: el máximo agregado de ese
fallback es de hasta N veces el cupo, con N procesos (hasta 2× con el valor
por defecto). El log `rate_limit_degraded_local` indica ese caso. No contar
ese fallback como cuota global ni como prueba de funcionamiento normal.

**Cooldowns de proveedor LLM** (`llm/base.py`, `llm/chat_provider.py`): los
breakers de cuota/402/429 viven en memoria de cada proceso, a propósito: son
protección contra re-sondeos, no cuotas. No hay exclusión entre procesos ni
entre solicitudes concurrentes del mismo proceso: cada proceso puede volver a
sondear al proveedor de forma independiente al expirar su cooldown, y varias
peticiones pueden coincidir. Ninguna escritura ni límite de seguridad depende
de ellos. Verificado en main (16-dic-2026).

### Servidor propio (docker compose)

Receta **local** (no producción): las mismas variables de ambos bloques en
`docker.env` y arranque con `docker compose --env-file docker.env up -d`
(usa el `docker-compose.yml` de desarrollo, sin `-f`). En producción se usa
`docker-compose.prod.yml` con `.env.production` vía `./scripts/deploy.sh`
(`docs/oracle-setup.md`).

- [ ] Frontend VM: `docker compose -p gerarai-front -f docker-compose.frontend.yml --env-file .env.frontend.production up -d --build --wait` y verificación del runbook (`docs/frontend-oracle.md`). Los usuarios entran por `https://gerarai.es`.
- [ ] Backend VM: `.env.production` al día en la VM y `./scripts/deploy.sh` en verde (`docs/oracle-setup.md`).
- [ ] El data-engine arranca sin errores de validación en los logs.

## 5. Preparar el siguiente despliegue

- [ ] Confirmar el alcance y el commit exacto con Nico.
- [ ] Revisar el changelog, CI y auditoría del commit elegido.
- [ ] Verificar la copia de Postgres (`scripts/ops/pg-daily-backup.sh`) antes de cambiar producción. No uses `scripts/backup.sh` ni `scripts/restore.sh`: salen con error. No hay un restore de objetos Garage validado en el repo (`docs/deployment.md`).
- [ ] Avisar a Nico, desplegar y repetir el smoke de la sección 3.
- [ ] Solo crear una nueva etiqueta o release cuando Nico lo pida.
