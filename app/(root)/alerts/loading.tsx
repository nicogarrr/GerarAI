import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /alerts: cabecera con enlaces, gestor de alertas (filtros +
 * lista) y panel de canales de entrega. Sin loading.tsx propio, la espera
 * caía en el genérico de (root), que no se parece a esta página.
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
      <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full max-w-[1600px] flex-col gap-6" contentClassName="flex flex-col gap-6">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <Skeleton className="h-9 w-56 max-w-full" />
            <div className="flex gap-4">
              <Skeleton className="h-4 w-24" />
              <Skeleton className="h-4 w-24" />
            </div>
          </div>
          <Card className="p-4 sm:p-5">
            <Skeleton className="mb-4 h-6 w-48" />
            <div className="mb-4 flex flex-wrap gap-2">
              {Array.from({ length: 4 }).map((_, index) => (
                <Skeleton className="h-8 w-20 rounded-full" key={index} />
              ))}
            </div>
            <Skeleton className="mb-4 h-11 w-full" />
            {Array.from({ length: 4 }).map((_, index) => (
              <Skeleton className="mb-3 h-14 w-full last:mb-0" key={index} />
            ))}
          </Card>
          <Card className="p-4 sm:p-5">
            <Skeleton className="mb-4 h-6 w-56" />
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton className="mb-3 h-10 w-full last:mb-0" key={index} />
            ))}
          </Card>
       </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
