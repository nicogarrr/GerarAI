'use client';
import type { components } from '@/lib/research/openapi.generated';
import { useFormat, useT } from '@/lib/i18n/client';

type HorizonStats = components['schemas']['TrackRecordHorizonOut'];
/** Forma común del track record de empresa y del agregado del tenant. */
type TrackRecord = {
  status: 'ready' | 'pending' | 'no_data';
  first_maturity_date?: string | null;
  horizons: Record<string, HorizonStats>;
  best_horizon?: string | null;
  best_horizon_reason?: string;
  min_samples_best_horizon: number;
  scope?: 'tenant' | 'shared';
};

const HORIZONS = ['6M', '12M'] as const;

/**
 * «Nuestro acierto»: cómo acertaron nuestros valores razonables contra el
 * precio real a 6 y 12 meses. Hasta que vence el primer horizonte enseña la
 * fecha del primer resultado; sin tesis con valor razonable no se pinta.
 */
export function ThesisTrackRecordCard({ data }: { data: TrackRecord | null }) {
  const t = useT();
  const fmt = useFormat();
  // Solo los dos estados con contenido; una respuesta sin la forma esperada no pinta nada.
  if (!data || (data.status !== 'pending' && data.status !== 'ready') || typeof data.horizons !== 'object' || !data.horizons) return null;
  const horizonLabel = (h: string) => (h === '12M' ? t('ui.thesisTrackRecord.months12') : t('ui.thesisTrackRecord.months6'));
  const pct = (value: number | null | undefined, sign = false) =>
    value === null || value === undefined || !Number.isFinite(value)
      ? fmt.na
      : fmt.formatPercent(value, { fromRatio: true, digits: 0, signDisplay: sign ? 'always' : 'auto' });
  const firstDateRaw = data.first_maturity_date
    ? fmt.formatMarketDate(data.first_maturity_date, { day: '2-digit', month: '2-digit', year: 'numeric' })
    : null;
  // Fecha imposible: no «primer resultado el N/D»; se dice sin fecha.
  const firstDate = firstDateRaw && firstDateRaw !== fmt.na ? firstDateRaw : null;
  const sane = (stats: HorizonStats | undefined): stats is HorizonStats => {
    if (!stats) return false;
    if (!Number.isInteger(stats.samples) || stats.samples <= 0) return false;
    if (!Number.isInteger(stats.hits) || stats.hits < 0 || stats.hits > stats.samples) return false;
    const scored = stats.direction_samples;
    if (scored != null) {
      // El motor redondea a cuatro decimales. No inferir el denominador
      // invirtiendo la tasa redondeada, que puede ser ambigua.
      if (!Number.isInteger(scored) || scored < stats.hits || scored > stats.samples) return false;
      if (scored === 0 ? stats.hit_rate !== null :
        stats.hit_rate == null || !Number.isFinite(stats.hit_rate) || stats.hit_rate < 0 || stats.hit_rate > 1 ||
        Math.abs(stats.hit_rate - stats.hits / scored) > 0.00005 + Number.EPSILON) return false;
    } else if (stats.hit_rate != null) {
      // Payload anterior: validación conocida, sin publicar un denominador.
      if (!Number.isFinite(stats.hit_rate) || stats.hit_rate < 0 || stats.hit_rate > 1) return false;
      if (stats.hits === 0 && stats.hit_rate !== 0) return false;
      if (stats.hits > 0) {
        if (stats.hit_rate === 0) return false;
        const denominator = stats.hits / stats.hit_rate;
        if (denominator > stats.samples + 0.02) return false;
        if (Math.abs(denominator - Math.round(denominator)) > 0.02) return false;
      }
    }
    if (
      stats.touched_rate !== null && stats.touched_rate !== undefined &&
      (!Number.isFinite(stats.touched_rate) || stats.touched_rate < 0 || stats.touched_rate > 1)
    ) return false;
    // Error con signo (valor justo - precio) / precio: con valor justo
    // >= 0 no puede bajar de -100 %.
    if (
      stats.median_signed_error !== null && stats.median_signed_error !== undefined &&
      (!Number.isFinite(stats.median_signed_error) || stats.median_signed_error < -1)
    ) return false;
    return true;
  };
  const minSamples = Number.isInteger(data.min_samples_best_horizon) && data.min_samples_best_horizon > 0
    ? data.min_samples_best_horizon : 0;
  // «Mejor horizonte» solo si ese horizonte cuadra, alcanza la muestra
  // mínima declarada y de verdad no pierde contra el otro horizonte
  // válido. Sin mínimo válido no se corona nada (fallback cerrado, no
  // «mínimo cero»), y un declarado peor que el otro no se pinta mejor.
  const declaredBest = data.best_horizon === '6M' || data.best_horizon === '12M' ? data.best_horizon : null;
  const bestStats = declaredBest ? data.horizons?.[declaredBest] : undefined;
  const otherStats = declaredBest
    ? data.horizons?.[declaredBest === '6M' ? '12M' : '6M']
    : undefined;
  const bestRate = bestStats?.hit_rate;
  const otherRate = otherStats?.hit_rate;
  const bestHorizon = declaredBest && minSamples > 0 && sane(bestStats) && bestRate != null &&
    (bestStats.direction_samples ?? 0) >= minSamples &&
    !(sane(otherStats) && otherRate != null &&
      (otherStats.direction_samples ?? 0) >= minSamples && otherRate > bestRate)
    ? declaredBest
    : null;
  return (
    <section aria-labelledby="track-record-title" className="surface-card mt-6 rounded-xl border border-gray-700/60 bg-surface-1 p-5" data-testid="thesis-track-record">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="track-record-title" className="text-sm font-semibold tracking-tight text-gray-100">{t('ui.thesisTrackRecord.title')}</h3>
        {data.scope === 'shared' ? (
          <span
            className="rounded-full border border-teal-500/40 bg-teal-500/10 px-2.5 py-0.5 text-xs font-medium text-teal-200"
            data-testid="thesis-track-record-shared"
          >
            {t('ui.thesisTrackRecord.sharedBadge')}
          </span>
        ) : null}
      </div>
      <p className="mt-1 text-xs leading-5 text-gray-400">{t('ui.thesisTrackRecord.description')}</p>
      {data.status === 'pending' ? (
        <p className="mt-3 text-sm text-gray-300" data-testid="thesis-track-record-pending">
          {firstDate ? t('ui.thesisTrackRecord.firstResult', { date: firstDate }) : t('ui.thesisTrackRecord.noMatured')}
        </p>
      ) : (
        <>
          <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {HORIZONS.map((h) => {
              const stats: HorizonStats | undefined = data.horizons?.[h];
              const best = bestHorizon === h;
              const scored = stats?.direction_samples;
              return (
                <div key={h} className={best ? 'min-w-0 rounded-xl border border-teal-500/40 bg-surface-2/50 p-3.5' : 'min-w-0 rounded-xl border border-gray-700/50 bg-surface-2/30 p-3.5'} data-testid={`thesis-track-record-${h}`}>
                  <dt className="flex flex-wrap items-baseline justify-between gap-x-2 text-xs text-gray-500">
                    <span>{horizonLabel(h)}</span>
                    {best ? <span className="font-medium text-teal-300">{t('ui.thesisTrackRecord.bestBadge')}</span> : null}
                  </dt>
                  {!sane(stats) ? (
                    <dd className="mt-1 text-sm text-gray-400">{t('ui.thesisTrackRecord.horizonPending')}</dd>
                  ) : (
                    <dd className="mt-1 space-y-0.5 text-sm text-gray-200">
                      <p><span className="font-medium tabular-nums text-gray-100">{pct(stats.hit_rate)}</span> {scored != null && scored > 0
                        ? t('ui.thesisTrackRecord.hitRate', { hits: stats.hits, samples: scored })
                        : t('research.analystHistory.statDirection')}</p>
                      <p><span className="tabular-nums">{pct(stats.median_signed_error, true)}</span> {t('ui.thesisTrackRecord.medianError')}</p>
                      <p><span className="tabular-nums">{pct(stats.touched_rate)}</span> {t('ui.thesisTrackRecord.touched')}</p>
                    </dd>
                  )}
                </div>
              );
            })}
          </dl>
          {bestHorizon || minSamples > 0 ? (
            <p className="mt-3 text-xs text-gray-400" data-testid="thesis-track-record-best">
              {bestHorizon
                ? t('ui.thesisTrackRecord.best', { horizon: horizonLabel(bestHorizon) })
                : t('ui.thesisTrackRecord.bestInsufficient', { min: minSamples })}
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}
