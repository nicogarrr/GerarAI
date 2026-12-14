import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /propicks/estrategias: título, índice del hub, objetivos y
 * la tabla comparativa. Sin loading propio caía en el genérico de (root),
 * que no se parece a esta página, y con el motor lento quedaba en
 * «Cargando…» sin plazo: TimedFallback declara el error con reintento a
 * los 15 s, como el resto de rutas.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={(
        <LoadingShell label={ti('common.states.loading')} className="mx-auto w-full max-w-4xl space-y-4" contentClassName="flex flex-col gap-4">
          <Skeleton className="h-7 w-64 max-w-full" />
          <div className="flex flex-wrap gap-2">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton className="h-11 w-36 rounded-lg" key={index} />
            ))}
          </div>
          <Card className="p-4 sm:p-5">
            <Skeleton className="mb-4 h-5 w-48" />
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton className="mb-3 h-10 w-full last:mb-0" key={index} />
            ))}
          </Card>
          <Card className="p-4 sm:p-5">
            <Skeleton className="mb-4 h-5 w-56" />
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton className="mb-3 h-8 w-full last:mb-0" key={index} />
            ))}
          </Card>
        </LoadingShell>
      )}
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
