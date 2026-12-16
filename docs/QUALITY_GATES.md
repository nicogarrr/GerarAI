# Gates de calidad: que se mide, contra que umbral y donde corre

Este es el indice que faltaba. Antes de la fase C, "la calidad" era una frase:
"2585 tests pasan". Los tests dicen que el codigo hace lo que hacia ayer; no
dicen nada de si el codigo **nuevo** esta probado, ni de si el RAG se inventa
cifras, ni de si la ingesta atribuye bien un periodo.

Cada fila de las tablas de aqui es un numero que **puede tumbar un build**, con
el runner que lo produce, el workflow que lo ejecuta y el umbral contra el que
se compara. Si un numero no esta en esta tabla, no se gatea.

Reglas que valen para todas las filas:

- **Fail-closed.** Ante la duda, el gate falla. Un numero que no se puede medir
  no es un numero verde.
- **Sin skips silenciosos.** Un test que se salta porque un servicio no estaba
  es un gate que no existia. Los pasos de CI que dependen de un servicio vivo
  fallan explicitamente si el test aparece como `skipped`. El `gate` de
  `ci.yml` también exige `success` para cada job de `needs`: ni `skipped`
  ni la ausencia de resultados prueban que el conjunto esté en verde.
  Los workflows separados no forman parte de ese agregado.
- **Deterministas.** Ninguna puerta depende de la sampling de un LLM. El juez
  es codigo puro; el unico modelo que corre es el embedder local
  (`all-MiniLM-L6-v2`), que es determinista.
- **El umbral es un suelo, no un objetivo.** Los umbrales de cobertura son
  `floor(medicion)`; los de metricas son margenes reales justificados uno por uno
  en el README de su dataset. Subir un numero a mano para que el build pase es
  la forma de que la tabla deje de significar algo.

---

## 1. Los cuatro numeros + el indice de las puertas

| Gate | Que mide | Numero | Umbral | Runner | Workflow |
|---|---|---:|---:|---|---|
| **Cobertura total gateada** | Sentencias + ramas de `app/**` + `alembic/**`, exento `alembic` | **84.27 %** | **84** (ratchet por paquete, `max_drop_points = 0`) | `data-engine/scripts/run_coverage_gate.py` | [`.github/workflows/coverage.yml`](../.github/workflows/coverage.yml) |
| **Cobertura con exentos** | Lo mismo mas `alembic`, que se mide y se reporta pero no gatea (se ejercita en subproceso) | **81.99 %** | **81** (`fail_under`) | el mismo | el mismo |
| **RAG faithfulness** | Fraccion de frases de la respuesta respaldadas por el contexto recuperado (RAGAS, juez determinista) | 1.000 (log del job Evals, [run 37031348481](https://github.com/nicogarrr/GerarAI/actions/runs/37031348481/job/110919654069), 2026-10-02; 50 casos medidos y 5 controles negativos, corpus de 17 documentos) | **>= 0.75** | `data-engine/scripts/run_rag_evals.py` | [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), job `evals` |
| **RAG answer_relevancy** | Proporcion de terminos de contenido de la pregunta cubiertos por la mejor frase | 0.760 (mismo run 37031348481, 2026-10-02) | **>= 0.70** | el mismo | el mismo |
| **RAG context_precision** | Average precision de RAGAS con relevancia binaria (Dice >= 0.30) | 0.866 (mismo run 37031348481, 2026-10-02) | **>= 0.70** | el mismo | el mismo |
| **RAG context_recall** | Proporcion de documentos de referencia cubiertos por el contexto recuperado | 1.000 (mismo run 37031348481, 2026-10-02) | **>= 0.70** | el mismo | el mismo |
| **RAG abstention_accuracy** | Proporcion de los 16 casos que deben negarse en los que el RAG se abstiene | 1.000 (mismo run 37031348481, 2026-10-02) | **= 1.00** | el mismo | el mismo |
| **RAG source_hit_rate** | Proporcion de casos respondidos que citan una fuente esperada | 1.000 (mismo run 37031348481, 2026-10-02) | **>= 0.90** | el mismo | el mismo |
| **Ingest field_accuracy** | Campo extraido == campo del fixture (SEC/EDGAR, FMP, ESEF) | **1.0000** (107/107) | **>= 0.98** | `data-engine/scripts/run_ingest_evals.py` | `ci.yml` job `evals` + [`ingest-evals.yml`](../.github/workflows/ingest-evals.yml) |
| **Ingest period_attribution_accuracy** | El periodo atribuido es el del hecho, no el del documento | **1.0000** (95/95) | **>= 0.95** | el mismo | el mismo |
| **Ingest source_attribution_accuracy** | La familia de fuente declarada es la real | **1.0000** (101/101) | **>= 0.99** | el mismo | el mismo |
| **Ingest abstention_rate** | Ausente se reporta como ausente, no como 0 | **1.0000** (189/189) | **= 1.0** | el mismo | el mismo |
| **Valuation engines** | 13 puertas deterministas sobre 8 motores: estado publicable, banda bear/base/bull, valor contra forma cerrada, probabilidades, sensibilidad, entradas ausentes declaradas, cero de deuda neta silencioso, signo del FCF negativo, routing, trazabilidad de evidencia, base ADR, y que ninguna puerta pueda omitirse | **989 checks, 0 fallos** (log del job `evals`, 2026-10-02) | cualquier fallo = exit 1 | `data-engine/scripts/run_valuation_evals.py` | `ci.yml` job `evals` |
| **Thesis release matrix** | 12 casos heterogéneos: contratos `publicable`/`insufficient_data`, ADR, unidades, FX presente/ausente/viejo/futuro, sin FCF y PDF de borrador sin valores inventados | **12/12 casos** en tests deterministas | cualquier fallo = exit 1 | `data-engine/tests/release_thesis_matrix` + `tests/unit/api/thesis-pdf-route.test.ts` | `ci.yml` (`backend` + `frontend`) |
| **LLM layers** | 12 puertas sobre 4 capas (`kpi_extraction`, `narrative`, `principles`, `debate`): schema de salida, etiquetas conocidas, confianza en rango, sin cifras alucinadas, toda afirmacion con evidencia, veredicto de debate permitido, orden de escenarios, probabilidades que suman 1, fallo de proveedor degradado y no contestado, abstention con evidencia insuficiente, capas cubiertas, controles negativos presentes | **517 checks, 0 fallos** | cualquier fallo = exit 1 | `data-engine/scripts/run_llm_evals.py` | `ci.yml` job `evals` + [`llm-evals.yml`](../.github/workflows/llm-evals.yml) |
| **Evidence contract** | Frontera `evidence.v1`: cada caso aporta candidato y fuentes y se exige la salida esperada (`accept`/`reject`) y, cuando procede, el fragmento de error esperado; dataset sintetico adversarial, no una muestra de calibracion | **39 casos** | cualquier fallo = exit 1 | `data-engine/scripts/run_evidence_evals.py` | `ci.yml` job `evals` (runner requerido) |
| **Financial semantics** | `MetricSemanticsRegistry.classify` clasifica cada caso como `beat`, `miss` u `outside_tolerance` segun lo esperado; los estados adversos son los controles: un miss no puede salir como beat | **6 casos, 6 metricas** | cualquier fallo = exit 1 | `data-engine/scripts/run_financial_evals.py` | `ci.yml` job `backend` (ultimo paso) |

Las filas sin metrica decimal (thesis matrix, LLM layers, evidence, financial) no tienen un "umbral decimal": el dataset **es** el umbral. Cada
caso lleva el valor o el comportamiento exacto que se espera, incluidas las
condiciones en las que el motor **tiene que negarse a publicar**. Un caso que
falla es un fallo, sin margen.

Por que los tres evals se ejecutan en `ci.yml` ademas de en su workflow propio:
`llm-evals.yml` esta filtrado por paths que solo miran `evals/`, el runner y los
tests, asi que un cambio en `app/llm/**` o `app/workflows/**` no lo dispara, que
es justo el codigo que esas puertas existen para vigilar. `ci.yml` no lleva
filtros: corre en cada push y cada PR.

---

## 2. Los 6 datasets

Un gate sin controles negativos es un gate que nadie ha probado que muerda. Por
eso los 4 datasets originales llevan casos escritos a mano que **deben** fallar
su puerta, y el runner falla si alguno pasa. Los dos mas nuevos controlan lo
mismo de otra forma: evidence exige la salida esperada y, cuando procede, un fragmento del error
y financial incluye estados adversos (`miss`, `outside_tolerance`) que la
puerta tiene que producir.

| Dataset | Fichero | Casos | Medidos | Controles negativos | Checks | Familia de origen |
|---|---|---:|---:|---:|---:|---|
| `rag_golden_v1` | `data-engine/evals/rag/rag_golden_v1.json` | 55 | 50 | **5** | 6 metricas sobre 34 casos respondidos + 16 de abstention | 17 documentos reales del repo (`rag_corpus_v1`), 19 chunks |
| `valuation_engines_v1` | `data-engine/evals/valuation/valuation_engines_v1.json` | 145 | 128 | **17** | 989 | 8 motores: standard_dcf, bank, insurer, reit, sotp, holding_company, pre_revenue, commodity |
| `llm_layers_v1` | `data-engine/evals/llm/llm_layers_v1.json` | 56 | 25 | **31** | 517 | 4 capas del pipeline LLM |
| `ingest_v1` | `data-engine/evals/ingest/ingest_v1.json` | 85 | 74 | **11** | 630 | 3 familias: sec (46), esef (18), fmp (21) |
| `evidence_v1` | `data-engine/evals/evidence/evidence_v1.json` | 39 | 39 | 0 (salida `accept`/`reject` exacta; el error se exige como fragmento y es opcional) | 39 | Frontera `evidence.v1` (`app.services.evidence_contract`) |
| `financial_engine_v1` | `data-engine/evals/financial_engine_v1.json` | 6 | 6 | 3 (los casos `miss`/`outside_tolerance`) | 6 | `MetricSemanticsRegistry.classify` |

Detalle de los controles negativos por dataset:

- **RAG** (`category: negative_control`, con `artifact` escrito a mano y
  `expect_gate_failure`): 5 casos que tienen que hacer caer una de las 5 puertas.
  El runner ademas falla si alguna de las 5 puertas **nunca se ejecuto** sobre
  ningun caso, que es la forma en que una puerta se vuelve decorativa sin que
  nadie lo note.
- **Valuation**: 17 casos con `expect_gate_failure`, repartidos por motor. Todos
  los motores tienen al menos 2, y `standard_dcf` tiene 13 de 13 puertas
  ejercitadas.
- **LLM**: 31 de 56 casos llevan `expect_gate_failure` (a diferencia de los otros
  tres datasets, aqui no hay categoria `negative_control`: el caso que tiene que
  fallar lleva la puerta nombrada). Los `[FAIL]` que imprime el runner **son estos
  casos**: el gate esta en verde cuando el gate muerde.
- **Ingest**: 11 controles negativos y 11 casos de "degradacion honesta" (el
  servicio se cae y lo que hay que afirmar).

---

## 3. Donde corre cada cosa

| Workflow | Job | Quando | Que ejecuta |
|---|---|---|---|
| [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | `evals` | cada push y cada PR, sin filtros | Los runners `run_rag_evals`, `run_valuation_evals`, `run_llm_evals`, `run_ingest_evals` y `run_evidence_evals` (los cinco son `required` en el bucle del job; `ci.yml` es la fuente de verdad de que runners son bloqueantes). Publica los logs `run_*_evals.log` como artefacto. |
| `ci.yml` | `backend` | cada push y cada PR | Suite completa (`pytest -n 2 --dist worksteal -m "not services" --durations=20`), gates fail-closed de `tests/test_rag_activation.py` contra Qdrant real y de cuota de Redis, y `run_financial_evals.py` como ultimo paso. ruff y pyright corren en el job `backend-lint`. |
| [`.github/workflows/coverage.yml`](../.github/workflows/coverage.yml) | `coverage` | push/PR que tocan `data-engine/**` | `run_coverage_gate.py` con `branch=True`, sin Qdrant (la medicion tiene que ser determinista). Publica `htmlcov/` y el `.coverage` como artefacto. |
| [`llm-evals.yml`](../.github/workflows/llm-evals.yml) | `llm-layer-evals` | push/PR filtrados por paths de evals | `run_llm_evals.py` + contratos, sin `requirements.txt` ni red. |
| [`ingest-evals.yml`](../.github/workflows/ingest-evals.yml) | `ingest-precision` | cada push y cada PR | `run_ingest_evals.py` + contratos de puerta y guardian de red. |

> Nota: lo que sigue explica el diseno del job `evals`. Si algun detalle (servicio Qdrant, descarga del embedder) difiere de `ci.yml`, manda `ci.yml`.

### Por que el job `evals` es un job y no pasos dentro de `backend`

- `backend` esta cerca de su `timeout-minutes: 40` (era 30; un run normal tarda ~20 min) (suite completa + ruff +
  pyright + round trip contra Qdrant). Anadirle cuatro runners, uno de ellos con
  el embedder real, haria que **todos** los PRs esperaran a los evals.
- El job necesita su propio servicio de Qdrant, su propia descarga previa del
  embedder y su propio timeout, y nada de eso tiene sentido dentro de `backend`.
- Es el mismo criterio que justifico el workflow de cobertura aparte.

### El embedder se baja FUERA del guardian de red

El harness de C1 instala un guardian que sustituye `socket.connect` y solo
permite loopback mas una lista de **nombres** de Hugging Face. La descarga real
no conecta a `huggingface.co`: `huggingface_hub` resuelve el nombre y llama a
`create_connection` con la IP (`('18.67.250.47', 443)`), que no esta en la lista
y queda bloqueada. Por eso el job `evals` **no** usa
`RAG_EVALS_ALLOW_MODEL_DOWNLOAD=1` y en su lugar tiene un paso propio que baja
`all-MiniLM-L6-v2` antes de invocar el runner (igual que
`data-engine/Dockerfile.prod`). Con el modelo en la cache, el runner arranca con
`HF_HUB_OFFLINE=1` y todo el proceso sigue siendo hermetico: **la puerta se mide
contra el pipeline real sin que el runner pueda abrir un socket a ningun sitio**.

---

## 4. Suites rapidas

```bash
cd data-engine

# Sin servicios externos (sin Docker). El marker `services` esta registrado en
# pyproject.toml, asi que esto deselecciona de verdad los tests que necesitan
# Qdrant en vez de dejar pasar un filtro vacio.
python -m pytest tests -m "not services"

# Cuanto cubrimos hoy (imprime y sale 0; no gatea)
python scripts/run_coverage_gate.py --report
```

---

## 5. Documentacion

| Documento | Que responde |
|---|---|
| [`docs/COVERAGE.md`](COVERAGE.md) | Que se mide, que se excluye y por que, los dos totales (84.27 % gateado / 81.99 % con exentos, baseline 2026-10-02), el ratchet por paquete, la exencion de `alembic` y por que `include_namespace_packages = True` no es cosmetica. |
| [`docs/FRONTEND_TESTS.md`](FRONTEND_TESTS.md) | Qué test escribir en el frontend (comportamiento con Vitest + Testing Library vs guard de texto), cómo ejecutarlos, la cobertura de `lib/` y `components/` y su trinquete. |
| [`data-engine/evals/rag/README.md`](../data-engine/evals/rag/README.md) | De donde sale el corpus del golden set, las 5 puertas del RAG, las 6 metricas y el por que de cada umbral, y que se mediria con un LLM real. |
| `data-engine/evals/llm/README.md`, `data-engine/evals/valuation/README.md`, `data-engine/evals/ingest/README.md` | **PENDIENTE**: todavia no existen. Los tres runners imprimen su cobertura por puerta, por capa/motor y por familia de fuente, que es la parte que estos README documentarian. |
| [`data-engine/scripts/run_coverage_gate.py`](../data-engine/scripts/run_coverage_gate.py) | El gate, con las 10 situaciones en las que falla cerrado. |
| [`data-engine/LOCKFILE.md`](../data-engine/LOCKFILE.md) | El lockfile (`uv.lock`) con las versiones exactas del arbol de dependencias y como regenerarlo (#765). Ruff y Pyright se fijan en el extra `dev` de `pyproject.toml`; `backend-lint` instala con `uv sync --frozen`. Las dependencias de ejecución se declaran por rango en `data-engine/requirements.txt`, cuya paridad con `pyproject.toml` vigila el job `dep-parity`. |

## Evidencia literal de las cifras RAG

Las seis cifras RAG de la tabla salen del job Evals del run 37031348481, que es
el run del head de la PR #787 (no de main), fecha 2026-10-02. Salida literal del
log (corpus de 17 documentos; 34 casos que exigen respuesta y 16 que deben
negarse, es decir 50 medidos mas controles negativos aparte):

```
METRICAS GATEABLES (RAGAS con juez determinista; sin LLM, sin red)
  faithfulness         1.000  >= 0.75  OK   (34 casos, sin cambio)
  answer_relevancy     0.760  >= 0.70  OK   (34 casos, sin cambio)
  context_precision    0.866  >= 0.70  OK   (34 casos, sin cambio)
  context_recall       1.000  >= 0.70  OK   (34 casos, sin cambio)
  abstention_accuracy  1.000  >= 1.00  OK   (16 casos, sin cambio)
  source_hit_rate      1.000  >= 0.90  OK   (34 casos, sin cambio)
```

Para comprobarlas: abrir ese job en GitHub Actions con la sesion del repo, o
volver a ejecutar `data-engine/scripts/run_rag_evals.py` en local.

---

## Puerta de deploy rapida del backend

La suite completa tarda 60-80 min en la VM (30.105 tests el 18-nov) y el job
`backend` de CI ~20 min. Para desplegar sin esperarla existe
`data-engine/scripts/deploy_gate.sh`: corre solo los tests con mordida
demostrada y los evals deterministas, en dos fases fail-closed (RAG
activation contra Qdrant vivo y contratos de cuota con Redis real, igual que
`ci.yml`) mas el subconjunto pytest:

- tests de los modulos medidos con mutacion (la lista `TARGETS` de
  `data-engine/scripts/mutation/run_mutmut.py`, fuente unica: un test nuevo
  que ejerza un modulo mutado se suma a la puerta anadiendolo ahi),
- `tests/test_mutation_gaps_*.py`,
- migraciones (`tests/test_0*.py` + cadena alembic),
- smoke de rutas (`test_multiuser_route_sweep`, `test_flow_end_to_end`,
  `test_auth_required_everywhere`, `test_redis_auth_clients`).

Subconjunto medido: 157 ficheros, 3.268 tests recogidos. Duracion medida en
la VM por el piloto sobre `a6752f18`: 11 min 28 s (3240 passed, 0 failed, host
compartido). Tras esa medicion se quitaron del subconjunto los 3 tests lentos
de `tests/test_ingest_evals_gates.py` (`test_runner_is_deterministic` 70,5 s,
`test_runner_fails_when_a_threshold_is_unreachable` 36,4 s,
`test_metrics_measure_something` 34,4 s: ~141 s), que la fase 4/4 de evals
(`run_ingest_evals`) ya cubre; se queda `test_corpus_is_declared_synthetic`.
Objetivo realista en esa VM: ~9 min (los ~5 min eran sin host compartido).

Lo que la puerta NO cubre y hay que saber: los ~379 ficheros de tests de
dinero/DCA/fiscalidad que NO tienen cobertura de mutacion medida (solo los
modulos de TARGETS la tienen) quedan FUERA del subconjunto: corren en la
suite completa y en el nightly. La puerta cubre el nucleo con mordida
demostrada; ampliar la mutacion a mas modulos de `services` (hueco
documentado en docs/testing/mutation.md) es lo que hace crecer este
subconjunto con criterio. El resto de la
suite (contratos de escaneo de fuente, `thin_routes_batchN`, rutas finas con
todo mockeado, fuzz) corre en la suite completa pre-deploy cuando haya
margen y, en cuanto aterrice, en un job nightly en schedule diario
(PENDIENTE: subir `.github/workflows/backend-nightly.yml` necesita un PAT
con scope `workflow`; contenido ya preparado).

Uso (desde `data-engine/`, con Qdrant y redis-server vivos, igual que el job
`backend` de CI):

```bash
bash scripts/deploy_gate.sh              # puerta completa (pytest + evals)
bash scripts/deploy_gate.sh --skip-evals # solo el subconjunto pytest
```

La puerta **falla cerrada** si un fichero de su lista falta (un rename no
puede adelgazarla en silencio), si falta un eval obligatorio o si RAG
activation o los contratos de cuota aparecen como `skipped`.

Nota: los hard gates de ingesta (`scripts/run_ingest_evals.py`, 78 casos)
corren aqui como eval; el wrapper pytest `tests/test_ingest_evals.py` se
elimino por duplicar ese runner dentro de la suite, y por la misma razon los
3 tests lentos de `tests/test_ingest_evals_gates.py` corren solo como eval
(fase 4/4), no en el subconjunto pytest (fase 3/4).

## Puertas para 1.000 MAU: Cerebro, tesis, accesibilidad, i18n, guards

Inventario verificado en código el 2026-12-12 (frente PWA/calidad). Lo que
ya gatea no se duplica; lo que no gatea queda declarado con su umbral y el
momento en que se mide, para que «preparado» no se confunda con «verde».

| Puerta | Umbral | Dónde corre | Estado |
|---|---|---|---|
| RAG conocimiento (producción) | recall@6 ≥ 0,80, abstención ≥ 0,85, citas verificables = 1,0, con puerta de abstención activa o falla | `data-engine/scripts/run_knowledge_eval.py` contra la biblioteca real (VM) | **Preparada, no verde**: última medición local A24 recall@6 0,875 / abstención 0,700 (corpus repo, no pipeline v2); re-medir el lunes 14 01:00 con cuota |
| Cerebro bench (80 preguntas es) | cifras inventadas = 0 en el grader determinista; juez LLM ciego solo comparativo | `data-engine/scripts/eval_cerebro_bench.py` (manual, consume cuota, para en 429) | **Preparada**: no corre en CI ni debe (cuota); corrida real pendiente de cuota |
| Tesis (dataset congelado) | todo gate declarado pasa; un gate que nunca se ejecuta = fallo | `run_offline_evals.py` vía pytest en job `backend` de `ci.yml` | Gateando |
| RAG/LLM/ingest/valuation/evidence | umbrales de las tablas de arriba | job `evals` de `ci.yml`, fail-closed | Gateando |
| Accesibilidad AA | axe: 0 violaciones serias/críticas en pantallas firmadas × escritorio/375 px y públicas/app; contraste texto ≥ 4,5:1 (token `gray-500` = `#a1a1aa`, 7,4:1); Lighthouse nota de accesibilidad ≥ 0,95 (`error`, no aviso) | barrido axe en job `browser-e2e` de `ci.yml` (en el `needs` del gate) en cada PR + `a11y-perf.yml` nocturno/manual con Lighthouse | **Bloqueante desde 2026-12-16** (orden de Nicolás): el barrido dejó de exigir el flag `E2E_A11Y_RUN` que lo confinaba al nocturno; guard `scripts/a11y-visual-gates-guard.test.mjs`. Recorrido teclado/lector/zoom 200 % sigue manual |
| Visual (páginas públicas) | 0 capturas con diff/nuevas/borradas contra la baseline de main sin aprobar en `scripts/visual-regression-allowlist.json` (allowlist caducada = fallo, trinquete decreciente) | decisión en `scripts/visual-regression-gate.mjs` (fail-closed, probada por el mismo guard); comparación en `visual-regression.yml` | **Preparada, pendiente un paso de workflow**: ese workflow aún termina la comparación en `|| true` y sale 0 sin baseline; cambiarlo exige PAT con scope `workflow` o el clic de Nicolás (parche exacto abajo). Hasta entonces avisa, no bloquea |
| i18n es/en | paridad exacta de claves (`check:i18n`), 0 literales sin traducir; sin jerga interna nueva en textos | `npm run check:i18n` + guard `scripts/i18n-internal-noise-guard.test.mjs` en `test:guards` | Gateando (baseline exacto: solo landing legal) |
| Guards frontend | bundle completo verde, descubrimiento por glob fail-closed | `npm run test:guards -- --coverage` en el job `frontend` | Las PR #8430–#8437 están integradas. Para considerar verde una revisión hace falta comprobar la ejecución de ese SHA; una fusión no acredita el resultado. |
| Backup/restore | frescura de los 4 pilares + edad del drill de restauración (`check-backup-freshness.sh` sale !=0 si un pilar está caducado o sin vigilar) | `npm run gate:backup` + preflight de `scripts/deploy.sh` y `scripts/ops/blue-green-frontend.sh`; drill completo en `restore-drill.yml` | **Bloqueante en deploy desde 2026-12-16**: sin backup validado no se despliega (escape solo `GERARAI_SKIP_BACKUP_GATE=1`, impreso en el log). El drill de CI sigue sin ser required check (workflow/billing) |
| PWA | manifest instalable, iconos/splash reales con tamaño exacto, SW sin caché autenticada, offline honesto es/en | `tests/unit/pwa/*` en la suite unitaria | Gateando en código; instalación/push reales por verificar en dispositivo |

### Pendiente de workflow para cerrar los gates a11y/visual (2026-12-16)

El token de trabajo no tiene scope `workflow`, así que estos dos pasos no se
pueden subir desde aquí; necesitan un PAT con ese scope o el clic de Nicolás
en la web de GitHub. Todo lo demás (decisión fail-closed, guard, barrido axe
en el gate de `ci.yml`, Lighthouse en `error`) ya está en el repo.

1. **Visual bloqueante** — en `.github/workflows/visual-regression.yml`, paso
   «Compara con la baseline de main (solo PR)»: quitar el `|| true` de la
   línea de `reg-cli`, sustituir el `exit 0` sin baseline por `exit 1`, y
   cerrar el paso con la decisión del repo:

   ```bash
   npx --yes reg-cli test-results/visual baseline reg-out --matchingThreshold 0.02 --thresholdRate 0.001 --json reg-out/report.json || true
   node scripts/visual-regression-gate.mjs reg-out/report.json
   ```

   (El `|| true` queda solo en reg-cli porque reg-cli sale != 0 cuando hay
   diff y aun así escribe el informe; quien decide es el script, que también
   falla si el informe no existe.) Después, exigir el check de ese workflow
   en la protección de `main`, o mover la comparación a un job de `ci.yml`
   dentro del `needs` del gate.
2. **Protección de rama** — comprobar en Settings → Branches que `main` exige
   el check «CI gate (single required check)». Sin eso, un gate en rojo
   avisa pero no impide fusionar; con eso, axe (ya dentro de `browser-e2e`)
   bloquea de verdad. Lighthouse seguirá en el nocturno/manual salvo que se
   añada `pull_request` a `a11y-perf.yml` y se exija su check: es un job de
   build de producción de ~40 min, decisión de coste, no de código.

### Gates bloqueantes sin workflow (2026-12-16)

Lo que sí se puede cerrar sin scope `workflow` ni tocar facturación de
Actions, ya en el repo y fijado por `scripts/a11y-visual-gates-guard.test.mjs`:

- `npm run gate:design` — subconjunto de guards de accesibilidad/diseño
  (contraste, foco, tap-targets, duplicados visuales, tokens). El hook
  `.githooks/pre-push` lo ejecuta cuando el push toca `app/`, `components/` o
  CSS y bloquea el push si falla; no hay variable de entorno que lo apague
  (solo `git push --no-verify`, que es una decisión visible de quien empuja).
- `npm run gate:a11y` — barrido axe completo (rutas firmadas, app y públicas)
  con `E2E_UI_RUN=1`; el mismo barrido ya corre en el job `browser-e2e` de
  `ci.yml`, dentro del `needs` del gate.
- `npm run gate:visual` — decisión visual fail-closed sobre
  `reg-out/report.json` (diff/nueva/borrada sin aprobar, informe ausente o
  allowlist caducada = exit !=0).
- `npm run gate:backup` — validación de backup; además `scripts/deploy.sh` y
  `scripts/ops/blue-green-frontend.sh --apply` la ejecutan en preflight y
  abortan antes de tocar contenedores o el alias si el backup no está
  validado. Escape de emergencia: `GERARAI_SKIP_BACKUP_GATE=1`, siempre
  impreso en el log.

Sigue pendiente solo lo que exige workflow o ajustes de GitHub: que
`visual-regression.yml` invoque `gate:visual` en vez de terminar en `|| true`
y salir 0 sin baseline, que `main` exija el check «CI gate (single required
check)» (y el de visual/restore-drill si se quieren obligatorios en PR), y
que Actions deje de estar en pending por facturación. Hasta eso, un gate en
rojo en CI avisa en la PR pero la fusión sigue siendo decisión humana; el
pre-push y el gate de deploy sí bloquean de verdad en local/VM.
