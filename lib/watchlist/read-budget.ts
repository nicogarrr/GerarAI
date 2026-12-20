/**
 * Presupuestos de lectura de una fila de la watchlist (y de su vista previa en Inicio).
 *
 * La página corta cada fila a los `WATCHLIST_ROW_BUDGET_MS` (3 s) y, pasado el
 * corte, la fila sale vacía con «la lectura tardó más de 3 s». Antes ese corte
 * era el ÚNICO: la cotización (Finnhub → respaldo Yahoo, hasta 5 s por símbolo
 * en frío) y la lectura de /api/watchlist/metrics (cap y PER de la propia base,
 * rápida) iban en el mismo `Promise.all`, así que una cotización lenta tiraba
 * también la capitalización y el PER que el backend ya había devuelto.
 *
 * Ahora cada lectura tiene su propio tope, por debajo del de la fila:
 * - cotización y métricas Finnhub: `WATCHLIST_QUOTE_BUDGET_MS`; si no llegan, la
 *   fila sigue con las cifras del backend y el precio sale del cierre datado
 *   (o «tardó más de…» si tampoco lo hay), marcado `quoteTimedOut`.
 * - backend: hasta `WATCHLIST_BACKEND_DEADLINE_MS` desde el inicio de la fila;
 *   si no llega, `metricsReadFailed` («no se pudo leer a tiempo»), nunca «la
 *   fuente no lo facilita».
 * Mismas reglas para todas las empresas; las lecturas cortadas siguen en vuelo
 * y calientan las cachés para la siguiente carga.
 */

import { MONITOR_CHUNK_SIZE, MONITOR_CONCURRENCY } from './monitor-read';

export const WATCHLIST_ROW_BUDGET_MS = 3000;
export const WATCHLIST_QUOTE_BUDGET_MS = 2000;
/** Margen bajo el corte de la fila para que la entrada devuelta llegue antes que él. */
export const WATCHLIST_BACKEND_DEADLINE_MS = 2800;
/**
 * Presupuesto de la petición de capitalización/PER en sí, distinto del de
 * la fila: la fila abandona a los 2,8 s de arriba y pinta el parcial
 * honesto, pero la lectura sigue en vuelo para que el backend termine el
 * cálculo y lo deje en su caché (5 min por símbolo); la siguiente carga
 * lo sirve al instante. Antes esta petición no declaraba tope y caía en
 * el global de researchRequest (15 s) MÁS su reintento tras timeout
 * (1 s + 8 s): hasta 24 s y una SEGUNDA ejecución completa por fila,
 * compitiendo por el threadpool con los lotes del monitor justo cuando
 * el backend ya iba lento (re-test 20-dic-2026: 50 de 56 sin respuesta
 * del monitor y cap/PER «el servicio tardó demasiado»). El backend midió
 * 5-9 s por ticker en frío (comentario de la ruta /metrics): un solo
 * intento de 10 s, sin reintento, cubre ese cálculo y calienta la caché
 * sin duplicarlo.
 */
export const WATCHLIST_METRICS_TIMEOUT_MS = 10_000;
/**
 * Lecturas de cap/PER en vuelo a la vez. La página lanza una por fila sin
 * tope (12 en la página visible; las 56 con orden por métrica) y cada
 * una ocupa un hilo del backend varios segundos en frío: esa ráfaga
 * saturaba el mismo threadpool que sirve los lotes del monitor y ambos
 * agotaban su presupuesto a la vez. Con tope, el resto espera en el
 * front (sin ocupar backend) y sigue calentando la caché por turnos;
 * la fila que abandona a los 2,8 s no cancela su turno.
 */
export const WATCHLIST_METRICS_CONCURRENCY = 4;
/**
 * Presupuesto de la pertenencia («Seguir» en la ficha): NO es una fila de
 * la watchlist y no hereda su corte de 2,8 s. La lectura subyacente
 * (GET /api/watchlist) tiene presupuesto rápido de 8 s en
 * researchRequest; cortarla a 2,8 s convertía una respuesta lenta pero
 * válida (motor contendido) en «Seguir no disponible · Reintentar», y el
 * reintento repetía el mismo corte. El botón vive en un slot Suspense:
 * esperar el primer intento completo no bloquea la ficha. Si ese intento
 * agota sus 8 s, se declara desconocido y el reintento manual entra con
 * la caché ya caliente por el intento abortado.
 */
export const WATCHLIST_FOLLOW_STATE_BUDGET_MS = 9000;
/**
 * Cobertura de tesis de la cabecera («tesis de X de Y valores»): lectura
 * agregada de la propia base que viaja en un slot Suspense, no bloquea la
 * tabla. Sin tope propio caía en el global de researchRequest (15 s) MÁS
 * su reintento tras timeout (1 s + 8 s), pero el slot de la página cortaba
 * a los 3 s de fila: con el backend cargado la cabecera declaraba «no
 * disponible» aunque la respuesta llegaba segundos después, y por debajo
 * quedaban hasta ~24 s de lectura duplicada compitiendo con el monitor.
 * Un solo intento de 7 s (el mismo orden que el presupuesto base del
 * monitor) y el slot espera este tope más el margen de entrega: si aun
 * así no llega, parcial honesto con reintento en la misma vista.
 */
export const WATCHLIST_THESIS_COVERAGE_TIMEOUT_MS = 7000;
/**
 * Monitor denso de la lista (valor justo, 1M/1A, rango 52s, resultados):
 * alimenta celdas por streaming, así que su espera ES el «cargando» de esas
 * celdas. Sin tope propio caía en el presupuesto global de researchRequest
 * (15 s) MÁS su reintento tras timeout (1 s + 8 s): hasta ~24 s de celdas
 * en «—»/«Cargando…» y una segunda ejecución completa del monitor en el
 * backend, que no cancela la abortada. Con este tope y sin reintento, el
 * stream resuelve a N/D («no disponible») en vez de cargar sin fin; la
 * lectura en caliente del monitor cabe de sobra (la partición inicial ya
 * lo espera solo 800 ms).
 */
export const WATCHLIST_MONITOR_TIMEOUT_MS = 7000;
/**
 * Tope de CADA intento de lote del monitor (12 símbolos): si un lote no
 * llega, se reintenta partido en dos mitades dentro del presupuesto total
 * de arriba, en vez de esperar los 7 s a una lectura todo-o-nada de la
 * lista entera y resolver todo a N/D. Un lote en caliente (caché del
 * backend) responde muy por debajo; el reintento partido solo paga cuando
 * el backend va cargado, y rescata las mitades que sí llegan.
 */
export const WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS = 3500;
/**
 * Tiempo mínimo para que merezca la pena empezar un intento de lote:
 * con menos, el intento está condenado a abortar y solo apila en el
 * backend un cálculo que nadie va a recoger (el backend no cancela lo
 * abortado). El lote resuelve fallido y entra en el parcial declarado.
 */
export const WATCHLIST_MONITOR_MIN_ATTEMPT_MS = 250;

/**
 * Presupuesto TOTAL de la lectura del monitor según el tamaño de la lista.
 *
 * El tope fijo de arriba (7 s = intento + reintento partido) solo cubre
 * UNA oleada: con concurrencia 3 y lotes de 12, una lista de 56 son 5
 * lotes en 2 oleadas. La segunda oleada ni empezaba hasta que la primera
 * resolvía (hasta 7 s con su reintento partido), pero el slot de la
 * página cortaba a los 7,5 s y pintaba «Valoración no disponible» con
 * las columnas vacías; al recargar, con la caché ya caliente por la
 * lectura abortada, todo aparecía (re-test 20-dic-2026, Watchlist 6/10:
 * 56 empresas, 10 con valoración publicable tras recargar). El corte
 * declaraba vacío lo que solo iba tarde.
 *
 * Ahora el presupuesto se deriva de la planificación real: oleadas de
 * primer intento (lotes / concurrencia) más las mismas oleadas de
 * reintento (mitades a doble concurrencia tras un fallo rápido, o el
 * mismo lote a la misma concurrencia tras un timeout: en ambos casos
 * ceil(lotes / concurrencia) oleadas). La lectura del monitor impone este
 * plazo como deadline (ningún intento empieza sin tiempo ni se pasa de
 * él) y el slot de la página espera este presupuesto más el margen de
 * entrega: si aun así no llega, es «no disponible» de verdad, con
 * reintento en la misma vista, nunca un vacío por aritmética.
 * Listas de hasta 36 símbolos conservan los 7 s de siempre.
 */
export function watchlistMonitorBudgetMs(symbolCount: number): number {
    const chunks = Math.ceil(Math.max(0, symbolCount) / MONITOR_CHUNK_SIZE);
    if (chunks === 0) return WATCHLIST_MONITOR_TIMEOUT_MS;
    const firstWaves = Math.ceil(chunks / MONITOR_CONCURRENCY);
    return Math.max(
        WATCHLIST_MONITOR_TIMEOUT_MS,
        firstWaves * 2 * WATCHLIST_MONITOR_ATTEMPT_TIMEOUT_MS,
    );
}

/**
 * Cotización extendida (pre/post-mercado) de las listas de Cartera y
 * Watchlist: es una línea complementaria por fila, no la lectura esencial.
 * Sin tope propio caía en el presupuesto global de researchRequest (15 s)
 * MÁS su reintento tras timeout (1 s + 8 s), y el lote lanzaba hasta 100
 * símbolos EN PARALELO: con el motor lento o caído, una sola carga de
 * lista apilaba hasta 200 ejecuciones de la misma lectura complementaria
 * sobre el backend que no cancela las abortadas (amplificador A11),
 * compitiendo con las lecturas esenciales de la misma pantalla. El
 * backend cachea 60 s por símbolo y su lectura en frío espera a Yahoo
 * con topes de ~3 s: 4 s por símbolo y sin reintento basta; el lote va
 * con concurrencia acotada (como el monitor) y un plazo total tras el
 * que los símbolos no empezados resuelven a null —la línea no pinta,
 * igual que ante un fallo— en vez de seguir encolando trabajo. Los que
 * sí llegaron se conservan: degradación parcial, nunca todo-o-nada.
 */
export const EXTENDED_QUOTE_TIMEOUT_MS = 4000;
/** Símbolos del lote extendido en vuelo a la vez: ni uno (serie lenta) ni 100. */
export const EXTENDED_QUOTES_CONCURRENCY = 6;
/** Plazo total del lote: pasado, no se empieza ningún símbolo más. */
export const EXTENDED_QUOTES_DEADLINE_MS = 8000;

export type BudgetedRead<T> = { value: T | null; timedOut: boolean };

/**
 * `promise` con tope de `ms`: `{ value, timedOut: false }` si llega a tiempo
 * (un rechazo se propaga, igual que sin tope) y `{ value: null, timedOut: true }`
 * si no. El temporizador se limpia siempre (no mantiene viva la instancia).
 */
export function withinBudget<T>(promise: Promise<T>, ms: number): Promise<BudgetedRead<T>> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    return Promise.race([
        promise.then((value) => ({ value, timedOut: false })),
        new Promise<BudgetedRead<T>>((resolve) => {
            timer = setTimeout(() => resolve({ value: null, timedOut: true }), Math.max(0, ms));
        }),
    ]).finally(() => {
        if (timer) clearTimeout(timer);
    });
}
