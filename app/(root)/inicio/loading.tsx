import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /inicio: tira de mercado, resumen personal (tarjetas),
 * secciones y noticias. La página ya hace streaming por secciones con sus
 * propios <Suspense>; esto solo cubre la espera del shell (auth + primer
 * byte), que sin loading.tsx propio caía en el genérico de (root).
 *
 * A12 (flujos): el esqueleto no tenía plazo — con el motor caído la página
 * se quedaba en «Cargando…» sin error ni reintento. Mismo TimedFallback de
 * los <Suspense> del workspace (15 s, error declarado con reintento).
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
    <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full max-w-[1600px] min-w-0 flex-col gap-6 overflow-x-clip sm:gap-8" contentClassName="flex flex-col gap-6 sm:gap-8">
        <Skeleton className="h-28 w-full rounded-lg" />
        <div className="flex flex-col gap-3 border-b border-gray-800 pb-5">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-9 w-72 max-w-full" />
          <Skeleton className="h-4 w-full max-w-2xl" />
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
        <Card className="p-4">
          <Skeleton className="mb-4 h-5 w-40" />
          {Array.from({ length: 3 }).map((_, index) => (
            <div className="mb-4 last:mb-0" key={index}>
              <Skeleton className="mb-2 h-4 w-3/4" />
              <Skeleton className="h-3 w-full" />
            </div>
          ))}
        </Card>
     </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
