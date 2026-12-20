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

/**
 * Consensos en vuelo a la vez en servidor, entre TODOS los lotes de la
 * instancia. El cliente trocea en grupos de 12, pero los grupos montan a
 * la vez (una cartera de 56 son 5 lotes en paralelo) y cada lote lanzaba
 * sus 12 lecturas sin tope: hasta 56 peticiones simultáneas al motor,
 * compitiendo por su threadpool con el monitor y las métricas de la
 * misma pantalla, y las filas tardías agotaban su presupuesto de lote
 * en cola del backend (error de consenso en filas sueltas). Con tope, el
 * resto espera en el front sin ocupar backend; el presupuesto de fila
 * sigue corriendo en cola y quien llega a su turno sin margen útil
 * resuelve «no disponible» sin lanzar la lectura. 6 = mitad del grupo
 * cliente: dos oleadas caben en el presupuesto de fila medido en prod
 * (2,66 s el grupo de 12 en caliente).
 */
export const ANALYST_TARGETS_CONCURRENCY = 6;
