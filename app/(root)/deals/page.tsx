import type { Metadata } from 'next';
import { InfoTip } from '@/components/ui/info-tip';

import { DealsList } from '@/components/deals/DealsList';
import { getPublicDeals } from '@/lib/actions/public-deals.actions';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { getT } from '@/lib/i18n/server';

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('discover.deals.metaTitle', 'discover.deals.intro');
}

export const dynamic = 'force-dynamic';
export const revalidate = 0;

/**
 * /deals: deals de fusión en efectivo (US) verificados en EDGAR, tras el flag
 * PUBLIC_DEALS_ENABLED del backend (apagado por defecto: la API responde 404
 * y aquí se declara que la sección no está activada, sin cifras).
 */
export default async function DealsPage() {
    const t = await getT();
    const result = await getPublicDeals();
    return (
        <main className="mx-auto w-full max-w-3xl">
            <h1 className="flex items-center gap-1 text-2xl font-semibold text-gray-100">{t('discover.deals.title')}<InfoTip label={t('discover.deals.title')}><p>{t('discover.deals.intro')}</p></InfoTip></h1>
            <div className="mt-6">
                {result.status === 'disabled' ? (
                    <p role="status" className="text-sm text-gray-300">{t('discover.deals.disabled')}</p>
                ) : result.status === 'unavailable' ? (
                    <div>
                        <p role="status" className="text-sm text-gray-300">{t('ui.system.unavailable', { feature: t('discover.deals.metaTitle') })}</p>
                        {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- reintentar requiere cargar de nuevo esta misma URL. */}
                        <a href="/deals" className="mt-2 inline-flex min-h-11 items-center text-sm font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200">
                            {t('common.actions.retry')}
                        </a>
                    </div>
                ) : result.deals.length === 0 ? (
                    <p role="status" className="text-sm text-gray-300">{t('discover.deals.empty')}</p>
                ) : (
                    <DealsList deals={result.deals} />
                )}
                {result.status === 'ok' && result.incomplete_hidden ? (
                    <p className="mt-3 text-xs text-gray-500">{t('discover.deals.incompleteHidden')}</p>
                ) : null}
            </div>
            <p className="mt-8 border-t border-gray-800 pt-4 text-xs text-gray-500">
                {t('discover.deals.disclaimer')}
            </p>
        </main>
    );
}
