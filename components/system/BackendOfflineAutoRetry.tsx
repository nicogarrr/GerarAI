'use client';

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';

import { useT } from '@/lib/i18n/client';
import {
  isBackendRetryExhausted,
  readBackendRetryState,
  recordBackendRetryAttempt,
  type BackendRetryState,
} from '@/lib/system/backend-retry';

const ScopedRetryRegistration = createContext<(() => () => void) | null>(null);

/** Independent streamed sections register outages; only the page owns a timer. */
export function BackendOfflineRetryScope({ children }: { children: ReactNode }) {
  const [failures, setFailures] = useState(0);
  const register = useCallback(() => {
    setFailures((count) => count + 1);
    return () => setFailures((count) => count - 1);
  }, []);
  return (
    <ScopedRetryRegistration.Provider value={register}>
      {children}
      {failures > 0 ? <BackendOfflineAutoRetry /> : null}
    </ScopedRetryRegistration.Provider>
  );
}

export function ScopedBackendOfflineRetry() {
  const register = useContext(ScopedRetryRegistration);
  useEffect(() => register?.(), [register]);
  return register ? null : <BackendOfflineAutoRetry />;
}

/** Ventana típica de un restart del backend: 10-20 s (observado en prod).
 *  Cuatro reintentos con espera creciente la cruzan sin martillear. */
const RETRY_DELAYS_MS = [5000, 10000, 20000, 40000];

/**
 * Reintento automático del estado «motor desconectado»: el fallo casi
 * siempre es transitorio (restart del backend, 502 de unos segundos) y la
 * pantalla debe recuperarse sola sin exigir al usuario pulsar Reintentar.
 * `router.refresh()` repite el render en servidor; si el motor ya responde,
 * la página vuelve con datos y este componente se desmonta.
 *
 * Sin contador «intento X de 4»: el texto mientras reintenta es neutro y,
 * cuando se agotan los 4 intentos, aparece el estado final y no se vuelve a
 * intentar solo. Los intentos se guardan en sessionStorage (ver
 * lib/system/backend-retry.ts): antes el refresh remontaba el componente con
 * el contador a cero y el bucle se reiniciaba sin llegar nunca al final.
 */
export function BackendOfflineAutoRetry() {
  const t = useT();
  const router = useRouter();
  const [state, setState] = useState<BackendRetryState>(() => readBackendRetryState());

  const exhausted = isBackendRetryExhausted(state);

  useEffect(() => {
    if (exhausted) return;
    const delay = RETRY_DELAYS_MS[Math.min(state.attempts, RETRY_DELAYS_MS.length - 1)];
    const timer = setTimeout(() => {
      setState(recordBackendRetryAttempt());
      router.refresh();
    }, delay);
    return () => clearTimeout(timer);
  }, [state, exhausted, router]);

  if (exhausted) {
    return (
      <p className="text-xs text-gray-400" role="status">
        {t('ui.system.autoRetryDone')}
      </p>
    );
  }
  return (
    <p className="text-xs text-teal-300/80" role="status">
      {t('ui.system.autoRetryWaiting')}
    </p>
  );
}
