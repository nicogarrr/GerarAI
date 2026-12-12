'use client';

import { useCallback, useEffect, useState } from 'react';

import { useT } from '@/lib/i18n/client';

type BackendStatus = 'unknown' | 'ok' | 'down';

const POLL_MS = 60_000;
const CHECK_TIMEOUT_MS = 5_000;

/**
 * Banda global de «servicio en mantenimiento»:
 * una sola banda visible en toda la app cuando el backend FastAPI no
 * responde, en vez de ocho errores distintos por pantalla. Vive junto a
 * OnlineBanner en el shell pegajoso del layout de (root).
 *
 * No usa /api/health del frontend (esa sonda solo dice que Next responde):
 * pregunta a /api/backend-status, que comprueba el /api/health del backend
 * con un timeout corto. No se muestra si la página ya pinta su propio
 * <BackendOffline> de página completa (data-backend-offline), para no
 * duplicar el mismo mensaje.
 */
export function ServiceStatusBanner() {
  const t = useT();
  const [status, setStatus] = useState<BackendStatus>('unknown');
  const [failedAt, setFailedAt] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const check = useCallback(async () => {
    setChecking(true);
    try {
      const res = await fetch('/api/backend-status', {
        cache: 'no-store',
        signal: AbortSignal.timeout(CHECK_TIMEOUT_MS),
      });
      const data: unknown = await res.json().catch(() => null);
      const ok =
        res.ok &&
        typeof data === 'object' &&
        data !== null &&
        (data as { status?: unknown }).status === 'ok';
      if (ok) {
        setStatus('ok');
        setFailedAt(null);
      } else {
        setStatus('down');
        setFailedAt((previous) => previous ?? new Date().toLocaleTimeString());
      }
    } catch {
      setStatus('down');
      setFailedAt((previous) => previous ?? new Date().toLocaleTimeString());
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void check();
    // Pestaña oculta: no gastar red sondeando un estado que nadie ve (mismo
    // patrón que LiveMarketsPanel/WatchlistRefreshButton); al volver a la
    // pestaña se comprueba al instante, sin esperar al siguiente ciclo.
    const tick = () => {
      if (document.visibilityState === 'visible') void check();
    };
    const timer = setInterval(tick, POLL_MS);
    document.addEventListener('visibilitychange', tick);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', tick);
    };
  }, [check]);

  if (status !== 'down') return null;
  // La página ya explica la caída a pantalla completa: la banda sobra.
  if (typeof document !== 'undefined' && document.querySelector('[data-backend-offline]')) {
    return null;
  }

  return (
    <div
      className="w-full bg-amber-100 py-2 text-center text-sm text-amber-900"
      role="status"
    >
      {t('ui.system.maintenanceBanner')}
      {failedAt ? ` ${t('ui.system.failedAt', { time: failedAt })}` : ''}
      <button
        className="ml-2 min-h-11 font-semibold underline underline-offset-2 disabled:opacity-50"
        disabled={checking}
        onClick={() => void check()}
        type="button"
      >
        {t('common.actions.retry')}
      </button>
    </div>
  );
}

export default ServiceStatusBanner;
