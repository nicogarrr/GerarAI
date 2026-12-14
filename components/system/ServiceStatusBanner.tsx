'use client';

import { Info, RefreshCw } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useOnlineStatus } from '@/hooks/useOnlineStatus';
import { useLocale, useT } from '@/lib/i18n/client';
import type { BackendStatus } from '@/lib/system/backend-status-probe';

const POLL_MS = 60_000;
const CHECK_TIMEOUT_MS = 5_000;

type Labels = { degraded: string; unknown: string; details: string };
type Status = BackendStatus | 'unknown';

// Solo la IA degradada (cuota agotada hasta su renovación) no es una
// degradación del servicio para el resto de pantallas: el aviso claro va
// una vez donde se usa la IA (AiAvailabilityNotice, con fecha) y /estado
// sigue mostrando el componente llm degradado. La banda global en cada
// página era ruido genérico («algún componente…») duplicando ese aviso.
// Solo se suprime con prueba completa: components presente, llm no-ok y
// todos los demás componentes ok. Sin components o con otro componente
// no-ok, la banda se pinta como siempre.
function isLlmOnlyDegraded(data: unknown): boolean {
  if (!data || typeof data !== 'object' || !('components' in data)) return false;
  const components = data.components;
  if (!components || typeof components !== 'object') return false;
  const entries = Object.entries(components as Record<string, unknown>);
  return entries.length > 1
    && entries.some(([name, value]) => name === 'llm' && value !== 'ok')
    && entries.every(([name, value]) => name === 'llm' || value === 'ok');
}

// Una comprobación incompleta o una sonda ilegible no confirman una caída.
// Mismo contrato que /estado: HTTP 200 puede ser un servicio degradado.
async function readStatus(signal: AbortSignal): Promise<Status> {
  try {
    const res = await fetch('/api/backend-status', { cache: 'no-store', signal });
    if (res.status >= 500) return 'down';
    if (!res.ok) return 'unknown';
    const data: unknown = await res.json();
    const status = data && typeof data === 'object' && 'status' in data ? data.status : null;
    if (status === 'degraded' && isLlmOnlyDegraded(data)) return 'ok';
    return status === 'ok' || status === 'degraded' || status === 'down' ? status : 'unknown';
  } catch {
    return 'unknown';
  }
}

export function ServiceStatusBanner(labels: Labels) {
  // Sin red ya lo anuncia OnlineBanner. Al reconectar se inicia una
  // comprobación nueva, sin reutilizar el último aviso ni su hora.
  const online = useOnlineStatus();
  return online ? <StatusProbe {...labels} /> : null;
}

function StatusProbe({ degraded, unknown, details }: Labels) {
  const t = useT();
  const locale = useLocale();
  const [status, setStatus] = useState<Status | null>(null);
  const [failedAt, setFailedAt] = useState<number | null>(null);
  const [checking, setChecking] = useState(false);
  const pending = useRef<AbortController | null>(null);

  const check = useCallback(async () => {
    if (pending.current || !navigator.onLine || document.visibilityState !== 'visible') return;
    const controller = new AbortController();
    pending.current = controller;
    setChecking(true);
    const timeout = window.setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS);
    const next = await readStatus(controller.signal);
    window.clearTimeout(timeout);
    if (pending.current !== controller) return;
    pending.current = null;
    const now = Date.now();
    setStatus(next);
    setFailedAt(previous => next === 'down' ? previous ?? now : null);
    setChecking(false);
  }, []);

  useEffect(() => {
    void check();
    const timer = setInterval(check, POLL_MS);
    document.addEventListener('visibilitychange', check);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', check);
      pending.current?.abort();
      pending.current = null;
    };
  }, [check]);

  const message = status === 'degraded' ? degraded
    : status === 'unknown' ? unknown
      : status === 'down' ? t('ui.system.maintenanceBanner') : null;

  // :has reacciona al montar/desmontar BackendOffline durante la navegación
  // sin esperar al próximo sondeo. La región viva existe antes del aviso.
  return (
    <div
      data-service-banner={message ? true : undefined}
      className={message
        ? 'flex w-full items-center justify-center gap-1 border-b border-gray-700 bg-surface-2 pl-[calc(0.75rem+env(safe-area-inset-left))] pr-[calc(0.5rem+env(safe-area-inset-right))] text-sm text-gray-300 sm:gap-4 [body:has([data-backend-offline])_&]:hidden'
        : 'sr-only'}
    >
      <span role="status" aria-live="polite" aria-atomic="true" className="min-w-0 py-1">
        {message}
        {failedAt !== null ? ` ${t('ui.system.failedAt', { time: new Date(failedAt).toLocaleTimeString(locale) })}` : null}
      </span>
      {message && (
        <>
          <a
            href="/estado"
            title={details}
            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-2 rounded-md text-teal-300 underline underline-offset-4 hover:bg-gray-700 focus-visible:outline-offset-[-2px]"
          >
            <Info aria-hidden="true" className="size-4" />
            <span className="sr-only lg:not-sr-only">{details}</span>
          </a>
          <button
            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-2 rounded-md font-semibold text-gray-100 hover:bg-gray-700 focus-visible:outline-offset-[-2px]"
            title={t('common.actions.retry')}
            aria-busy={checking}
            aria-disabled={checking}
            onClick={() => void check()}
            type="button"
          >
            <RefreshCw aria-hidden="true" className={checking ? 'size-4 motion-safe:animate-spin' : 'size-4'} />
            <span className="sr-only md:not-sr-only">{t('common.actions.retry')}</span>
          </button>
        </>
      )}
    </div>
  );
}

export default ServiceStatusBanner;
