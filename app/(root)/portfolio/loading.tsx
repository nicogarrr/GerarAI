import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS, TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /portfolio: la página espera a 6 lecturas del backend antes de
 * pintar; sin esto la pantalla se quedaba en blanco hasta el final.
 * Mismo patrón accesible que components/LoadingState.tsx.
 *
 * A12: el esqueleto no tenía plazo — con el motor caído la página se
 * quedaba en «Cargando…» sin error ni reintento. El mismo TimedFallback
 * de /screener (A11 #7914: 15 s, error declarado con reintento) lo
 * envuelve: si la página resuelve antes, el fallback se desmonta y no
 * se ve nada distinto.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
    <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full min-w-0 max-w-7xl flex-col overflow-x-clip">
        <Skeleton className="mb-2 h-8 w-48" />
        <Skeleton className="mb-6 h-4 w-full max-w-md" />
        <Skeleton className="mb-6 h-11 w-full sm:h-9 sm:w-96" />
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <Card className="p-4" key={index}>
              <Skeleton className="mb-2 h-3 w-20" />
              <Skeleton className="h-6 w-28" />
            </Card>
          ))}
        </div>
        <Card className="mt-6 p-4">
          {Array.from({ length: 6 }).map((_, index) => (
            <Skeleton className="mb-3 h-10 w-full last:mb-0" key={index} />
          ))}
        </Card>
     </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
