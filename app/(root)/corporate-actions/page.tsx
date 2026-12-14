import type { Metadata } from 'next';
import { HistoryBackLink } from '@/components/common/HistoryBackLink';
import { ArrowLeft, Building2 } from 'lucide-react';
import CorporateActionsView from '@/components/corporate-actions/CorporateActionsView';
import BackendOffline from '@/components/system/BackendOffline';
import { getCorporateActions, getCorporateActionsSyncStatus, type CorporateActionRecord } from '@/lib/actions/corporate-actions.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT, getFormat } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { corporateActionsEmptyMessage } from '@/lib/research/corporate-actions-empty';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('corporateActions.meta.title', 'corporateActions.meta.description');
}

type PageProps = { searchParams: Promise<{ ticker?: string }> };

export default async function CorporateActionsPage({ searchParams }: PageProps) {
    const t = await getT();
    const f = await getFormat();
    const { ticker: rawTicker } = await searchParams;
    const ticker = rawTicker?.trim().toUpperCase() || null;
    let actions: CorporateActionRecord[];
    try {
        actions = await getCorporateActions();
    } catch (error) {
        // Antes un fallo de red se traducía en `[]` y la cuenta de eventos
        // llegaba a la pantalla: el usuario leía "0 eventos" con el motor
        // apagado, indistinguible de "no tienes eventos pendientes".
        if (isBackendUnavailableError(error)) {
            const retryHref = ticker ? `/corporate-actions?ticker=${encodeURIComponent(ticker)}` : '/corporate-actions';
            return <BackendOffline feature={t('corporateActions.meta.backendFeature')} retryHref={retryHref} />;
        }
        throw error;
    }

    const visibleCount = ticker
        ? actions.filter((action) => String(action.ticker ?? '').toUpperCase() === ticker).length
        : actions.length;
    // El recuento de cabecera sigue al filtro por defecto de la vista
    // («solo mi cartera»): contar los ajenos inflaba la cifra con ruido.
    const headerCount = ticker
        ? visibleCount
        : actions.filter((action) => action.no_position !== true).length;

    const syncStatus = visibleCount === 0
        ? await getCorporateActionsSyncStatus().catch(() => null)
        : null;

    const emptyMessage = visibleCount === 0
        ? (ticker
            ? t('corporateActions.emptyForTicker', { ticker })
            : corporateActionsEmptyMessage(syncStatus, f.locale, t))
        : undefined;

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            {ticker ? (
                <HistoryBackLink
                    className="inline-flex min-h-11 items-center gap-2 text-sm text-gray-500 hover:text-gray-200"
                    href={`/research/${encodeURIComponent(ticker)}`}
                >
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    {t('corporateActions.backToTicker', { ticker })}
                </HistoryBackLink>
            ) : null}
            <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <p className="text-sm font-semibold uppercase text-teal-300">{t('corporateActions.header.eyebrow')}</p>
                    <h1 className="mt-1 text-3xl font-bold text-gray-100">{t('corporateActions.header.title')}</h1>
                </div>
                <div className="flex items-center gap-2 rounded-lg border border-gray-800 bg-surface-1 px-3 py-2 text-sm text-gray-300">
                    <Building2 className="h-4 w-4 text-teal-300" />
                    {t(headerCount === 1 ? 'corporateActions.header.countOne' : 'corporateActions.header.count', { n: f.formatNumber(headerCount, { maximumFractionDigits: 0 }) })}
                </div>
            </header>

            <CorporateActionsView emptyMessage={emptyMessage} initialActions={actions} ticker={ticker} />
        </main>
    );
}
