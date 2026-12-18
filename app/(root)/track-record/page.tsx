import type { Metadata } from 'next';
import Link from 'next/link';

import { DecisionLedgerPanel } from '@/components/research/DecisionLedgerPanel';
import { ThesisTrackRecordCard } from '@/components/research/ThesisTrackRecordCard';
import { TrackRecordCompanyList, type TrackRecordCompanyRow } from '@/components/research/TrackRecordCompanyList';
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
  type HorizonInput = { samples: number; direction_samples?: number | null; hits: number; hit_rate?: number | null };
  const horizonRow = (stats: HorizonInput | undefined): TrackRecordCompanyRow['horizons']['6M'] => {
    if (!stats) return null;
    const { samples, direction_samples: scored, hits, hit_rate: rate } = stats;
    if (!Number.isInteger(samples) || samples <= 0 || !Number.isInteger(hits) || hits < 0 || hits > samples) return null;
    if (scored != null && (!Number.isInteger(scored) || scored < hits || scored > samples)) return null;
    // Maduró, pero el motor no pudo evaluar ninguna dirección: N/D, no pendiente.
    if (scored === 0) return rate === null ? { hits, hit_rate: null, direction_samples: 0 } : null;
    if (rate == null || !Number.isFinite(rate) || rate < 0 || rate > 1) return null;
    if (scored != null) {
      // Mismo redondeo a cuatro decimales que la tarjeta y el motor.
      if (Math.abs(rate - hits / scored) > 0.00005 + Number.EPSILON) return null;
    } else {
      // Compatibilidad con respuestas anteriores: validar la plausibilidad
      // de la tasa, pero no reconstruir ni enseñar su denominador.
      if (hits === 0 ? rate !== 0 : rate === 0) return null;
      if (hits > 0) {
        const implied = hits / rate;
        if (implied > samples + 0.02 || Math.abs(implied - Math.round(implied)) > 0.02) return null;
      }
    }
    return { hits, hit_rate: rate, direction_samples: scored ?? null };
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
                  '6M': horizonRow(item.horizons?.['6M']),
                  '12M': horizonRow(item.horizons?.['12M']),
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
