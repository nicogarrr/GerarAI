import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * Esqueleto de /comunidad: cabecera, salto al foro y tarjetas de la
 * watchlist. Mismo plazo degradado que el resto de rutas.
 */
export default async function Loading() {
  const t = await getT();
  return (
    <TimedFallback
      description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={t('common.actions.retry')}
      skeleton={(
        <LoadingShell
          className="mx-auto w-full max-w-4xl"
          contentClassName="flex flex-col gap-6"
          label={t('common.states.loading')}
        >
          <header className="border-b border-gray-700/50 pb-6">
            <Skeleton className="h-9 w-48 max-w-full" />
            <Skeleton className="mt-3 h-4 w-2/3 max-w-96" />
          </header>
          <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
            <Skeleton className="h-5 w-56 max-w-full" />
            <Skeleton className="mt-3 h-11 w-72 max-w-full" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {[0, 1, 2, 3].map((index) => (
              <div aria-hidden="true" className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={index}>
                <Skeleton className="h-5 w-20" />
                <Skeleton className="mt-3 h-4 w-full" />
                <Skeleton className="mt-2 h-4 w-3/4" />
              </div>
            ))}
          </div>
        </LoadingShell>
      )}
      title={t('ui.system.timedOutTitle')}
    />
  );
}
