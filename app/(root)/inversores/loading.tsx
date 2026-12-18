import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * Esqueleto de Inversores y sus hijos (Cartas, Aprender, ficha): sin el
 * heredaban el generico del area autenticada (max-w-[1600px] con tarjetas
 * de cifras), que no se parecia a estas paginas (max-w-5xl, lista) y el
 * contenido saltaba de ancho al llegar. Mismo plazo degradado que el
 * resto de rutas.
 */
export default async function Loading() {
  const t = await getT();
  return (
    <TimedFallback
      description={t('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={t('common.actions.retry')}
      skeleton={(
        <LoadingShell
          className="mx-auto w-full min-w-0 max-w-5xl overflow-x-clip"
          contentClassName="flex flex-col gap-6"
          label={t('common.states.loading')}
        >
          <Skeleton className="h-9 w-56 max-w-full" />
          <div className="grid gap-3 sm:grid-cols-2">
            {[0, 1, 2, 3, 4, 5].map((index) => (
              <div aria-hidden="true" className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={index}>
                <Skeleton className="h-5 w-2/3" />
                <Skeleton className="mt-3 h-4 w-full" />
                <Skeleton className="mt-2 h-4 w-1/2" />
              </div>
            ))}
          </div>
        </LoadingShell>
      )}
      title={t('ui.system.timedOutTitle')}
    />
  );
}
