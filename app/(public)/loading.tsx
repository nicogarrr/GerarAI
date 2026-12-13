import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';

/**
 * Esqueleto del área pública (`/`, `/sign-in`, `/metodologia`…): cabecera
 * centrada con título y subtítulo, bloque ancho del hero/mockup y tres
 * tarjetas. Neutro a propósito: sirve tanto para la landing como para los
 * formularios de acceso, y evita la pantalla en blanco mientras el
 * servidor comprueba la sesión (la landing redirige a /inicio con sesión).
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
      <LoadingShell label={ti('common.states.loading')} className="mx-auto flex w-full max-w-5xl flex-col items-center gap-6 px-4 pt-10" contentClassName="flex w-full flex-col items-center gap-6">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-10 w-full max-w-xl" />
          <Skeleton className="h-4 w-full max-w-lg" />
          <Skeleton className="h-4 w-full max-w-md" />
          <div className="flex gap-3">
            <Skeleton className="h-11 w-36 rounded-full" />
            <Skeleton className="h-11 w-36 rounded-full" />
          </div>
          <Skeleton className="aspect-[16/9] w-full rounded-xl" />
          <div className="grid w-full grid-cols-1 gap-3 sm:grid-cols-3">
            {Array.from({ length: 3 }).map((_, index) => (
              <div aria-hidden="true" className="rounded-xl border border-gray-700/60 bg-surface-1 p-4" key={index}>
                <Skeleton className="mb-3 h-3 w-1/2" />
                <Skeleton className="h-4 w-full" />
                <Skeleton className="mt-1 h-4 w-4/5" />
              </div>
            ))}
          </div>
       </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
