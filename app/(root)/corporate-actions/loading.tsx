import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /corporate-actions: mismo patrón que /calendar (la página
 * espera la lectura de acciones corporativas antes de pintar y caía en el
 * genérico de (root), que no se parece a esta pantalla: cabecera con
 * eyebrow, título y conteo, y tabla de eventos a ancho completo).
 *
 * LoadingShell accesible y TimedFallback con plazo (15 s), como el resto de
 * rutas; no inventa cifras, solo barras.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
        <LoadingShell
          label={ti('common.states.loading')}
          className="mx-auto flex w-full max-w-[1600px] flex-col gap-6"
          contentClassName="flex flex-col gap-6"
        >
          <div className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
            <div className="flex flex-col gap-2">
              <Skeleton className="h-3 w-40" />
              <Skeleton className="h-9 w-72 max-w-full" />
            </div>
            <Skeleton className="h-9 w-44 rounded-lg" />
          </div>
          <Card className="p-4">
            <div className="mb-4 flex flex-wrap gap-2">
              {Array.from({ length: 4 }).map((_, index) => (
                <Skeleton className="h-8 w-24 rounded-full" key={index} />
              ))}
            </div>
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
