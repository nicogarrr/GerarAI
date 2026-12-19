import type { Metadata } from 'next';
import Link from 'next/link';

import BackendOffline from '@/components/system/BackendOffline';
import { InfoTip } from '@/components/ui/info-tip';
import { getInvestors } from '@/lib/actions/investors.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { ownershipNote } from '@/lib/research/ownership-display';

import { InvestorSelector } from './_components/InvestorSelector';
import { InvestorAvatar } from './_components/Avatar';
import { SyncPortfoliosButton } from './_components/SyncPortfoliosButton';
import { periodLabel, usd } from './_components/format';
import { Pagination, paginate } from './_components/Pagination';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('investors.hub.title', 'investors.hub.description');
}

const PAGE_SIZE = 12;

type PageProps = {
    searchParams: Promise<{ pagina?: string }>;
};

export default async function InvestorsPage({ searchParams }: PageProps) {
    const { pagina } = await searchParams;
    const t = await getT();
    const { locale, formatNumber, na } = await getFormat();
    let data: Awaited<ReturnType<typeof getInvestors>>;
    try {
        data = await getInvestors();
    } catch (error) {
        if (isBackendUnavailableError(error)) {
            return <BackendOffline feature={t('investors.hub.title')} retryHref="/inversores" />;
        }
        throw error;
    }

    const paged = paginate(data.investors, pagina, PAGE_SIZE);
    // Sin ningún 13F descargado, el hub ofrece la acción real en vez de una
    // lista de "sin sincronizar".
    const noneSynced = data.investors.length > 0 && data.investors.every((investor) => !investor.report_date);

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-5xl flex-col gap-6 overflow-x-clip">
            <header className="flex flex-col gap-3">
                {/* Conteo junto al título y explicación tras la (i): sin esto
                    un principiante solo veía «13F» sin saber qué es ni cuántos
                    inversores hay (la descripción solo vivía en el meta). */}
                <h1 className="flex items-center gap-1 text-3xl font-semibold text-gray-100">
                    {t('investors.hub.title')}
                    {data.investors.length > 0 ? (
                        <span className="text-xl font-medium text-gray-400">
                            ({formatNumber(data.investors.length, { maximumFractionDigits: 0 })})
                        </span>
                    ) : null}
                    <InfoTip label={t('investors.hub.title')}><p>{t('investors.hub.description')}</p></InfoTip>
                </h1>
            </header>

            {data.investors.length === 0 ? (
                <div className="flex flex-col items-center gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-8 text-center">
                    <p className="text-gray-300">{t('investors.hub.noneSynced')}</p>
                    <Link
                        className="inline-flex min-h-11 items-center rounded-lg border border-teal-500/40 px-4 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200"
                        href="/inversores/aprender"
                    >
                        {t('nav.items.aprender')}
                    </Link>
                </div>
            ) : (
                <InvestorSelector investors={data.investors} />
            )}

            {noneSynced ? (
                <div className="flex flex-col items-center gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-8 text-center">
                    <p className="text-gray-300">{t('investors.hub.noneSynced')}</p>
                    <SyncPortfoliosButton />
                </div>
            ) : null}

            <ul className="grid min-w-0 grid-cols-1 gap-4 sm:grid-cols-2">
                {paged.items.map((investor, index) => (
                    <li className="min-w-0" key={investor.slug}>
                        <Link
                            className="flex h-full flex-col gap-4 rounded-2xl border border-gray-800 bg-surface-1 p-6 transition-colors hover:border-gray-700"
                            href={`/inversores/${investor.slug}`}
                        >
                            <span className="flex items-center gap-4">
                                {/* Primera fila visible: prioridad; resto lazy (benchmark: imágenes pendientes). */}
                                <InvestorAvatar name={investor.name} priority={index < 2} slug={investor.slug} />
                                <span className="min-w-0">
                                    <span className="block truncate text-base font-medium text-gray-100">{investor.name}</span>
                                    <span className="block truncate text-sm text-gray-500">{investor.firm}</span>
                                </span>
                            </span>
                            {investor.report_date ? (
                                <span className="flex items-end justify-between gap-4">
                                    <span>
                                        <span className="block text-2xl font-semibold text-gray-100">{usd(investor.value_usd_thousands, investor.report_date, locale)}</span>
                                        <span className="block text-xs text-gray-500">
                                            {investor.positions !== null
                                                ? t('investors.hub.positions', {
                                                      count: formatNumber(investor.positions, { maximumFractionDigits: 0 }),
                                                  })
                                                : na}
                                        </span>
                                    </span>
                                    <span className="text-right text-xs text-gray-500">
                                        {t('investors.hub.portfolioAt', { date: periodLabel(investor.report_date, locale) })}
                                        {investor.coverage === 'partial' ? (
                                            <span className="block text-gray-400">{t('investors.hub.partial')}</span>
                                        ) : null}
                                    </span>
                                </span>
                            ) : (
                                <span className="text-sm text-gray-500">
                                    {investor.has_13f
                                        ? t('investors.hub.unsynced13f')
                                        : investor.has_public_profile
                                          ? t('investors.hub.publicHoldings')
                                          : t('investors.hub.no13f')}
                                </span>
                            )}
                            {investor.report_date && investor.note ? (
                                <span className="text-xs text-gray-400">{ownershipNote(investor.note, locale)}</span>
                            ) : null}
                        </Link>
                    </li>
                ))}
            </ul>

            <Pagination basePath="/inversores" page={paged.page} total={paged.total} />

            <p className="text-xs text-gray-500">{t('investors.hub.sourceNote')} {t('investors.hub.photosNote')}</p>
        </main>
    );
}
