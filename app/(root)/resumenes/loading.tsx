import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * Esqueleto de /resumenes: no tenía loading.tsx, así que la navegación
 * quedaba en la pantalla anterior hasta que resolvían el pulso de
 * índices y la sonda de IA (en frío, decenas de segundos). Mismo
 * `main` y ancho que la página real; el contenido llega después, ya
 * con sus plazos cortos (ver RESUMENES_*_PLAZO_MS).
 *
 * TimedFallback 15 s, mismo plazo que el resto de esqueletos de ruta;
 * pasado el plazo, error declarado con reintento en vez de esqueleto
 * sin fin.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={(
        <LoadingShell label={ti('common.states.loading')} className="mx-auto w-full max-w-3xl" contentClassName="space-y-4">
          <div className="space-y-2">
            <Skeleton className="h-9 w-48" />
            <Skeleton className="h-4 w-2/3" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Skeleton className="h-28 w-full" />
            <Skeleton className="h-28 w-full" />
            <Skeleton className="h-28 w-full" />
            <Skeleton className="h-28 w-full" />
          </div>
          <Skeleton className="h-40 w-full" />
        </LoadingShell>
      )}
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
