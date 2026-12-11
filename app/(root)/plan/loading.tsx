import { getT } from '@/lib/i18n/server';
import { LoadingShell } from '@/components/ui/loading-shell';
import { DEGRADED_TIMEOUT_SECONDS, TimedFallback } from '@/components/ui/degraded-state';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';

/**
 * Esqueleto de /plan: la página espera a 4 lecturas del backend (plan,
 * aportaciones, drift y reparto) antes de pintar; sin loading.tsx propio la
 * espera caía en el genérico de (root). Con el motor degradado (vivo
 * 2026-12-11 16:11–16:22, /insider en «Cargando…» permanente) /plan se
 * quedaba en blanco sin error ni reintento. El mismo TimedFallback de
 * /screener (A11 #7914: 15 s, error declarado con reintento) envuelve aquí
 * el esqueleto: si la página resuelve antes, el fallback se desmonta y no
 * se ve nada distinto.
 */
export default async function Loading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
        <LoadingShell label={ti('common.states.loading')} className="mx-auto flex max-w-6xl flex-col gap-6" contentClassName="flex flex-col gap-6">
          <div className="border-b border-gray-800 pb-5">
            <Skeleton className="h-8 w-48 max-w-full" />
          </div>
          {Array.from({ length: 4 }).map((_, index) => (
            <Card className="p-4 sm:p-5" key={index}>
              <Skeleton className="mb-4 h-5 w-40 max-w-full" />
              {Array.from({ length: 3 }).map((_, row) => (
                <Skeleton className="mb-3 h-4 w-full last:mb-0" key={row} />
              ))}
            </Card>
          ))}
        </LoadingShell>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
