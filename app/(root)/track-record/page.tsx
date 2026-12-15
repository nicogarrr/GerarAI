import type { Metadata } from 'next';
import Link from 'next/link';

import { DecisionLedgerPanel } from '@/components/research/DecisionLedgerPanel';
import { ThesisTrackRecordCard } from '@/components/research/ThesisTrackRecordCard';
import { TrackRecordCompanyList } from '@/components/research/TrackRecordCompanyList';
import { EmptyState } from '@/components/ui/empty-state';
import { PageHeader } from '@/components/ui/page-header';
import { getDecisionLedger } from '@/lib/actions/decision-ledger.actions';
import { getTenantTrackRecord } from '@/lib/actions/thesis-track-record.actions';
import { getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { TrackRecordMain } from './TrackRecordMain';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('research.trackRecordPage.metaTitle', 'research.trackRecordPage.metaDescription');
}

export default async function TrackRecordPage() {
  const t = await getT();
  const [rawData, ledger] = await Promise.all([getTenantTrackRecord(), getDecisionLedger()]);
  // Sin duplicados por empresa («asts»/«ASTS» cuenta una vez en la
  // muestra pendiente y en la lista) y conteos solo si cuadran:
  // hits/samples imposibles cuentan como pendientes, no «250 % (5/2)».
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
    // no cuadra con ningún denominador y no cuenta como acierto.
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
          {data.tickers.length > 0 ? (
            <TrackRecordCompanyList
              rows={data.tickers.map((item) => ({
                ticker: item.ticker,
                horizons: {
                  '6M': saneStats(item.horizons?.['6M']) && item.horizons?.['6M']
                    ? { hits: item.horizons['6M'].hits, samples: item.horizons['6M'].samples, hit_rate: item.horizons['6M'].hit_rate as number }
                    : null,
                  '12M': saneStats(item.horizons?.['12M']) && item.horizons?.['12M']
                    ? { hits: item.horizons['12M'].hits, samples: item.horizons['12M'].samples, hit_rate: item.horizons['12M'].hit_rate as number }
                    : null,
                },
              }))}
            />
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
