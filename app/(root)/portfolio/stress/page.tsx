import { TickerSearchInput } from '@/components/search/TickerSearchInput';
import type { Metadata } from 'next';
import Link from 'next/link';
import { InfoTip } from '@/components/ui/info-tip';
import HistoricalStressView from '@/components/historical-stress/HistoricalStressView';
import BackendOffline from '@/components/system/BackendOffline';
import { getHistoricalStress } from '@/lib/actions/historical-stress.actions';
import type { HistoricalStressReport } from '@/types/historical-stress';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT } from '@/lib/i18n/server';
import { ExperienceLevelLink, PlainSummary } from '@/components/ui/experience-mode';

export const dynamic = 'force-dynamic';
export async function generateMetadata(): Promise<Metadata> {
    const ti = await getT();
    return { title: ti('portfolio.stressPage.metaTitle'), description: ti('portfolio.stressPage.metaDescription') };
}

export default async function HistoricalStressPage({ searchParams }: { searchParams: Promise<{ ticker?: string | string[] }> }) {
    const ti = await getT();
    const { ticker: raw } = await searchParams;
    const ticker = typeof raw === 'string' ? raw.trim().toUpperCase() : undefined;
    if (Array.isArray(raw) || (ticker && !/^[A-Z0-9^][A-Z0-9.^=-]{0,19}$/.test(ticker))) {
        return <main id="content" className="mx-auto w-full max-w-[1600px]"><p>{ti('portfolio.stressPage.invalidTicker')}</p><Link href="/portfolio/stress">{ti('portfolio.stressPage.back')}</Link></main>;
    }
    let report: HistoricalStressReport;
    try {
        report = await getHistoricalStress(ticker);
    } catch (error) {
        if (isBackendUnavailableError(error)) return <BackendOffline feature={ti('portfolio.stressPage.featureName')} retryHref={ticker ? `/portfolio/stress?ticker=${encodeURIComponent(ticker)}` : '/portfolio/stress'} />;
        throw error;
    }
        return <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6">
            <header className="border-b border-gray-800 pb-5">
                <Link className="inline-flex min-h-11 items-center text-sm text-teal-300" href="/portfolio/intelligence">{ti('portfolio.stressPage.intelligenceLink')}</Link>
                <h1 className="mt-3 flex items-center gap-1 text-3xl font-bold text-gray-100">{ti('portfolio.stressPage.title')}<InfoTip label={ti('portfolio.stressPage.title')}><p>{ti('portfolio.stressPage.subtitle')}</p></InfoTip></h1>
                <div className="mt-3 flex flex-col items-stretch gap-3 sm:flex-row sm:flex-wrap sm:items-start">
                    <div className="w-full min-w-0 max-w-3xl flex-1">
                        <PlainSummary nextStep={ti('portfolio.stressPage.plainNext')}>
                            {ti('portfolio.stressPage.subtitle')}
                        </PlainSummary>
                    </div>
                    <ExperienceLevelLink className="self-start" />
                </div>
                <form aria-label={ti('portfolio.stressPage.filterFormAria')} method="get" className="mt-4 flex flex-wrap items-end gap-3 [&>*]:min-w-0">
                    <label className="min-w-0 flex-1 basis-40 text-sm text-gray-400 sm:flex-none">
                        {ti('portfolio.stressPage.companyLabel')}
                        <TickerSearchInput
                            className="mt-1 block min-h-11 w-full max-w-full rounded border border-gray-700 bg-surface-1 px-3 py-2 text-gray-100 sm:w-40"
                            name="ticker"
                            maxLength={20}
                            defaultValue={ticker}
                            placeholder="AAPL"
                        />
                    </label>
                    <button className="min-h-11 min-w-11 rounded bg-teal-800 px-4 py-2 text-sm text-white" type="submit">{ti('portfolio.stressPage.analyze')}</button>
                    <Link className="inline-flex min-h-11 min-w-11 items-center px-2 py-2 text-sm text-teal-300" href="/portfolio/stress">{ti('portfolio.stressPage.myPortfolio')}</Link>
                </form>
            </header>
            <HistoricalStressView report={report} />
        </main>;
}
