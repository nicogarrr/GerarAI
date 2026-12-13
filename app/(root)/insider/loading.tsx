import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/** Esqueleto de /insider mientras el servidor carga señales, filings y feed.
 *
 * A12 (vivo 2026-12-11 16:22 CET): con el motor degradado /insider se quedó
 * en «Cargando…» permanente, sin error ni reintento. El mismo TimedFallback
 * de /screener (A11 #7914: 15 s, error declarado con reintento) envuelve el
 * esqueleto: si la página resuelve antes, el fallback se desmonta y no se ve
 * nada distinto. */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
    <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip" contentClassName="flex flex-col gap-6">
        <div className="border-b border-gray-800 pb-4">
          <Skeleton className="h-7 w-48 max-w-full" />
        </div>
        <Card className="p-4 sm:p-5">
          <Skeleton className="mb-4 h-6 w-56" />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton className="h-16 w-full" key={index} />
            ))}
          </div>
        </Card>
        <Card className="p-4 sm:p-5">
          <Skeleton className="mb-4 h-6 w-40" />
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
