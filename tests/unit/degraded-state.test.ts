import { describe, expect, it } from 'vitest';

import {
  BACKEND_RETRY_MAX_ATTEMPTS,
  BACKEND_RETRY_STORAGE_KEY,
  BACKEND_RETRY_WINDOW_MS,
  isBackendRetryExhausted,
  readBackendRetryState,
  recordBackendRetryAttempt,
} from '@/lib/system/backend-retry';

function memoryStore(): Pick<Storage, 'getItem' | 'setItem'> & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => {
      data.set(key, value);
    },
  };
}

describe('backend retry state (modo degradado)', () => {
  it('empieza un ciclo vacío sin nada guardado', () => {
    const store = memoryStore();
    const state = readBackendRetryState(store, 1_000);
    expect(state).toEqual({ attempts: 0, startedAt: 1_000 });
    expect(isBackendRetryExhausted(state)).toBe(false);
  });

  it('llega al estado final tras 4 intentos y lo persiste', () => {
    const store = memoryStore();
    let state = readBackendRetryState(store, 1_000);
    for (let i = 0; i < BACKEND_RETRY_MAX_ATTEMPTS; i++) {
      state = recordBackendRetryAttempt(store, 1_000 + i * 5_000);
    }
    expect(state.attempts).toBe(4);
    expect(isBackendRetryExhausted(state)).toBe(true);
    // Un remontaje de la página relee el mismo ciclo: no se reinicia.
    expect(readBackendRetryState(store, 30_000)).toEqual(state);
    expect(store.data.get(BACKEND_RETRY_STORAGE_KEY)).toContain('"attempts":4');
  });

  it('abre un ciclo nuevo cuando caduca la ventana de 10 minutos', () => {
    const store = memoryStore();
    recordBackendRetryAttempt(store, 1_000);
    recordBackendRetryAttempt(store, 2_000);
    const state = readBackendRetryState(store, 1_000 + BACKEND_RETRY_WINDOW_MS + 1);
    expect(state).toEqual({ attempts: 0, startedAt: 1_000 + BACKEND_RETRY_WINDOW_MS + 1 });
    expect(isBackendRetryExhausted(state)).toBe(false);
  });

  it('ignora un valor corrupto en vez de romper la página', () => {
    const store = memoryStore();
    store.data.set(BACKEND_RETRY_STORAGE_KEY, 'no-json{');
    expect(readBackendRetryState(store, 5_000)).toEqual({ attempts: 0, startedAt: 5_000 });
  });
});
