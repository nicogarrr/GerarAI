/**
 * Presupuestos de tiempo del lote de objetivos de analistas (servidor).
 *
 * Viven fuera de `lib/actions/analyst-targets.actions.ts` a propósito: ese
 * fichero es `'use server'` y Next solo permite exportar funciones async
 * (y tipos) desde una server action; exportar constantes desde ahí rompe
 * el build del frontend (regresión de #9096, que además arrastraba el
 * export de `getListingAnalystTargetsBatch` que importa la ruta
 * `/api/market/analyst-targets`). Este módulo no lleva directiva y puede
 * importarse desde la action y desde los tests.
 *
 * Ambos topes quedan por debajo del aborto del lote en cliente
 * (`ANALYST_TARGETS_BATCH_TIMEOUT_MS`, 8 s en analyst-targets-fetch.ts)
 * para que la respuesta llegue antes que el aborto.
 */

/** Tope por símbolo en servidor; por debajo del aborto del lote en
 *  cliente (8 s) para que la respuesta llegue antes que el aborto. */
export const ANALYST_TARGETS_REQUEST_TIMEOUT_MS = 6_000;

/** Presupuesto por fila dentro del lote: una fila lenta (p. ej. cartera,
 *  donde antes hay que resolver el listado en el master) no retiene el
 *  consenso de las demás hasta el aborto del cliente; pasado el
 *  presupuesto esa fila resuelve «no disponible» y el resto entrega. */
export const ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS = 6_500;

/**
 * Valores por grupo dentro de la ráfaga de montaje en cliente: 12 es el
 * lote medido en prod (2,66 s en paralelo, 2026-12-16) y coincide con
 * el tope de concurrencia a Yahoo del motor
 * (MAX_CONCURRENT_YAHOO_FETCHES). Una watchlist de 56 en un solo grupo
 * retenía las filas cacheadas hasta el presupuesto de la más lenta y
 * un aborto del lote tumbaba las 56; en grupos de 12 cada grupo pinta
 * o degrada por su cuenta (batchedSymbol) sin bloquear la tabla.
 */
export const ANALYST_TARGETS_BATCH_CHUNK = 12;
