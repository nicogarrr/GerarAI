import type { Metadata } from 'next';
import Link from 'next/link';
import { HistoryBackLink } from '@/components/common/HistoryBackLink';
import { ArrowLeft, Building2 } from 'lucide-react';
import CorporateActionsView from '@/components/corporate-actions/CorporateActionsView';
import BackendOffline from '@/components/system/BackendOffline';
import { getCorporateActions, getCorporateActionsSyncStatus, type CorporateActionRecord } from '@/lib/actions/corporate-actions.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT, getFormat } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { corporateActionsEmptyMessage } from '@/lib/research/corporate-actions-empty';
import { corporateActionsHeaderCounts, dedupeCorporateActions } from '@/lib/research/corporate-actions-list';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('corporateActions.meta.title', 'corporateActions.meta.description');
}

type PageProps = { searchParams: Promise<{ ticker?: string | string[] }> };

export default async function CorporateActionsPage({ searchParams }: PageProps) {
    const t = await getT();
    const { ticker: rawTicker } = await searchParams;
    const tickers = [...new Set((rawTicker === undefined ? [] : [rawTicker].flat()).map((value) => value.trim().toUpperCase()))];
    // Si el enlace pide empresas distintas, elegir la primera o quitar el
    // filtro enseñaría eventos que el usuario no ha confirmado que quiere ver.
    if (rawTicker !== undefined && (tickers.length !== 1 || !tickers[0])) {
        return (
            <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-[1600px] flex-col gap-6">
                <h1 className="text-3xl font-bold text-gray-100">{t('corporateActions.header.title')}</h1>
                <div className="rounded-xl border border-gray-800 bg-surface-1 p-4 text-sm text-gray-300">
                    <p role="alert">{t('corporateActions.filter.invalidTicker')}</p>
                    <Link className="mt-2 inline-flex min-h-11 items-center rounded-lg px-3 text-teal-300 hover:bg-surface-2" href="/corporate-actions">
                        {t('corporateActions.filter.openUnfiltered')}
                    </Link>
                </div>
            </main>
        );
    }
    const ticker = tickers[0] ?? null;
    const f = await getFormat();
    let actions: CorporateActionRecord[];
    try {
        // Mismo universo que la tabla: un evento duplicado en BD no
        // cuenta dos veces en la cabecera ni se pinta dos veces.
        actions = dedupeCorporateActions(await getCorporateActions(), ticker);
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

    // Cabecera = filas que la tabla muestra al abrir. Antes anunciaba
    // «13 en tu cartera» con 1 fila visible: los otros 12 eran históricos
    // ocultos por defecto. Ahora visibles e históricos ocultos se nombran.
    const counts = corporateActionsHeaderCounts(actions, ticker);
    const visibleCount = counts.visible;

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
                    {counts.historicalHidden > 0
                        ? t(ticker ? 'corporateActions.header.countHistorical' : 'corporateActions.header.scopeHistorical', {
                            visible: f.formatNumber(counts.visible, { maximumFractionDigits: 0 }),
                            historical: f.formatNumber(counts.historicalHidden, { maximumFractionDigits: 0 }),
                            total: f.formatNumber(counts.total, { maximumFractionDigits: 0 }),
                        })
                        : ticker
                            ? t(visibleCount === 1 ? 'corporateActions.header.countOne' : 'corporateActions.header.count', { n: f.formatNumber(visibleCount, { maximumFractionDigits: 0 }) })
                            : t('corporateActions.header.scope', { mine: f.formatNumber(counts.visible, { maximumFractionDigits: 0 }), total: f.formatNumber(counts.total, { maximumFractionDigits: 0 }) })}
                </div>
            </header>

            <CorporateActionsView emptyMessage={emptyMessage} initialActions={actions} ticker={ticker} />
        </main>
    );
}
