import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /plan: la página espera a 4 lecturas del backend (plan,
 * aportaciones, deriva y reparto) antes de pintar; sin loading.tsx propio
 * la espera caía en el genérico de (root) y, con el motor caído, en blanco
 * sin error ni reintento.
 *
 * A12 (flujos): mismo plazo que el resto de esqueletos de ruta (15 s, error
 * declarado con reintento) vía TimedFallback; si la página resuelve antes,
 * el fallback se desmonta y no se ve nada distinto.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
        <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip" contentClassName="flex flex-col gap-6">
          <div className="flex flex-col gap-2 border-b border-gray-800 pb-5">
            <Skeleton className="h-3 w-40" />
            <Skeleton className="h-9 w-72 max-w-full" />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {Array.from({ length: 3 }).map((_, index) => (
              <Card className="p-4" key={index}>
                <Skeleton className="mb-3 h-3 w-1/2" />
                <Skeleton className="h-7 w-2/3" />
              </Card>
            ))}
          </div>
          <Card className="p-4">
            <Skeleton className="mb-4 h-5 w-48" />
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton className="mb-3 h-10 w-full last:mb-0" key={index} />
            ))}
          </Card>
        </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
