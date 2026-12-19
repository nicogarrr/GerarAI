# Matriz de QA local por ruta y operación

La matriz sale del árbol de App Router y del `paths` de `data-engine/openapi.json`. No declara probadas las páginas que simplemente existen ni las operaciones documentadas que aún no tienen prueba. Incluye cuatro celdas por plantilla web (ES/EN × 320/1200), los métodos explícitos de los handlers Next y cada método por ruta OpenAPI de FastAPI. No expande comodines, no suma HEAD/OPTIONS implícitos y no cuenta como destinos independientes los slots o las intercepciones; los informa aparte. No sustituye las suites actuales de Vitest, Pytest ni Playwright.

## Corrida local aislada

Usa un checkout desechable, sin archivos `.env`, con `npm ci`, los extras de test de `data-engine` y Chromium de Playwright instalados **antes** de aislar la red. Los comandos no usan ninguna cuenta, clave ni datos reales. En Linux con bubblewrap, ejecuta el build y todos los procesos dentro de una red sin salida (solo loopback):

```sh
node scripts/qa/run-matrix.mjs > /tmp/qa-inventario.json
node --test scripts/qa/matrix.test.mjs
bwrap --unshare-net --bind / / --proc /proc --dev-bind /dev /dev --die-with-parent \
  python scripts/qa/local-matrix.py --backend-only > /tmp/qa-fastapi.json
bwrap --unshare-net --bind / / --proc /proc --dev-bind /dev /dev --die-with-parent \
  python scripts/qa/local-matrix.py --build > /tmp/qa-build.json
```

`--build` ejecuta `npm run build`, arranca el servidor standalone de la build, comprueba la versión en `/api/health` y corre Chromium y HTTP contra servicios locales. Si un runner tiene límite de tiempo, hazlo en un entorno Linux que permita terminar el build; un timeout de arranque no equivale a una suite verde ni a una regresión de producto. Usa `--caddy /ruta/al/binario/caddy` junto a `--build` para montar también el Caddyfile versionado con listeners y upstream de loopback (necesario para acreditar los 404 de `/l` y `/t` en el perímetro; un 404 de Next solo no prueba ese arreglo: las ocho celdas quedan `not-run` y el recibo distingue `caddy` verificado de `next-direct`). `--case-prefix 'page:/empresa'` permite reducir la pasada y deja fuera el resto sin imputar resultados. `--dev-smoke` usa `next dev`: su informe se etiqueta distinto y no se considera evidencia del build. Next puede regenerar `AGENTS.md` y `tsconfig.json` en ese checkout desechable; no cometas ese ruido.

Añade al índice los archivos nuevos que forman parte del candidato. El recibo registra `baseSha` y `sourceTree` por separado; este último se calcula sobre los archivos efectivos, incluido el candidato. La suite de build comprueba esa identidad antes y después de compilar y antes de acreditar resultados.

El lanzador abre SQLite nuevo con datos sintéticos, reloj fijo, sin workers, proveedores ni notificaciones. Los procesos escuchan en `127.0.0.1`; al cerrar se descarta la base. El navegador aborta solicitudes fuera del origen y el runner HTTP no sigue redirecciones a terceros. El lanzador se niega a arrancar fuera de una red con solo loopback; las variables de proxy bajo el lanzador no sustituyen esa frontera. No se usan el pool, Redis, contador de cuotas o almacenamiento de producción; liveness no es una prueba de readiness, colas ni restauración.

## Cerrar la cobertura pendiente

`rows` distingue `not-run`, `pass` y `fail`. Una fila sin `fixture` queda en cabeza del inventario; `not-run` con `fixture` significa que esta pasada no la ejecutó. El alcance es **esta matriz**, no la unión con QA históricos o ejecuciones manuales. `pass` solo afirma las aserciones de esa fixture, no todas las variantes de la ruta. Los IDs incluyen superficie, plantilla y método o idioma/ancho. Si aparece una fila nueva sin fixture, primero registra el caso sintético y su aserción (estado, cuerpo, foco o variante), no un sondeo genérico de 200. El runner devuelve código no cero si falla alguna fixture; no convierte una prueba ausente en una prueba aprobada.

Primera tanda: respuesta y procedencia para las dos cuotas de Plan, sondas de vida y 404 públicos accesibles sin JavaScript. La siguiente tanda empieza con las rutas privadas que quedaron fuera del informe: ProPicks/estrategias, tesis de ficha, asistente y noticias de investigación. Requiere una cuenta sintética aprobada y sesión normal de Better Auth en Mongo desechable, y datos sembrados bajo su propio tenant. No habilites el bypass de desarrollo en el build. Sin ese setup, una página de acceso, un error de backend o un shell sin fixture no prueban la vista. Continúa por operaciones no ejecutadas, primero las que afectan a importes, pérdida de datos y estados de error; cada alta/edición usa una base desechable y nunca se ejecuta contra un dominio real.

## Después de un despliegue autorizado

Esta herramienta solo acepta orígenes HTTP de loopback y no despliega. Primero verifica en el servicio publicado que frontend, backend y configuración de Caddy corresponden al corte que contiene cada arreglo. Repite allí las lecturas seguras y las comprobaciones visuales aprobadas, registra el corte efectivamente servido, y deja escrituras y fallos simulados en local. Un merge o un build local no acreditan la versión publicada.
