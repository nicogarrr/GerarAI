import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /portfolio/laboratorio: la página espera a cartera,
 * transacciones, biblioteca, tesis y series antes de pintar, y heredaba
 * el esqueleto de /portfolio (tarjetas de resumen que no son esta
 * pantalla). Este refleja su forma real —cabecera, chips de empresa y
 * secciones— para que en móvil el salto al contenido sea mínimo.
 * Mismo TimedFallback de 15 s que el resto de esqueletos de ruta.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
    <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-4 overflow-x-clip sm:gap-6">
        <div className="flex flex-col gap-3 border-b border-gray-800 pb-5">
          <Skeleton className="h-11 w-32" />
          <Skeleton className="h-9 w-64 max-w-full" />
          <Skeleton className="h-4 w-full max-w-2xl" />
        </div>
        <div className="flex flex-wrap gap-2">
          {Array.from({ length: 6 }).map((_, index) => (
            <Skeleton className="h-11 w-20 rounded-full" key={index} />
          ))}
        </div>
        {Array.from({ length: 3 }).map((_, section) => (
          <Card className="p-4 sm:p-5" key={section}>
            <Skeleton className="mb-2 h-5 w-48 max-w-full" />
            <Skeleton className="mb-4 h-4 w-full max-w-xl" />
            {Array.from({ length: 4 }).map((_, row) => (
              <Skeleton className="mb-3 h-11 w-full last:mb-0" key={row} />
            ))}
          </Card>
        ))}
     </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
