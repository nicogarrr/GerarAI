import { getT } from '@/lib/i18n/server';
import { RECOMMENDATIONS_TIMEOUT_MS, RECOMMENDATIONS_TIMEOUT_SECONDS } from '@/lib/research/recommendations';
import { TimedFallback } from '@/components/ui/degraded-state';

/**
 * Esqueleto del ranking de recomendaciones mientras el motor responde: el
 * motor tarda ~10 s en arrancar en frío y sin esto la navegación se percibe
 * como «pantalla congelada» (auditoría 4, cambio 10).
 *
 * El plazo es el presupuesto real de la lectura en el servidor
 * (RECOMMENDATIONS_TIMEOUT_MS, 30 s sin reintento): con el plazo genérico
 * de 15 s el esqueleto declaraba el error mientras el lote seguía
 * calculándose. Si la página resuelve antes, el fallback se desmonta.
 */
export default async function RecomendacionesLoading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: RECOMMENDATIONS_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      timeoutMs={RECOMMENDATIONS_TIMEOUT_MS}
      skeleton={
    <main className="mx-auto w-full max-w-3xl" aria-busy="true">
      <h1 className="flex min-h-11 items-center text-xl font-semibold text-gray-50">{ti('recommendations.page.title')}</h1>
      <div className="mt-2 h-4 w-full max-w-xl animate-pulse rounded bg-gray-800" />
      <div className="mt-2 h-4 w-72 animate-pulse rounded bg-gray-800" />
      <div className="mt-4 space-y-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className="rounded-lg border border-gray-800 bg-gray-900/60 p-4">
            <div className="h-5 w-24 animate-pulse rounded bg-gray-800" />
            <div className="mt-2 h-4 w-full animate-pulse rounded bg-gray-800" />
            <div className="mt-2 h-4 w-3/4 animate-pulse rounded bg-gray-800" />
            <div className="mt-3 h-2 w-full animate-pulse rounded-full bg-gray-800" />
          </div>
        ))}
      </div>
    </main>
      }
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
