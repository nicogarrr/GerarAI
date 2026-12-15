# qa-agents — QA exploratoria con agentes LLM

Agentes que usan GerarAI **como usuarios reales** (objetivo + exploración libre) contra una
instancia local, y un vigilante determinista que anota todo lo que se rompe.

- **Motor del agente:** [browser-use](https://github.com/browser-use/browser-use) (MIT). Lee el DOM
  (sin visión), decide la siguiente acción con un LLM y la ejecuta en Chromium headless.
- **LLM:** la misma suscripción OpenCode Go que usa la app (endpoint OpenAI-compatible).
  Modelo por defecto `glm-5.3` (acepta `response_format: json_schema` de forma estable);
  respaldo `deepseek-v4-pro`. `deepseek-v4.1-flash` rechaza a ratos `json_schema`
  ("response_format type is unavailable now") y sin él contesta con su formato nativo de
  tool-calls, que browser-use no parsea.
- **Vigilante (`monitor.py`):** se engancha por CDP al mismo navegador y registra, con captura:
  errores de consola y de página, respuestas 4xx/5xx del propio host, peticiones caídas,
  texto visible con `NaN`/`undefined`/`null`/`Infinity`/`[object Object]`/`Invalid Date`,
  desborde horizontal real (ignora contenedores con scroll propio), importes de más de
  9 cifras y porcentajes de 4+ cifras.

## Personas (`personas.py`)

| slug | objetivo |
|---|---|
| `watchlist-nuevo` | usuario nuevo: watchlist con AAPL, SHEL.L y MC.PA, ordenar, ficha, borrar |
| `inversor-ibkr` | importa `fixtures/ibkr_activity.csv`, revisa posiciones, asignación y tearsheet |
| `contribuyente-irpf` | informe IRPF y Modelo 720 |
| `dca-ficha` | fichas de MSFT/AAPL: rangos del gráfico, niveles e insignias DCA, tesis, diario |
| `cerebro-chat` | tres preguntas mixtas al chat Cerebro |
| `movil-375` | recorrido completo a 375 px con emulación táctil |
| `caos` | atrás/adelante, doble clic, formularios vacíos, textos de 500+ caracteres, tickers inválidos, rutas inexistentes |

Todas comparten el usuario del bypass E2E (`e2e-browser-user`): conviene lanzar `caos` aparte,
porque lo que añade (p. ej. un ticker inventado) aparece en la watchlist de las demás.

## Uso local

```bash
# backend (APP_ENV=test, SQLite) en 8720 y frontend con bypass E2E en 3720
(cd data-engine && APP_ENV=test DATABASE_URL=sqlite:///./agentqa.db RESEARCH_AUTH_REQUIRED=true \
  RESEARCH_AUTH_SECRET=cavaai-e2e-research-secret-at-least-32-characters \
  python -m uvicorn main:app --port 8720 &)
APP_ENV=test E2E_AUTH_BYPASS=1 FMP_BACKEND_URL=http://127.0.0.1:8720 \
  RESEARCH_AUTH_SECRET=cavaai-e2e-research-secret-at-least-32-characters \
  BETTER_AUTH_SECRET=cavaai-e2e-secret-at-least-32-characters NEXT_DIST_DIR=.next-agentqa \
  npx next dev --port 3720 &
# opcional, para que las altas en watchlist terminen de analizarse:
(cd data-engine && APP_ENV=test DATABASE_URL=sqlite:///./agentqa.db dramatiq app.workers.dramatiq_app -Q default prices -p 1 -t 2 &)

pip install -r qa-agents/requirements.txt && python -m playwright install chromium
QA_LLM_API_KEY=<clave OpenCode Go> python qa-agents/run.py --base http://127.0.0.1:3720 \
  --out qa-agents/out --parallel 6 --only watchlist-nuevo,inversor-ibkr
python qa-agents/report.py qa-agents/out
```

Salida por persona en `out/<slug>/`: `findings.jsonl` (vigilante), `shots/` (capturas),
`result.json` (informe final del agente con líneas `PROBLEMA | ruta | visto | esperado`, pasos,
URLs) y `conversation/` (cada paso del LLM). `QA_PERSONA_TIMEOUT` (900 s) corta cada persona.

## CI

`.github/workflows/agent-qa.yml`, solo `workflow_dispatch` y `continue-on-error`: nunca bloquea.
Usa el secret `OPENCODE_API_KEY` (el mismo que `qa-e2e.yml`) y sube hallazgos y capturas como
artefacto. Sin secret o con el proveedor caído, el job se salta con un aviso.

### Estado de las dependencias (15-dic-2026)

El paso de instalación combinado de `agent-qa.yml` no resuelve hoy en Python
3.12: `browser-use==0.13.14` fija `typing-extensions==4.15.0`, mientras el
backend requiere `>=4.16.0` por `agent-framework-core`. Cambiar solo a
`browser-use==1.0.12` deja otro conflicto: exige `pydantic==2.14.3`, frente a
`2.14.4` del backend. Ninguno de esos conflictos se corrige relajando los
pins del backend.

Con entorno aislado, la resolución de `browser-use==1.0.12` y Playwright se
instaló y `pip-audit 2.10.1` no reportó avisos conocidos sobre las 62
distribuciones revisadas. Eso no acredita el runner: 1.0 retira
`BrowserProfile` y `BrowserSession`, y cambia los callbacks, archivos
permitidos e historial de 0.x. La [guía de migración](https://github.com/browser-use/browser-use/blob/main/MIGRATING.md)
también cambia por defecto a navegador cloud y modelo facturable. No hacer
un bump automático ni usar esos defaults. Hace falta separar los entornos,
portar el runner para Chromium local explícito y revisar el aislamiento del
nuevo motor antes de un smoke con datos sintéticos y sin credenciales reales.
Después se vuelve a auditar lo que CI vaya a ejecutar.

### Estado del upgrade a browser-use 1.0 (16-dic-2026): APARCADO

Se preparó un port completo (runner a la API 1.0, broker de LLM acotado con
ruta exacta + lista de modelos + validación de JSON + presupuesto, paso de
personas con uid dedicado y egress iptables solo a loopback, selfcheck sin
LLM que prueba el broker y el arnés en local). La revisión de seguridad lo
mantuvo en HOLD y se decidió NO aplicarlo: con el REPL de 1.0 ejecutando
Python generado por el modelo, la frontera exigida no quedaba cerrada.
La excepción de los 4 pins de browser-use 0.13.14 en
`scripts/pip_audit_gate.py` NO se renueva: su comparación es
`today > date(2026,12,18)`, así que el 18-dic inclusive aún avisa y el gate
de `qa-agents/requirements.txt` vuelve a rojo A PARTIR DEL 19-dic-2026, a
propósito, hasta que exista un port seguro. El workflow `agent-qa.yml` es
manual y no bloquea nada; no lanzarlo con secret mientras tanto.

Requisitos exactos que faltan para un futuro port seguro (salidos de la
última revisión):

1. Política de red también para IPv6 (las reglas eran solo iptables/IPv4;
   hace falta ip6tables o red sin IPv6 en el namespace del agente).
2. Egress de loopback acotado a destinos concretos, no a 127.0.0.0/8 entero
   (cualquier otro servicio local del runner quedaba al alcance del REPL).
3. Retirada de reglas solo tras verificar que no quedan procesos vivos del
   uid aislado (pkill por uid antes de borrar las reglas).
4. Prueba de la frontera real, no solo del broker: el selfcheck debe correr
   con el uid aislado y verificar EN AMBAS FAMILIAS (IPv4 e IPv6) que solo
   se alcanzan los destinos permitidos —app bajo prueba y broker, en sus
   puertos— y que cualquier otro destino falla, no solo que «fuera de
   loopback» falla.
5. `max_tokens` con tope OBLIGATORIO en el broker (hoy una petición sin
   `max_tokens` pasa sin tope).
6. Revisión del modelo de archivos: el uid aislado sigue pudiendo leer todo
   lo world-readable del runner (checkout incluido); valorar bind-mount
   mínimo o contenedor con FS propio.

Además siguen vigentes los avisos del diagnóstico: 1.0 cambia los defaults a
navegador cloud y modelo facturable (hay que forzar Chromium local, judge off
y modelo propio), no tiene `fallback_llm` ni callbacks por paso, y su REPL
no es un sandbox: cualquier clave en el proceso del agente es legible por el
código generado. El port aparcado queda como referencia de diseño; no se
mergea.

## Cómo leer los hallazgos

El agente y el vigilante **informan**; no deciden. Un hallazgo es un bug solo cuando se reproduce
con un test determinista que falla en `main`. Ruido conocido del entorno local: noticias sin
`FINNHUB_API_KEY`, buscador de tickers sin proveedor de búsqueda, MSFT servido por la fixture E2E
(`lib/e2e-market-fixture.ts`, precio y sesión fijos), logos 404 de tickers inventados.
