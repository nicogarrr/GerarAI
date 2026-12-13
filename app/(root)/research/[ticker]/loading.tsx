import { getT } from '@/lib/i18n/server';
import { DEGRADED_TIMEOUT_SECONDS } from '@/lib/ui/degraded-timeout';
import { TimedFallback } from '@/components/ui/degraded-state';
import { StockCardSkeleton } from '@/components/LoadingState';

/**
 * A13 (rendimiento §7, H4): mismo plazo que el resto de esqueletos de ruta
 * (15 s, error declarado con reintento) vía TimedFallback; si la página
 * resuelve antes, el fallback se desmonta y no se ve nada distinto.
 */
export default async function ResearchTickerLoading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: DEGRADED_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      skeleton={
    <main id="content" tabIndex={-1} className="min-h-screen bg-surface-0">
      {/* `aria-live` en el contenedor del esqueleto no anuncia nada: la region
          live nace con el primer render y desaparece con el propio esqueleto. */}
      <span className="sr-only">{ti('common.states.loading')}</span>
      <div aria-hidden="true" className="mx-auto max-w-[1600px] space-y-6">
        <div className="h-8 w-48 animate-pulse rounded bg-gray-800" />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {[1, 2, 3, 4].map((i) => (
            <StockCardSkeleton key={i} />
          ))}
        </div>
      </div>
    </main>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
