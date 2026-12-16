# Tests del frontend

Revisión GerarAI, hallazgo M2: la mayoría de `scripts/*.test.ts` leen el código
con `readFileSync` y lo validan con expresiones regulares. Eso fija **cómo está
escrito** el código, no **qué hace**: un refactor correcto los rompe y un bug
que respeta el texto los pasa. Desde este cambio hay dos tipos de test y cada
uno tiene su sitio.

## Qué test escribir

| Quieres comprobar… | Escribe | Dónde |
|---|---|---|
| Lo que ve o hace el usuario: textos, N/D, formato es-ES, errores de formulario, teclado, estados vacío/error | Test de comportamiento (Vitest + Testing Library) | `tests/unit/**/*.test.tsx` |
| Una función pura de `lib/` (cálculo, formato, etiquetas) | Test que importa la función y comprueba su resultado. Vale `node --test` (patrón actual) o Vitest | `scripts/*.test.ts` o `tests/unit/**/*.test.ts` |
| Una **política de código** que no se ve renderizando: «sin `use client` aquí», «este fichero no importa X», «el CSS reserva el alto con este atributo» | Guard de texto (regex) | `scripts/*.test.ts` |

Regla: si el test se puede escribir importando el código real, no se escribe
con regex. Un guard de texto solo es la opción buena cuando lo que se protege
**es** el texto.

## Cómo se ejecutan

```bash
npm run test:unit        # Vitest: tests/unit/**
npm run test:coverage    # Vitest + cobertura v8 (falla si baja del suelo)
npm run test:guards      # bundle node --test de scripts/*.test.{ts,mjs}
npm run test:guards -- --coverage   # lo mismo, dejando coverage/frontend/guards.lcov
npm run coverage:summary # tabla: Vitest, guards y unión por lib/ y components/
```

Un fichero concreto: `npx vitest run tests/unit/components/PortfolioSummary.test.tsx`.

`test:guards` exige el entorno completo (Node >= 22, `npm ci` hecho y
`git`/`python3`/`bash` en el PATH): una parte del bundle es dinámica
—importa typescript/react/better-auth/eslint, renderiza componentes o lanza
esas herramientas— y sin eso decenas de guards mueren al cargar contando
como fallos de producto. El runner lo comprueba antes de ejecutar nada
(preflight fail-closed en `scripts/run-guards.mjs`) y dice el arreglo en
una línea en vez de listar cada guard caído.

## E2E de flujos de usuario (navegador real)

La suite `e2e/user-flows/` recorre la app en Chromium de verdad (sign-in,
watchlist, ficha, cartera con CSV IBKR, impuestos, alertas, 404 y Cerebro con
LLM simulado), en escritorio 1280x800 y móvil 375x812, comprobando que no haya
errores de consola, 4xx/5xx inesperados, desborde horizontal ni
`NaN/undefined/null/[object Object]` visibles. Un solo comando la levanta
TODA y la ejecuta:

```bash
npm run test:e2e:flows
```

El runner arranca él mismo los dos servidores (webServer de
`playwright.config.ts`): el backend FastAPI en `127.0.0.1:8100` con una SQLite
nueva (`data-engine/cavaai_ui_e2e.db`) y `SCREENER_QUOTE_VENDOR=offline`, y el
frontend Next en `127.0.0.1:3100` con `APP_ENV=test` y bypass de auth e2e. No
hace falta red externa ni claves. Antes del primer test,
`e2e/global-setup.ts` compila en serie cada ruta (sin ese
calentamiento, la primera compilación de `next dev` cae dentro de los tests).

Requisitos locales (los mismos que el workflow
`.github/workflows/user-flows-e2e.yml`, que corre la suite en cada PR y push a
main fuera del gate principal, pero devuelve fallo si una prueba falla o
se omite, o si falta algún caso de la matriz de idioma y pantalla):

- Node 22 y `npm ci` hecho.
- Python **3.12** (`requires-python = ">=3.12,<3.13"`; con 3.10 el backend
  ni siquiera importa: `datetime.UTC` no existe) con
  `pip install -r data-engine/requirements.txt`. Si el intérprete del PATH no
  es el del venv, expón `PYTHON_BIN=/ruta/al/python`.
- Navegador: `npx playwright install chromium`.
- Memoria: el trio uvicorn + `next dev` + Chromium necesita ~4 GB libres; en
  máquinas de 2 GB el OOM killer tumba `next dev` a mitad de calentamiento.
- Para reproducir CI, usa MongoDB 7 (`MONGODB_URI`) y Redis 7
  (`E2E_REDIS_URL`) locales y desechables. El flujo de inicio de sesión crea
  una cuenta de prueba. Nunca apuntes las pruebas a datos reales.

La matriz de seguimiento comprueba `/watchlist` en escritorio y móvil con
navegador `es-ES`: sin cookie exige «Mi lista de seguimiento» y `lang=es`;
con la preferencia inglesa exige «My watchlist» y `lang=en`. El otro caso
inglés comprueba la ficha de MSFT. Solo ES recorre el alta, orden y baja
de símbolos. Ambas variantes usan un icono de prueba en lugar del de FMP,
sin simular la API de seguimiento. Para exigir el mismo resultado que CI
en una terminal Bash con las dependencias de prueba listas:

```bash
export CI=true E2E_UI_RUN=1 E2E_USER_FLOWS=1
export PLAYWRIGHT_JSON_OUTPUT_FILE="$(mktemp)" PLAYWRIGHT_HTML_OPEN=never
npx playwright test e2e/user-flows --workers=1 --reporter=line,html,json &&
  node scripts/check-user-flows-report.mjs "$PLAYWRIGHT_JSON_OUTPUT_FILE"
```

El informe debe proceder de esa ejecución. Ni un informe vacío ni una
prueba reintentada tras fallar cuentan como una pasada limpia.

Puertos, BD y demás valores se cambian por entorno sin tocar los specs
(`E2E_UI_URL`, `E2E_UI_BACKEND_URL`, `E2E_UI_DATABASE_URL`, `E2E_REDIS_URL`,
`PYTHON_BIN`): ver `e2e/fixtures/e2e-env.ts`. La suite API
(`npm run test:e2e`, sin navegador) usa `E2E_RUN=1` y el backend en
`127.0.0.1:8101`.

## Cómo escribir un test de componente

- Importa el componente real con el alias `@/` y renderízalo con `render()`.
- Busca por **rol y texto accesible** (`getByRole('button', { name: 'Guardar Inversión' })`,
  `getByLabelText('Cantidad')`), no por clases ni por `data-testid`, salvo que no haya otra forma.
- Simula solo los bordes: server actions (`@/lib/actions/*`), `next/navigation`,
  `sonner`. Nunca el código que estás probando. Ejemplo en
  `tests/unit/components/AddTransactionButton.test.tsx`.
- Para valores con formato usa las funciones de `lib/format.ts` en el esperado, o una
  regex tolerante a espacios duros: `Intl` mete U+00A0/U+202F.
- Debounces y timeouts: `vi.useFakeTimers()` + `vi.advanceTimersByTimeAsync(ms)` dentro de `act`.
  Ejemplo en `tests/unit/components/TickerSearchInput.test.tsx`.
- Comprueba que el test muerde: rompe a mano el comportamiento (p. ej. quita el
  `noData ? NA :`) y el test tiene que ponerse rojo.
- jsdom no tiene layout. Lo que dependa de geometría real (scroll, anchos, móvil) va a
  `e2e/` con Playwright.

Los polyfills mínimos de jsdom (`scrollIntoView`, `ResizeObserver`, pointer capture) están
en `tests/unit/setup.ts`.

## Cobertura

Se mide **todo** `lib/`, `components/` y `middleware.ts`; lo que ningún test
importa cuenta como 0 %. Línea base (27-oct-2026):

| Ámbito | Vitest | Guards `node --test` | Unión |
|---|---|---|---|
| `lib/` | 1,50 % | 49,84 % | 50,18 % |
| `components/` | 4,11 % | 1,25 % | 4,96 % |
| `middleware.ts` | 100 % | 0 % | 100 % |
| Total (12.014 líneas, 445 ficheros) | 2,71 % | 28,43 % | 30,31 % |

Lectura: los guards que importan funciones de `lib/` ya ejecutan la mitad de `lib/`; los
componentes casi no tienen tests que los rendericen (≈5 %). Ahí está el trabajo.

- El **trinquete que bloquea CI** son los `thresholds` de `vitest.config.mts` (cobertura de
  los tests de Vitest). Se fijaron con lo medido y solo se suben: cuando un PR añade tests,
  sube el suelo en el mismo PR.
- La tabla de unión la imprime CI en el resumen del job `Frontend quality` y se publica como
  artefacto `frontend-coverage`. Es informativa.
- La tabla que imprime `node --test --experimental-test-coverage` en el log («all files 92 %»)
  **no** es la cobertura del frontend: solo cuenta los ficheros que algún guard llegó a
  cargar. La cifra honesta es la de `coverage:summary`.
- Si el informe de ficheros sin cubrir no puede transformar un fichero (p. ej. uno que
  importa `server-only`), Vitest avisa en el log («Failed to parse … Excluding it from
  coverage») y ese fichero queda fuera del denominador. Medido: 1 fichero
  (`lib/research/assistant-client.ts`).

## Migrar un guard de regex

1. Escribe el test de comportamiento que cubre la misma intención.
2. Comprueba que falla si rompes el comportamiento.
3. Borra del guard las aserciones que ahora cubre el test (o el guard entero) y deja un
   comentario apuntando al test nuevo. Lo que sea política de código se queda.

Ya migrados: `OnlineBanner`, `PortfolioSummary` (N/D sin base de coste),
`TickerSearchInput` (debounce, error ≠ sin resultados, respuestas tardías, teclado),
`AddTransactionButton` (validación sin submits silenciosos, divisa por sufijo, envío),
`ErrorBoundary` y `middleware.ts` (redirección sin cookie, bypass E2E, matcher). El guard
`scripts/middleware-guard.test.ts` se mantiene de momento como red adicional.

### Auditoría 2026-12-14: censo y primer lote

Censo de `scripts/*.test.{ts,mjs}` en main: **732 ficheros**, de los que
**638 leen el código con `readFileSync`** y lo comprueban como texto. De esos
638, 426 no importan nada de la app (solo texto) y 216 mezclan lectura de
fuente con algún import; 82 ficheros son de comportamiento puro y 8 son de
otra cosa (configuración de checks). 187 guards leen solo ficheros que algún
test de Vitest ya importa, así que ahí está el filón de redundancia: el guard
re-fija en el fuente lo que el test renderizado ya comprueba en el DOM, y se
rompe con cualquier refactor de diseño aunque el comportamiento no cambie.
Dos de los guards de este lote ya estaban en rojo en main por eso
(`inicio-hero-money`, `portfolio-unknown-return`).

Criterio del lote: solo se convierte/borra un guard si la misma intención
queda comprobada ejecutando el código (render o función pura) en Vitest, o si
es geometría pura y la cubre el e2e de móvil. No se tocan los guards de
política real: avisos en ámbar/amarillo, navegación, seguridad, accesibilidad
ni los que fijan ausencia de copy/ruido. Tampoco los cuyo test de
comportamiento está en rojo por otra causa (p. ej. `news-section-clean` y los
de `MoversTable`: su Vitest falla hoy por un mock de `next/headers`
incompleto; convertirlos antes de arreglar eso sería perder la red).

Convertidos en este lote (8 guards, 119 líneas de regex fuera; el bundle pasa
de 732 a 724 ficheros y de 638 a 630 con `readFileSync`):
`mobile-emptystate-breakwords`, `toaster-position`, `inicio-hero-money`,
`company-metric-grid`, `portfolio-unknown-return`,
`insider-tranche-note-wrap`, `guard-gems-nombres-legibles` y
`propicks-tarjetas-formato`. Cada test nuevo lleva un comentario «Antes:
scripts/…» apuntando al guard que sustituye.
