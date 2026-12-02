import type { Metadata } from 'next';
import Link from 'next/link';

import { ThesisTrackRecordCard } from '@/components/research/ThesisTrackRecordCard';
import { getTenantTrackRecord } from '@/lib/actions/thesis-track-record.actions';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageMetadata('research.trackRecordPage.metaTitle', 'research.trackRecordPage.metaDescription');
}

export default async function TrackRecordPage() {
  const t = await getT();
  const f = await getFormat();
  const data = await getTenantTrackRecord();

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <header>
        <p className="text-xs font-semibold uppercase tracking-wide text-teal-300">{t('research.trackRecordPage.kicker')}</p>
        <h1 className="mt-1 text-2xl font-bold text-gray-100">{t('research.trackRecordPage.title')}</h1>
        <p className="mt-2 text-sm leading-6 text-gray-400">{t('research.trackRecordPage.description')}</p>
      </header>

      {data ? (
        <>
          <ThesisTrackRecordCard data={data} />
          {data.tickers.length > 0 ? (
            <section className="rounded-xl border border-gray-800 bg-surface-1 p-4">
              <h2 className="text-sm font-semibold text-gray-100">{t('research.trackRecordPage.byCompany')}</h2>
              <ul className="mt-3 divide-y divide-gray-800">
                {data.tickers.map((item) => (
                  <li key={item.ticker} className="flex flex-wrap items-baseline justify-between gap-2 py-2 text-sm">
                    <Link className="inline-flex min-h-11 items-center font-mono font-semibold text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(item.ticker)}`}>
                      {item.ticker}
                    </Link>
                    <span className="text-gray-400">
                      {(['6M', '12M'] as const).map((horizon) => {
                        const stats = item.horizons?.[horizon];
                        const value = stats && stats.samples > 0
                          ? `${horizon}: ${f.formatPercent(stats.hit_rate, { fromRatio: true, digits: 0 })} (${stats.hits}/${stats.samples})`
                          : `${horizon}: ${f.na}`;
                        return <span className="ml-3" key={horizon}>{value}</span>;
                      })}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </>
      ) : (
        <p role="alert" className="rounded-lg border border-amber-900/50 bg-amber-950/20 p-4 text-sm text-amber-200">
          {t('research.trackRecordPage.unavailable')}
        </p>
      )}

      <p className="text-xs leading-5 text-gray-500">{t('research.trackRecordPage.note')}</p>
      <Link className="inline-flex min-h-11 items-center text-sm text-teal-300 hover:text-teal-200" href="/research">{t('research.trackRecordPage.back')}</Link>
    </main>
  );
}
