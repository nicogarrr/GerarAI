import { getT } from '@/lib/i18n/server';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /research (índice). La página espera al dashboard y al contexto
 * del usuario antes de pintar; sin esto la pantalla queda en blanco hasta el
 * final del render de servidor. Mismo `main` que la página real.
 *
 * TimedFallback 10 s (auditoría móvil 14-dic: >15 s de esqueleto sin
 * texto en el registro); pasado el plazo, error declarado con reintento
 * en vez de esqueleto sin fin. Si la pagina resuelve antes, no se ve
 * nada distinto. El texto de carga es visible, no solo sr-only.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: 10 })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
      <LoadingShell label={ti('common.states.loading')} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6" contentClassName="space-y-6">
          <p className="text-sm text-gray-400">{ti('common.states.loading')} {ti('research.registryTitle')}</p>
          <div className="space-y-2">
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-9 w-64" />
          </div>
          <Skeleton className="h-10 w-full max-w-xs" />
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 9 }).map((_, index) => (
              <Card className="p-4" key={index}>
                <Skeleton className="mb-2 h-5 w-24" />
                <Skeleton className="mb-2 h-4 w-2/3" />
                <Skeleton className="h-3 w-1/3" />
              </Card>
            ))}
          </div>
       </LoadingShell>
      }
      timeoutMs={10_000}
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
