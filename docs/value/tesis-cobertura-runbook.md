# Cobertura de tesis propias: de 15/48 a 48/48

Hueco P1 n.º 9 de la auditoría de código (top 10, fila 9; §2.4.6): la
cobertura de tesis propias estaba estancada en **15/48, sin re-medir desde el
2026-12-03**. Sin tesis ni valor justo, el veredicto del motor es `sin_base`
con confianza 0.

> **Las tesis son investigación, no asesoramiento financiero.** Nada de lo
> que genera este flujo es una recomendación de compra o venta.

## Estado (última medición, 2026-12-03)

`docs/value/metrics-2026-12-03.json` (`tenant.owner`):

| Métrica | Valor |
|---|---|
| Posiciones propias (`holdings_total`) | 48 |
| Con tesis publicada (`holdings_with_published_thesis`) | 15 |
| Cobertura propia | 31,3 % |
| Sin tesis publicada | 33 |

La lista exacta de **qué** 33 posiciones son esas no existe en el repo: solo
se puede producir contra la base de datos de producción. Esta PR añade el
script que la produce; no añade un `metrics-2026-12-11.json` con cifras
copiadas del 3-dic, porque eso sería inventar una re-medición.

## Paso 1 — Re-medir (solo lectura, contra Postgres de producción)

```bash
cd data-engine
python -m app.services.value_metrics 2 --universe
python scripts/missing_theses_report.py --tenant 2 --output /tmp/missing.json
```

- `value_metrics` es el contador oficial (README §3.1): posiciones abiertas
  (`quantity <> 0`, admite cortos) + watchlist por ticker, una empresa en
  ambas cuenta una vez; solo cuenta `thesis_versions.status = 'published'`
  del mismo tenant. Las `final` pendientes de aprobación no cuentan.
- `missing_theses_report.py` (nuevo en esta PR) lista cada posición sin
  tesis publicada con su última versión y su causa exacta (reutiliza
  `blocked_theses_report.classify`, que lee `valuation_basis`). Con
  `--tickers AAPL,MSFT` se acota a unos tickers; el bloque `coverage` del
  JSON y el `total_missing` siguen siendo los del tenant entero
  (`filtered_missing` es el subtotal del filtro).
- Las `final` pendientes aparecen con causa «pendiente de revisión y
  aprobación manual»: su paso es revisarlas y aprobarlas (la aprobación
  también exige insumos inferidos y versión vigente), nunca regenerarlas.
- El tenant del propietario es el `2` (mismo valor por defecto que
  `blocked_theses_report.py`).

## Paso 2 — Generar las tesis que falten (flujo propio del repo)

Por cada ticker de la lista, en orden de prioridad (primero las `final`
pendientes de revisión, luego los bloqueados por datos con causa conocida,
luego los sin ninguna versión):

1. **Generar** con el flujo propio, no a mano:
   `POST /api/thesis/generate` o `POST /api/thesis/generate-async`
   (seguimiento con `GET /api/thesis/jobs/{run_id}`). El único ejecutor
   LLM/escritura es el camino clásico `ThesisService.generate()`; el grafo
   `thesis_graph` (`resolve_company → … → draft_synthesis → source_audit →
   deterministic_red_team → assemble_candidate → approval_gate →
   persisted_thesis`) observa lo persistido y no escribe artefactos.
2. **Si el borrador sale bloqueado**, no regenerar a ciegas: la causa exacta
   está en `python scripts/blocked_theses_report.py --tenant 2` (inputs de
   valoración que faltan, consenso fuera de rango, auditoría, valoración
   parcial). Aportar el dato que falta con su fuente; un `quema_de_caja` es
   un veredicto con FCF reportado negativo, no un hueco de datos.
3. **Aprobar por un humano**: `POST /api/thesis/{ticker}/approve`. Solo se
   publica lo aprobado; el grafo no publica.
4. **Verificar**: volver a correr el paso 1. La cobertura solo sube cuando la
   tesis está `published` en el tenant del propietario.

No se publica como definitiva ninguna tesis que no se haya podido verificar
con datos reales (fuentes, valoración y riesgos). Un borrador sin verificar
sigue siendo borrador.

## Paso 3 — Publicar la nueva medición

1. Nuevo `docs/value/metrics-<fecha>.json` con los contadores frescos del
   paso 1 (el resto de bloques — experiencia, economics — se re-mide o se
   arrastra declarando su fecha, nunca se inventa).
2. `node scripts/value-scorecard.mjs --metrics docs/value/metrics-<fecha>.json`
3. `node scripts/value-series.mjs` (reescribe `series.json`; `--check` en CI
   lo exige al día).

## Qué falta para llegar a 48/48

- Acceso de lectura a Postgres de producción para correr el paso 1 (sin él,
  la lista exacta de hoy no se puede producir desde local).
- Generar y aprobar las tesis de la lista, una a una, con el flujo del
  paso 2 (exige LLM y datos de mercado de producción).
- Re-medir y publicar el `metrics-<fecha>.json` con la cifra real.

## Archivos

- `data-engine/scripts/missing_theses_report.py` — la lista exacta.
- `data-engine/tests/test_missing_theses_report_script.py` — tests con
  SQLite en memoria (mismo patrón que `test_blocked_theses_report_script.py`).
- `data-engine/app/services/value_metrics.py` — contadores oficiales
  (ya existía; esta PR lo reutiliza, no lo duplica).
- `scripts/value-scorecard.mjs`, `scripts/value-series.mjs` — score y serie
  (ya existían; esta PR no los toca).
