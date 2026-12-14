import { getFormat, getT } from '@/lib/i18n/server';
import type {
  RecommendationHistory,
  RecommendationHorizonSummary,
  RecommendationVerdict,
} from '@/lib/research/recommendations';

/**
 * Validación histórica del motor de recomendaciones (P7): qué pasó después
 * de cada veredicto a 3M/6M/12M frente a SPY, con la n honesta (empresas
 * distintas, no solo observaciones diarias solapadas) y el IC95 de Wilson
 * de la tasa de acierto. El agregado ya existía en
 * GET /api/recommendations/history y en el Cerebro; esta es la superficie
 * que le faltaba. Sin horizontes vencidos se declara el estado
 * (pending/no_data), nunca se rellena una cifra.
 */

const VERDICT_ORDER: RecommendationVerdict[] = [
  'estudiar',
  'vigilar',
  'no_prioritaria',
  'sin_base',
];
const HORIZONS = ['3M', '6M', '12M'] as const;
const SCORE_BUCKETS = ['<40', '40-59', '60-79', '80+'] as const;

type Row = { group: string; horizon: string; summary: RecommendationHorizonSummary };

function rowsOf(
  groups: Record<string, Record<string, RecommendationHorizonSummary>>,
  order: readonly string[],
): Row[] {
  const rows: Row[] = [];
  for (const group of order) {
    for (const horizon of HORIZONS) {
      const summary = groups[group]?.[horizon];
      if (summary && summary.samples > 0) rows.push({ group, horizon, summary });
    }
  }
  return rows;
}

export async function RecommendationsHistoryPanel({
  history,
  unavailable,
}: {
  history: RecommendationHistory | null;
  unavailable: boolean;
}) {
  const t = await getT();
  const fmt = await getFormat();
  const verdictLabel = (verdict: string): string => {
    switch (verdict) {
      case 'estudiar':
        return t('recommendations.history.verdictEstudiar');
      case 'vigilar':
        return t('recommendations.history.verdictVigilar');
      case 'no_prioritaria':
        return t('recommendations.history.verdictNoPrioritaria');
      case 'sin_base':
        return t('recommendations.history.verdictSinBase');
      default:
        return verdict;
    }
  };

  const table = (rows: Row[], label: (group: string) => string) => (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[34rem] text-left text-sm">
        <thead>
          <tr className="border-b border-gray-800 text-gray-400">
            <th scope="col" className="py-2 pr-3 font-medium">
              {t('recommendations.history.colGroup')}
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              {t('recommendations.history.colHorizon')}
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              {t('recommendations.history.colSamples')}
            </th>
            <th scope="col" className="py-2 pr-3 font-medium">
              {t('recommendations.history.colMedianExcess', {
                benchmark: history?.benchmark_ticker ?? 'SPY',
              })}
            </th>
            <th scope="col" className="py-2 font-medium">
              {t('recommendations.history.colBeat', {
                benchmark: history?.benchmark_ticker ?? 'SPY',
              })}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ group, horizon, summary }) => (
            <tr key={`${group}-${horizon}`} className="border-b border-gray-800/60">
              <th scope="row" className="py-2 pr-3 font-medium text-gray-100">
                {label(group)}
              </th>
              <td className="py-2 pr-3 text-gray-300">{horizon}</td>
              <td className="py-2 pr-3 text-gray-300">
                {t('recommendations.history.samplesCell', {
                  samples: summary.samples,
                  companies: summary.distinct_companies,
                })}
                {summary.few_samples ? (
                  <span className="ml-2 text-amber-200">
                    {t('recommendations.history.fewSamples', {
                      min: history?.min_samples ?? 0,
                    })}
                  </span>
                ) : null}
              </td>
              <td className="py-2 pr-3 text-gray-300">
                {fmt.formatPercent(summary.median_excess_return, {
                  digits: 1,
                  signDisplay: 'always',
                })}
              </td>
              <td className="py-2 text-gray-300">
                {fmt.formatPercent(summary.beat_benchmark_rate, { digits: 0 })}
                {summary.beat_benchmark_rate_ci95 ? (
                  <span className="text-gray-400">
                    {' '}
                    {t('recommendations.history.ci95', {
                      low: fmt.formatPercent(summary.beat_benchmark_rate_ci95[0], {
                        digits: 0,
                      }),
                      high: fmt.formatPercent(summary.beat_benchmark_rate_ci95[1], {
                        digits: 0,
                      }),
                    })}
                  </span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  const verdictRows = history ? rowsOf(history.by_verdict, VERDICT_ORDER) : [];
  const bucketRows = history ? rowsOf(history.by_score_bucket, SCORE_BUCKETS) : [];

  return (
    <section
      aria-labelledby="recommendations-history-title"
      className="mt-8 rounded-lg border border-gray-800 bg-gray-900/60 p-4"
      data-testid="recommendations-history"
    >
      <h2 id="recommendations-history-title" className="text-base font-semibold text-gray-50">
        {t('recommendations.history.title')}
      </h2>
      {unavailable || !history ? (
        <p role="status" className="mt-2 text-sm text-amber-200">
          {t('recommendations.history.unavailable')}
        </p>
      ) : history.status === 'no_data' ? (
        <p className="mt-2 text-sm text-gray-400">{t('recommendations.history.noData')}</p>
      ) : history.status === 'pending' || verdictRows.length === 0 ? (
        <p className="mt-2 text-sm text-gray-400">
          {history.first_maturity_date
            ? t('recommendations.history.pending', {
                snapshots: history.snapshots,
                maturity: fmt.formatDate(history.first_maturity_date),
              })
            : t('recommendations.history.pendingNoDate', {
                snapshots: history.snapshots,
              })}
        </p>
      ) : (
        <>
          <p className="mt-2 text-sm text-gray-400">
            {t('recommendations.history.description', {
              benchmark: history.benchmark_ticker,
              snapshots: history.snapshots,
            })}
          </p>
          <div className="mt-3">{table(verdictRows, verdictLabel)}</div>
          {bucketRows.length > 0 ? (
            <details className="mt-3">
              <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-sky-300">
                {t('recommendations.history.byScore')}
              </summary>
              {table(bucketRows, (bucket) => bucket)}
            </details>
          ) : null}
          <p className="mt-3 text-sm text-gray-400">{t('recommendations.history.note')}</p>
        </>
      )}
    </section>
  );
}
