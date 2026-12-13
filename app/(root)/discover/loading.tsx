import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * Esqueleto de /discover: cabecera, bloque de mercado, dos bloques de ideas
 * y la parrilla de herramientas. La página ya hace streaming por bloques con
 * sus propios <Suspense>; esto solo cubre la espera del shell, que sin
 * loading.tsx propio caía en el genérico de (root).
 *
 * A14 (rendimiento): TimedFallback 15 s, mismo plazo que el resto de
 * esqueletos de ruta; pasado el plazo, error declarado con reintento en
 * vez de esqueleto sin fin. Si la pagina resuelve antes, no se ve nada distinto.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
      <LoadingShell label={ti('common.states.loading')} className="mx-auto w-full max-w-[1600px]" contentClassName="flex flex-col">
          <header className="mb-8 border-b border-gray-700/50 pb-6">
            <Skeleton className="mb-2 h-3 w-24" />
            <Skeleton className="h-9 w-64 max-w-full" />
          </header>
          <div className="mb-8 flex flex-col gap-4">
            <div aria-hidden="true" className="rounded-xl border border-gray-700/60 bg-surface-1 p-4 sm:p-5">
              <Skeleton className="h-5 w-40 max-w-full" />
              <Skeleton className="mt-2 h-3 w-72 max-w-full" />
              <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
                {[0, 1, 2, 3, 4, 5].map((i) => <Skeleton className="h-20 w-full" key={i} />)}
              </div>
            </div>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {[0, 1].map((i) => (
                <div aria-hidden="true" className="rounded-xl border border-gray-700/60 bg-surface-1 p-4 sm:p-5" key={i}>
                  <Skeleton className="h-5 w-40 max-w-full" />
                  <Skeleton className="mt-2 h-3 w-72 max-w-full" />
                  <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                    {[0, 1, 2].map((j) => <Skeleton className="h-20 w-full" key={j} />)}
                  </div>
                </div>
              ))}
            </div>
          </div>
          <Skeleton className="mb-3 h-6 w-48" />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 6 }).map((_, index) => (
              <div aria-hidden="true" className="rounded-xl border border-gray-700/60 bg-surface-1 p-5" key={index}>
                <Skeleton className="mb-4 h-9 w-9 rounded-lg" />
                <Skeleton className="mb-2 h-5 w-2/3" />
                <Skeleton className="h-3 w-full" />
                <Skeleton className="mt-1 h-3 w-4/5" />
              </div>
            ))}
          </div>
       </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
