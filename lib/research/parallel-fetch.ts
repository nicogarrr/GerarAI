/**
 * Agregacion de lecturas de la ficha de research.
 *
 * El problema que resuelve: la ficha era una cadena de `await` secuenciales
 * (snapshot -> market -> watchlist -> workspace de la vista). Con N llamadas y
 * latencia L el tiempo de pared era N x L, y nada de eso era dependencia de
 * datos: el watchlist no depende del snapshot, y el workspace de la vista se
 * pide por `ticker`, que ya se conoce antes de resolver el snapshot.
 *
 * Dos primitivas:
 *  - `launchResearchBatch`: lanza N lecturas a la vez y devuelve el lote. El
 *    reloj empieza AQUI, no al resolver: ese detalle es lo que hace que el
 *    presupuesto cubra el tiempo real ya consumido.
 *  - `settleResearchBatch`: las resuelve con `allSettled` (nunca `all`). Un 503
 *    de un widget lateral degrada a N/D con motivo en vez de tumbar la pagina.
 *
 * Sin dependencias a proposito: el guard y los tests lo importan tal cual,
 * sin loader ni alias.
 */

/**
 * Techo de la funcion en produccion: `vercel.json` declara
 * `"app/(root)/research/**": { "maxDuration": 60 }`. El guard falla si este
 * numero se desincroniza de ahi, asi que el presupuesto nunca es una constante
 * inventada.
 */
export const RESEARCH_RENDER_MAX_DURATION_MS = 60_000;

/**
 * Presupuesto que la pagina gasta en el lote de lecturas en paralelo.
 *
 * No es el techo: es lo que dejamos a la funcion. El resto (60s - 12s) es
 * margen para el render de React, el streaming de la respuesta y un pico de
 * latencia del borde. Eran 20 s y la pestaña Valoración de ASTS se quedaba
 * en «Cargando…» más de 20 s al pulsar la pestaña (la URL directa sí
 * entraba, porque loading.tsx streamea): ninguna sección puede retener su
 * esqueleto tanto. 12 s con reintento automático dentro del mismo
 * presupuesto (primer intento capado, ver settleResearchBatch) cubre el
 * arranque en frío —falla rápido o tarda y el reintento entra caliente—
 * y pasado eso degrada a aviso inline con Reintentar, no a espera eterna.
 *
 * Ojo: 12 s es MENOR que el timeout de las lecturas que envuelve (15 s el
 * global de lib/research/client.ts, 12 s solo thesis-scenarios, 30 s
 * snapshot/métricas) y el arranque en frío del motor ronda los 10 s
 * (documentado en client.ts). Con el motor frío, una lectura sana que
 * responde a los 13-15 s se declaraba «timeout» a los 12 y la sección
 * salía en error aunque el dato ya venía de camino; encima el reintento
 * automático se lanzaba a los 8 s sobre la lectura aún en vuelo,
 * duplicando el fan-out del workspace (tesis: 6 sublecturas) contra el
 * mismo pool saturado y empujando a los módulos vecinos fuera de su
 * presupuesto. Por eso el presupuesto es blando para lo ya en vuelo:
 * ver RESEARCH_INFLIGHT_GRACE_MS.
 */
export const RESEARCH_RENDER_BUDGET_MS = 12_000;

/**
 * Gracia para una lectura que sigue EN VUELO al agotarse el presupuesto.
 *
 * Abandonarla no ahorra nada: el backend no cancela el trabajo abortado
 * y el usuario acaba pulsando Reintentar, que relanza la página entera.
 * Esperar un poco más a la promesa original (sin lanzar trabajo nuevo)
 * convierte el error en dato cuando el motor solo estaba frío. La
 * gracia efectiva es min(este techo, presupuesto/2): con el presupuesto
 * de ficha son 6 s (total 18 s, bajo el techo de 60 s y cerca del
 * timeout global de 15 s de las lecturas); con presupuestos pequeños de
 * test/panel escala sola y no convierte un corte de 60 ms en 6 s.
 */
export const RESEARCH_INFLIGHT_GRACE_MS = 6_000;

/**
 * Techo histórico del primer intento cuando hay reintento. Ya NO capa una
 * lectura en vuelo (eso duplicaba trabajo, ver arriba): se conserva
 * exportado por compatibilidad de importadores.
 */
export const RESEARCH_FIRST_ATTEMPT_MS = 8_000;

/** Espera entre el fallo transitorio y el reintento automático. */
export const RESEARCH_RETRY_DELAY_MS = 400;

/** Una lectura del lote. `run` recibe el signal del presupuesto. */
export type ResearchTask<T> = {
  /** Clave estable: es la etiqueta que sale en la telemetria y en los avisos. */
  key: string;
  run: (signal: AbortSignal) => Promise<T>;
};

/** Resultado de una lectura: o el valor, o el motivo por el que se degrado. */
export type ResearchSettled<T> =
  | { key: string; ok: true; value: T }
  | { key: string; ok: false; reason: string; error?: unknown };

/** Lote en vuelo: las promesas ya existen, solo falta recogerlas. */
export type ResearchBatch<T> = {
  /** Signal que aborta TODAS las lecturas del lote al agotarse el presupuesto. */
  signal: AbortSignal;
  /** Numero de lecturas lanzadas (diagnostico y tests). */
  size: number;
  settle: () => Promise<ResearchSettled<T>[]>;
};

/** Motivo legible de un fallo: timeout, cancelacion o mensaje del backend. */
export function researchFailureReason(error: unknown): string {
  if (error instanceof DOMException && error.name === 'TimeoutError') return 'timeout';
  if (error instanceof DOMException && error.name === 'AbortError') return 'abort';
  if (typeof error === 'object' && error !== null) {
    const message = (error as { message?: unknown }).message;
    if (typeof message === 'string' && message) return message;
  }
  return String(error);
}

/**
 * Lanza las lecturas del lote de inmediato y devuelve el handle.
 *
 * Todas reciben el mismo `signal`: si alguien aborta (el presupuesto, o el
 * caller) ninguna se queda colgada sola. El drenaje de rechazos se adjunta en
 * CREACION porque un rechazo temprano, si el consumidor se engancha despues,
 * se convierte en `unhandledRejection` (mismo motivo que `drainRejection`).
 */
export function launchResearchBatch<T>(
  tasks: ResearchTask<T>[],
  budgetMs: number = RESEARCH_RENDER_BUDGET_MS,
): ResearchBatch<T> {
  const controller = new AbortController();
  // Sin unref a proposito (ver settleResearchBatch): el abort tiene que
  // dispararse aunque el resto del event loop este ocioso.
  const timer = setTimeout(
    () => controller.abort(new DOMException('presupuesto agotado', 'AbortError')),
    budgetMs,
  );
  const entries = tasks.map((task) => {
    const promise = task.run(controller.signal);
    // Drenaje EN CREACION: el lote puede quedarse sin recoger si el render se
    // corta antes (rama master-miss). `settle()` adjunta su propio manejador,
    // pero llega mas tarde, y un rechazo en esa ventana es un
    // `unhandledRejection` que tumba el proceso.
    void promise.catch(() => null);
    return { key: task.key, promise };
  });
  return {
    signal: controller.signal,
    size: entries.length,
    settle: async () => {
      try {
        return await settleResearchBatch(entries);
      } finally {
        clearTimeout(timer);
      }
    },
  };
}

/**
 * Resuelve el lote con `allSettled`: si K de N fallan, los N-K valores siguen
 * usables y los K degradan a N/D CON motivo. Nunca lanza.
 *
 * Un `Promise.all` naked convertia un 503 de un widget lateral en una pagina en
 * blanco; esto es exactamente lo que sustituye.
 */
export type ResearchEntry<T> = {
  key: string;
  promise: Promise<T>;
  /**
   * Relanza la lectura UNA vez si el primer intento FALLA por causa
   * transitoria (5xx/429/red/timeout del cliente). Sin esto, un panel que
   * fallaba en frío (TIR de ASTS) solo se recuperaba pulsando
   * «Reintentar» a mano, aunque el segundo intento —ya caliente— entraba
   * siempre. El reintento vive DENTRO del mismo presupuesto.
   *
   * Nunca se relanza sobre una lectura aún en vuelo: agotar el
   * presupuesto no es un fallo, es lentitud, y relanzar duplica el
   * fan-out contra el motor frío (amplificador A11). Lo en vuelo recibe
   * la gracia de RESEARCH_INFLIGHT_GRACE_MS sobre la promesa original.
   */
  retry?: () => Promise<T>;
};

/** ¿Merece reintento automático? Solo transitorios: un 4xx no se arregla solo. */
export function isTransientResearchFailure(error: unknown): boolean {
  if (error instanceof DOMException && (error.name === 'TimeoutError' || error.name === 'AbortError')) return true;
  if (typeof error === 'object' && error !== null) {
    const { code, statusCode, status, message } = error as {
      code?: unknown; statusCode?: unknown; status?: unknown; message?: unknown;
    };
    if (code === 'EXTERNAL_API_ERROR') return true;
    const httpStatus = typeof statusCode === 'number' ? statusCode : typeof status === 'number' ? status : null;
    if (httpStatus !== null) return httpStatus >= 500 || httpStatus === 429;
    if (typeof message === 'string') {
      return /\b(429|502|503|504)\b|timeout|timed out|fetch failed|ECONN|network|rate.?limit/i.test(message);
    }
  }
  return false;
}

type Attempt<T> =
  | { ok: true; value: T }
  | { ok: false; deadline: true }
  | { ok: false; deadline: false; error: unknown };

async function attemptWithin<T>(promise: Promise<T>, ms: number): Promise<Attempt<T>> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<'deadline'>((resolve) => {
    // Sin unref a proposito: el temporizador del presupuesto TIENE que
    // dispararse. Con unref, un lote cuya unica lectura esta colgada deja
    // el event loop vacio y el presupuesto no llega a expirar nunca.
    timer = setTimeout(() => resolve('deadline'), ms);
  });
  try {
    const result = await Promise.race([
      promise.then((value) => ({ ok: true, value }) as const),
      timeout,
    ]);
    if (result === 'deadline') return { ok: false, deadline: true };
    return { ok: true, value: result.value };
  } catch (error) {
    return { ok: false, deadline: false, error };
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Resuelve UNA entrada con su presupuesto y su reintento. Es la unidad que
 * cada sección de la ficha espera: antes `viewData` esperaba el lote entero
 * (`rest`), así un módulo ya listo (insiders) quedaba en esqueleto hasta que
 * el más lento de la pestaña agotaba presupuesto+gracia (18 s) o fallaba.
 */
export async function settleResearchEntry<T>(
  entry: ResearchEntry<T>,
  budgetMs: number = RESEARCH_RENDER_BUDGET_MS,
): Promise<ResearchSettled<T>> {
  const startedAt = Date.now();
  // El primer intento dispone del presupuesto entero: caparlo a 8 s
  // para «dejar sitio» al reintento lanzaba el duplicado sobre la
  // lectura en vuelo justo cuando el motor estaba frío.
  const first = await attemptWithin(entry.promise, budgetMs);
  if (first.ok) return { key: entry.key, ok: true, value: first.value };
  if (first.deadline) {
    // Sigue en vuelo: gracia sobre la promesa ORIGINAL, sin trabajo
    // nuevo. Si aun así no llega, timeout honesto de la sección.
    const graceMs = Math.min(RESEARCH_INFLIGHT_GRACE_MS, Math.floor(budgetMs / 2));
    const graced = graceMs > 0
      ? await attemptWithin(entry.promise, graceMs)
      : first;
    if (graced.ok) return { key: entry.key, ok: true, value: graced.value };
    return graced.deadline
      ? { key: entry.key, ok: false, reason: 'timeout' }
      : { key: entry.key, ok: false, reason: researchFailureReason(graced.error), error: graced.error };
  }
  const retryable = isTransientResearchFailure(first.error);
  const remaining = budgetMs - (Date.now() - startedAt) - RESEARCH_RETRY_DELAY_MS;
  if (!entry.retry || !retryable || remaining <= 0) {
    return { key: entry.key, ok: false, reason: researchFailureReason(first.error), error: first.error };
  }
  await new Promise((resolve) => setTimeout(resolve, RESEARCH_RETRY_DELAY_MS));
  let secondPromise: Promise<T>;
  try {
    secondPromise = entry.retry();
  } catch (error) {
    return { key: entry.key, ok: false, reason: researchFailureReason(error), error };
  }
  void secondPromise.catch(() => null);
  const second = await attemptWithin(secondPromise, remaining);
  if (second.ok) return { key: entry.key, ok: true, value: second.value };
  return second.deadline
    ? { key: entry.key, ok: false, reason: 'timeout' }
    : { key: entry.key, ok: false, reason: researchFailureReason(second.error), error: second.error };
}

export async function settleResearchBatch<T>(
  promises: Array<ResearchEntry<T>>,
  budgetMs: number = RESEARCH_RENDER_BUDGET_MS,
): Promise<ResearchSettled<T>[]> {
  // El presupuesto se aplica ENTRADA POR ENTRADA, no al lote entero: una
  // lectura lenta no puede tirar abajo una que ya ha respondido. Si una
  // colgada deploma tambien a la rapida, el "N-K valores se usan" es mentira.
  return Promise.all(promises.map((entry) => settleResearchEntry(entry, budgetMs)));
}

/**
 * Valor de una entrada del lote, o `fallback` si fallo o no estaba.
 *
 * Es el punto donde "degradar a N/D" se hace explicito: la pagina llama a
 * `pick(...)` con el estado vacio honesto de cada panel, nunca con un valor
 * inventado. `reason` sale por separado para poder mostrarlo.
 */
export function pick<T>(
  settled: ResearchSettled<T>[],
  key: string,
  fallback: T,
): T {
  const found = settled.find((entry) => entry.key === key);
  if (!found || !found.ok) return fallback;
  return found.value;
}

/** Motivos de degradacion del lote, por clave. Para la aviso de la pagina. */
export function degradedReasons<T>(settled: ResearchSettled<T>[]): Array<{ key: string; reason: string }> {
  return settled
    .filter((entry): entry is { key: string; ok: false; reason: string } => !entry.ok)
    .map((entry) => ({ key: entry.key, reason: entry.reason }));
}

/**
 * Parte las lecturas de la vista activa en la de ENTRADA y el resto.
 *
 * La pagina solo necesita la de entrada antes de devolver su arbol (decide el
 * BackendOffline y pinta la primera seccion); las demas las recoge cada
 * seccion diferida (`<DeferredResearchSection>`) dentro de su <Suspense>. Antes
 * se esperaba al lote entero: la pagina tardaba lo que la lectura MAS LENTA de
 * la pestana, aunque sus secciones ya hacian streaming.
 *
 * Mismo presupuesto por entrada que `settleResearchBatch`, con el reloj de cada
 * lectura desde que se lanzo; nada se relanza ni se descarta. `rest` nunca
 * rechaza (settle no lanza) y lleva ya un manejador, asi que no hay rechazo
 * sin manejar si ninguna seccion llega a consumirlo.
 */
export function splitSettleByEntry<T>(
  tasks: Array<ResearchEntry<T>>,
  entryKey: string | undefined,
  budgetMs: number = RESEARCH_RENDER_BUDGET_MS,
): {
  entry: Promise<ResearchSettled<T>[]>;
  rest: Promise<ResearchSettled<T>[]>;
  /** Cada lectura por su clave: la sección espera SOLO la suya, no el lote. */
  byKey: Map<string, Promise<ResearchSettled<T>>>;
} {
  // Una sola resolución por tarea (reintento incluido): entry/rest/byKey
  // comparten las mismas promesas, nadie relanza trabajo por recogerla
  // por otro camino.
  const settled = tasks.map((task) => ({ key: task.key, promise: settleResearchEntry(task, budgetMs) }));
  const entry = Promise.all(settled.filter((s) => s.key === entryKey).map((s) => s.promise));
  const rest = Promise.all(settled.filter((s) => s.key !== entryKey).map((s) => s.promise));
  rest.catch(() => undefined);
  return { entry, rest, byKey: new Map<string, Promise<ResearchSettled<T>>>(settled.map((s) => [s.key, s.promise] as const)) };
}
