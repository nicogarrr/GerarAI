import type { Metadata } from 'next';
import Link from 'next/link';

import { DecisionLedgerPanel } from '@/components/research/DecisionLedgerPanel';
import { ThesisTrackRecordCard } from '@/components/research/ThesisTrackRecordCard';
import { EmptyState } from '@/components/ui/empty-state';
import { PageHeader } from '@/components/ui/page-header';
import { getDecisionLedger } from '@/lib/actions/decision-ledger.actions';
import { getTenantTrackRecord } from '@/lib/actions/thesis-track-record.actions';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { TrackRecordMain } from './TrackRecordMain';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('research.trackRecordPage.metaTitle', 'research.trackRecordPage.metaDescription');
}

export default async function TrackRecordPage() {
  const t = await getT();
  const f = await getFormat();
  const [rawData, ledger] = await Promise.all([getTenantTrackRecord(), getDecisionLedger()]);
  // Sin duplicados por empresa («asts»/«ASTS» cuenta una vez en la
  // muestra pendiente y en la lista) y conteos solo si cuadran:
  // hits/samples imposibles se leen N/D, no «250 % (5/2)».
  const seenTickers = new Set<string>();
  const tickers = (Array.isArray(rawData?.tickers) ? rawData.tickers : []).filter((item) => {
    const key = typeof item?.ticker === 'string' ? item.ticker.trim().toUpperCase() : '';
    if (!key || seenTickers.has(key)) return false;
    seenTickers.add(key);
    return true;
  }).map((item) => ({ ...item, ticker: item.ticker.trim().toUpperCase() }));
  const data = rawData ? { ...rawData, tickers } : rawData;
  const saneStats = (stats: { samples: number; hits: number; hit_rate: number | null } | undefined) => {
    if (!stats) return false;
    if (!Number.isInteger(stats.samples) || stats.samples <= 0) return false;
    if (!Number.isInteger(stats.hits) || stats.hits < 0 || stats.hits > stats.samples) return false;
    if (stats.hit_rate === null || !Number.isFinite(stats.hit_rate)) return false;
    if (stats.hit_rate < 0 || stats.hit_rate > 1) return false;
    // La tasa debe poder salir de hits/denominador con denominador entero
    // <= samples (el motor excluye muestras sin dirección): «90 % (1/10)»
    // no cuadra con ningún denominador y se lee N/D, no como acierto.
    if (stats.hits === 0) return stats.hit_rate === 0;
    if (stats.hit_rate === 0) return false;
    const denominator = stats.hits / stats.hit_rate;
    return denominator <= stats.samples + 0.02 &&
      Math.abs(denominator - Math.round(denominator)) <= 0.02;
  };

  return (
    <TrackRecordMain>
      <PageHeader
        title={t('research.trackRecordPage.title')}
        description={t('research.trackRecordPage.description')}
      />

      {data ? (
        <>
          <ThesisTrackRecordCard data={data} />
          {(() => {
            // Muestra pendiente listada: empresas cuyo horizonte aún no ha
            // madurado (sin muestras), no solo un «n/d» en la tabla.
            const pending = data.tickers.filter((item) =>
              (['6M', '12M'] as const).some((h) => (item.horizons?.[h]?.samples ?? 0) === 0));
            return pending.length > 0 ? (
              <section className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5" data-testid="track-record-pending-sample">
                <h2 className="text-sm font-semibold tracking-tight text-gray-100">{t('research.trackRecordPage.pendingTitle')}</h2>
                <p className="mt-1 text-xs leading-5 text-gray-400">
                  {t('research.trackRecordPage.pendingBody', { count: pending.length })}
                </p>
                <ul className="mt-3 flex flex-wrap gap-2">
                  {pending.slice(0, 24).map((item) => (
                    <li key={item.ticker}>
                      <Link className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-gray-700/60 px-3 text-sm text-gray-200 hover:border-teal-500/40 hover:text-teal-200" href={`/research/${encodeURIComponent(item.ticker)}`}>
                        <span className="font-mono font-semibold">{item.ticker}</span>
                        <span className="text-xs text-gray-500">
                          {(['6M', '12M'] as const).filter((h) => (item.horizons?.[h]?.samples ?? 0) === 0).join(' · ')}
                        </span>
                      </Link>
                    </li>
                  ))}
                  {pending.length > 24 ? (
                    <li className="inline-flex min-h-11 items-center rounded-lg border border-gray-700/60 px-3 text-sm text-gray-400">
                      +{pending.length - 24}
                    </li>
                  ) : null}
                </ul>
              </section>
            ) : null;
          })()}
          {data.tickers.length > 0 ? (
            <section className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5">
              <h2 className="text-sm font-semibold tracking-tight text-gray-100">{t('research.trackRecordPage.byCompany')}</h2>
              <ul className="mt-3 divide-y divide-gray-700/40">
                {data.tickers.map((item) => (
                  <li key={item.ticker} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                    <Link
                      className="inline-flex min-h-11 items-center font-mono font-semibold text-teal-300 transition-colors hover:text-teal-200"
                      data-track-anchor={`company:${item.ticker}`}
                      href={`/research/${encodeURIComponent(item.ticker)}`}
                    >
                      {item.ticker}
                    </Link>
                    <span className="flex flex-wrap items-center gap-2 text-xs">
                      {(['6M', '12M'] as const).map((horizon) => {
                        const stats = item.horizons?.[horizon];
                        const hasSamples = saneStats(stats);
                        const value = hasSamples && stats
                          ? `${horizon}: ${f.formatPercent(stats.hit_rate, { fromRatio: true, digits: 0 })} (${stats.hits}/${stats.samples})`
                          : `${horizon}: ${f.na}`;
                        const tone = !hasSamples || stats?.hit_rate == null
                          ? 'text-gray-400'
                          : stats.hit_rate >= 0.5
                            ? 'text-good'
                            : 'text-gray-300';
                        return (
                          <span
                            className={`rounded-md border border-gray-700/50 bg-surface-2/50 px-2 py-1 tabular-nums ${tone}`}
                            key={horizon}
                          >
                            {value}
                          </span>
                        );
                      })}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            <EmptyState
              title={t('research.trackRecordPage.emptyTitle')}
              description={t('research.trackRecordPage.emptyGuide')}
              action={(
                <Link className="inline-flex min-h-11 items-center rounded-lg border border-teal-500/40 px-4 text-sm font-medium text-teal-300 transition-colors hover:text-teal-200" href="/research">
                  {t('research.trackRecordPage.emptyCta')}
                </Link>
              )}
            />
          )}
        </>
      ) : (
        <p role="alert" className="rounded-xl border border-gray-600/40 bg-gray-800/20 p-4 text-sm text-gray-300">
          {t('research.trackRecordPage.unavailable')}
        </p>
      )}

      <DecisionLedgerPanel data={ledger} />

      <p className="text-xs leading-5 text-gray-500">{t('research.trackRecordPage.note')}</p>
      <Link className="inline-flex min-h-11 items-center text-sm font-medium text-teal-300 transition-colors hover:text-teal-200" href="/research">{t('research.trackRecordPage.back')}</Link>
    </TrackRecordMain>
  );
}
