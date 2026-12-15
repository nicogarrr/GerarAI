import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';

/** Esqueleto de ruta de /temas: era de las pocas páginas sin loading.tsx,
 *  así que al navegar la pantalla anterior se quedaba congelada sin señal
 *  de carga hasta que el servidor respondía (en frío, segundos). Misma
 *  geometría que la página (título + rejilla de tarjetas) para que no
 *  salte el contenido al llegar, y el TimedFallback de /insider y
 *  /screener: si tarda de más, error declarado con reintento, nunca un
 *  esqueleto eterno. */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
        <LoadingShell
          label={ti('common.states.loading')}
          className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-5 overflow-x-clip"
          contentClassName="flex flex-col gap-5"
        >
          <Skeleton className="h-9 w-40 max-w-full" />
          <ul aria-hidden="true" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <li className="rounded-xl border border-gray-800 bg-surface-1 p-5" key={i}>
                <Skeleton className="h-5 w-32" />
                <Skeleton className="mt-3 h-8 w-24" />
                <Skeleton className="mt-3 h-4 w-full" />
              </li>
            ))}
          </ul>
        </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
