# Cableado anti-silos: lo nuevo nace cableado

Orden de Nicolás (2026-12-12 18:31 CET): «Revisa en todas partes que todo
este cableado». El mismo día se verificó que lo nuevo **no** nacía
cableado al Cerebro: el moat, los avisos de tesis viva, el INE o la
doctrina propia existían sin que el Cerebro (u otra superficie) los
leyera, y nada lo impedía. Este documento + el registro + el test de CI
son el mecanismo para que no vuelva a pasar en silencio.

## Piezas

| Pieza | Qué es |
|---|---|
| `data-engine/app/providers/registry.py` | Inventario de proveedores (ficha estática: cuota, cadencia, fallback, `health_key`). Ya existía. |
| `data-engine/app/providers/wiring_registry.py` | **Registro único productor → consumidores**: por productor, dónde guarda, consumidores declarados con evidencia en código, flag, licencia y estado. |
| `data-engine/tests/test_wiring_registry.py` | Puerta de CI que hace cumplir el registro (ver abajo). |
| `data-engine/app/services/macro_source_registry.py` | Registro macro que el Cerebro lee en vivo (contrato fetcher + keywords). Una fuente macro nueva entra como fila ahí. |
| `data-engine/evals/rag/official_sources_v1.json` | Manifiesto RAG de fuentes oficiales (URL, derechos, licencia, política ingest/link_only). Nada entra al corpus sin fila. |
| `data-engine/app/services/data_source_health.py` | Salud en vivo por fuente; se une a la ficha por `health_key`. `health_key=None` = pendiente de alta, declarado. |
| `data-engine/app/core/config.py` + `FLAG_ENV` en conectores | Flags. Un flag declarado en el registro debe existir en código. |

## Qué hace cumplir CI (`test_wiring_registry.py`)

1. **Alta obligatoria**: todo proveedor de `PROVIDER_INVENTORY` tiene
   exactamente una entrada en el registro de cableado; ni falta ni sobra.
2. **Consumidor real**: cada consumidor declarado aporta evidencia
   (archivo + símbolo) que existe en el repo. Si el archivo se borra o el
   símbolo se renombra (vía muerta), CI falla.
3. **Flag real**: todo flag declarado aparece en `data-engine/app`.
4. **Huecos sin silencio**: `KNOWN_GAPS` es *exactamente* el conjunto de
   productores no `cableado`, cada uno con motivo. La lista es
   decreciente: cablear un hueco obliga a retirarlo de la lista o CI
   falla; declarar un productor nuevo sin consumidor obliga a meterlo en
   la lista con motivo, a la vista.
5. `cableado` exige al menos un consumidor de **superficie**
   (valoración, tesis, Cerebro, alertas, screener, cartera, fiscalidad,
   PDF, expertos, búsqueda, notificaciones). Ingesta/API/salud prueban
   tubería, no superficie: eso es `parcial`.

Límite honesto: la evidencia es a nivel de import/referencia en código.
Prueba que hay un consumidor en código, no un recorrido UX extremo a
extremo ni que el dato llegue con cuota/flag encendidos en producción.

## Alta obligatoria de un frente nuevo (checklist)

Antes de abrir la PR de cualquier fuente, módulo o dato nuevo:

- [ ] Ficha en `PROVIDER_INVENTORY` si es proveedor externo (cuota,
      cadencia, fallback honesto, `health_key` o `None` declarado).
- [ ] Entrada en `wiring_registry.py`: fuente, almacén, consumidores de
      superficie con evidencia (archivo + símbolo), flag, licencia
      (`desconocida` explícita si no hay fuente primaria; nunca inventar
      una celda) y estado.
- [ ] Si el Cerebro debe leerlo: fila en `macro_source_registry.py`
      (macro en vivo), tool determinista, o fila en el manifiesto RAG
      con derechos — según el tipo de dato. Corpus compartido nunca con
      datos privados del usuario (`private_use`).
- [ ] Si nace tras flag apagado: estado `parcial`, flag declarado y
      motivo en `KNOWN_GAPS` con el paso que falta (deploy, encender
      flag, job, superficie).
- [ ] Si aún no tiene consumidor: estado `sin_consumidor` + motivo en
      `KNOWN_GAPS`. Se puede mergear declarado; no se puede mergear
      invisible.
- [ ] `pytest tests/test_wiring_registry.py` verde en local.

## Estado al nacer el registro (2026-12-12)

63 productores (54 proveedores + 9 módulos), 28 `cableado` con evidencia
verificada en código y 35 en `KNOWN_GAPS` con motivo (sin consumidor:
alpha_vantage, ine, marketstack, openfigi, public_deals, stooq; el
resto `parcial`: solo ingesta probada, flag apagado, PR de cableado
abierta o superficie desconocida). Celdas no probables marcadas
`desconocido`/`desconocida`, no rellenadas.

Pendiente de decisión (no es código): registrar la doctrina propia en el
manifiesto RAG (autoría/derechos), encender flags (BdE, INE, CNMV,
contraste EDGAR/Yahoo) tras deploy, y backfill tesis→v2 / news RAG.
