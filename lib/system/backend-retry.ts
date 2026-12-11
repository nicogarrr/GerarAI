/**
 * Estado del reintento automático del «motor desconectado», persistido en
 * sessionStorage para que sobreviva a los remontajes de la página.
 *
 * Por qué existe: BackendOfflineAutoRetry hacía router.refresh() en cada
 * intento y la página volvía a montar el componente con el contador a cero,
 * así que el «intento X de 4» se reiniciaba en bucle sin llegar nunca a un
 * estado final. Guardar los intentos en la sesión
 * hace que el ciclo termine de verdad: tras 4 intentos, estado final.
 *
 * La ventana es de 10 minutos: pasado ese tiempo un nuevo fallo es un fallo
 * nuevo y merece su propio ciclo de reintentos, no un estado final heredado.
 */

export const BACKEND_RETRY_MAX_ATTEMPTS = 4;
export const BACKEND_RETRY_WINDOW_MS = 10 * 60 * 1000;
export const BACKEND_RETRY_STORAGE_KEY = 'gerarai:backend-offline-retries';

export type BackendRetryState = {
  /** Intentos automáticos ya consumidos dentro de la ventana. */
  attempts: number;
  /** Momento (ms desde epoch) en que empezó el ciclo actual. */
  startedAt: number;
};

type StorageLike = Pick<Storage, 'getItem' | 'setItem'>;

function storage(): StorageLike | null {
  try {
    if (typeof sessionStorage === 'undefined') return null;
    return sessionStorage;
  } catch {
    return null;
  }
}

function parseState(raw: string | null, now: number): BackendRetryState {
  const fresh: BackendRetryState = { attempts: 0, startedAt: now };
  if (!raw) return fresh;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== 'object' || parsed === null) return fresh;
    const { attempts, startedAt } = parsed as Partial<BackendRetryState>;
    if (typeof attempts !== 'number' || typeof startedAt !== 'number') return fresh;
    if (!Number.isSafeInteger(attempts) || !Number.isSafeInteger(startedAt)) return fresh;
    if (attempts < 0 || startedAt <= 0 || now - startedAt >= BACKEND_RETRY_WINDOW_MS) return fresh;
    return { attempts, startedAt };
  } catch {
    return fresh;
  }
}

/** Lee el ciclo actual (o uno vacío si no hay, está corrupto o caducó). */
export function readBackendRetryState(
  store: StorageLike | null = storage(),
  now: number = Date.now(),
): BackendRetryState {
  if (!store) return { attempts: 0, startedAt: now };
  return parseState(store.getItem(BACKEND_RETRY_STORAGE_KEY), now);
}

/**
 * Registra un intento automático consumido y lo persiste. Devuelve el estado
 * resultante, para que el llamador sepa si ya se agotaron los intentos.
 */
export function recordBackendRetryAttempt(
  store: StorageLike | null = storage(),
  now: number = Date.now(),
): BackendRetryState {
  const state = readBackendRetryState(store, now);
  const next: BackendRetryState = { attempts: state.attempts + 1, startedAt: state.startedAt };
  try {
    store?.setItem(BACKEND_RETRY_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Sin almacenamiento el ciclo se comporta como antes (en memoria): el
    // estado final llega igual dentro de este montaje, solo no sobrevive a
    // un remontaje.
  }
  return next;
}

/** true cuando ya se consumieron todos los reintentos del ciclo actual. */
export function isBackendRetryExhausted(state: BackendRetryState): boolean {
  return state.attempts >= BACKEND_RETRY_MAX_ATTEMPTS;
}
