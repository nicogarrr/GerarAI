import { getT } from '@/lib/i18n/server';
import { RECOMMENDATIONS_PAGE_TIMEOUT_MS, RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS } from '@/lib/research/recommendations';
import { TimedFallback } from '@/components/ui/degraded-state';
import { LoadingShell } from '@/components/ui/loading-shell';

/**
 * Esqueleto del ranking de recomendaciones mientras el motor responde: el
 * motor tarda ~10 s en arrancar en frío y sin esto la navegación se percibe
 * como «pantalla congelada» (auditoría 4, cambio 10).
 *
 * El plazo es el presupuesto completo de la primera carga
 * (RECOMMENDATIONS_PAGE_TIMEOUT_MS: universo en frío + lote de 30 s sin
 * reintento automático): con el plazo del lote a secas el esqueleto
 * declaraba el error mientras la página seguía trabajando. La página
 * además pinta el shell por streaming; esto solo cubre la navegación
 * hasta que ese shell llega. Si resuelve antes, el fallback se desmonta.
 */
const CONTENT_CLASS = 'mx-auto w-full max-w-3xl';

export default async function RecomendacionesLoading() {
  const ti = await getT();
  return (
    <TimedFallback
      description={ti('ui.system.timedOutBody', { seconds: RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS })}
      retryLabel={ti('common.actions.retry')}
      timeoutMs={RECOMMENDATIONS_PAGE_TIMEOUT_MS}
      timeoutMainClassName={CONTENT_CLASS}
      skeleton={(
        <LoadingShell label={ti('common.states.loading')} className={CONTENT_CLASS}>
          <h1 className="flex min-h-11 items-center text-xl font-semibold text-gray-50">{ti('recommendations.page.title')}</h1>
          <p className="mt-2 text-sm text-gray-400">{ti('recommendations.page.loading', { seconds: RECOMMENDATIONS_PAGE_TIMEOUT_SECONDS })}</p>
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
        </LoadingShell>
      )}
      title={ti('ui.system.timedOutTitle')}
    />
  );
}
