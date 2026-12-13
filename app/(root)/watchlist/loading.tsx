import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /watchlist. La página espera varias lecturas del backend antes
 * de pintar; sin esto la pantalla queda en blanco hasta el final (FCP = fin
 * del render de servidor). Mismo `main` que la página real.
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
      <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full max-w-[1600px] min-w-0 flex-col space-y-6 overflow-x-clip" contentClassName="space-y-6">
          <div className="flex items-center gap-2 sm:gap-3">
            <Skeleton className="h-7 w-7 shrink-0 rounded-md sm:h-8 sm:w-8" />
            <Skeleton className="h-8 w-40" />
          </div>
          <Card className="p-4">
            {Array.from({ length: 8 }).map((_, index) => (
              <Skeleton className="mb-3 h-10 w-full last:mb-0" key={index} />
            ))}
          </Card>
       </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
