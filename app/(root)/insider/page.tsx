import type { Metadata } from 'next';
import { Suspense } from 'react';
import { cookies } from 'next/headers';
import { HistoryBackLink } from '@/components/common/HistoryBackLink';
import { ArrowLeft } from 'lucide-react';
import Link from 'next/link';
import InsiderFeed, { InsiderFeedFilters } from '@/components/insider/InsiderFeed';
import InsiderOperationsView from '@/components/insider/InsiderOperationsView';
import InsiderSignalsView from '@/components/insider/InsiderSignalsView';
import { loadPoliticiansSection, PoliticiansListSection, type PoliticiansSearchParams } from '@/components/insider/PoliticiansListSection';
import BackendOffline from '@/components/system/BackendOffline';
import {
    getInsiderFeed,
    getInsiderFilings,
    getInsiderOperations,
    getInsiderSignals,
    type InsiderFeedResult,
    type InsiderFilingsResult,
    type InsiderOperationsResult,
    type InsiderSignalsResult,
} from '@/lib/actions/insider.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { isAppError, isAuthError } from '@/lib/types/errors';
import { getLocale, getT } from '@/lib/i18n/server';
import type { Locale } from '@/lib/i18n/locale';
import { PlainSummary } from '@/components/ui/experience-mode';
import { Skeleton } from '@/components/ui/skeleton';
import { Card } from '@/components/ui/card';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { EXPERIENCE_MODE_COOKIE, resolveExperienceMode } from '@/lib/ui/experience-mode';
import { firstSearchParam } from '@/lib/research/index-filter';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('insider.meta.title'),
        description: t('insider.meta.description'),
    };
}

type PageProps = {
    // RM-12: claves repetidas llegan como array; se toma el primer valor.
    searchParams: Promise<{ ticker?: string | string[]; lado?: string | string[]; dias?: string | string[]; vista?: string | string[] } & PoliticiansSearchParams>;
};

/** Un 4xx (ticker sin CIK, sin filings) es "no hay datos de este ticker", no
 *  el motor caído: se deja que la vista muestre su estado vacío. Excepción:
 *  401/403 no es "sin datos", es sesión caducada o acceso denegado - se
 *  propaga (isAuthError) en vez de tragarlo como ticker desconocido. */
function isUnknownTicker(error: unknown): boolean {
    return isAppError(error) && error.statusCode >= 400 && error.statusCode < 500 && !isAuthError(error);
}

/**
 * Shell inmediato + streaming por sección (retest 15-dic, frío): antes la
 * página esperaba feed + agregado (o políticos, o señales + filings)
 * antes de pintar nada y en frío solo se veía el esqueleto de ruta hasta
 * la lectura más lenta. Ahora título, pestañas, filtros y buscador
 * pintan al instante y cada lectura llega en su propio Suspense con
 * esqueleto de su forma. Mismos datos y mismos estados honestos.
 *
 * Nivel Simple: la pestaña y el título dicen «Compras de directivos»,
 * no «Insider» (la navegación ya era llana; la propia página no).
 */
export default async function InsiderPage({ searchParams }: PageProps) {
    const t = await getT();
    const locale = await getLocale();
    const query = await searchParams;
    const rawTicker = firstSearchParam(query.ticker);
    const lado = firstSearchParam(query.lado);
    const dias = firstSearchParam(query.dias);
    const vista = firstSearchParam(query.vista);
    const politiciansTab = !rawTicker && (vista === 'politicos'
        || ['camara', 'partido', 'orden', 'q', 'n', 'pagina'].some((key) => query[key as keyof PoliticiansSearchParams]));
    const side = lado === 'buy' || lado === 'sell' ? lado : 'all';
    const days = [30, 365].includes(Number(dias)) ? Number(dias) : 90;
    const ticker = rawTicker.trim().toUpperCase() || null;
    const params = new URLSearchParams();
    if (ticker) params.set('ticker', ticker);
    if (lado) params.set('lado', lado);
    if (dias) params.set('dias', dias);
    const queryString = params.toString();
    const retryHref = queryString ? `/insider?${queryString}` : '/insider';
    const user = await requireAuthenticatedUser().catch(() => null);
    const mode = resolveExperienceMode(
        user?.experienceMode,
        (await cookies()).get(EXPERIENCE_MODE_COOKIE)?.value,
    );
    const simple = mode === 'principiante';
    const pageTitle = simple ? t('insider.header.titlePlain') : t('insider.header.title');
    const tabInsider = simple ? t('insider.header.tabInsiderPlain') : t('insider.header.tabInsider');

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col gap-6 overflow-x-clip">
            {ticker ? (
                <HistoryBackLink
                    className="inline-flex min-h-11 items-center gap-2 text-sm text-gray-500 hover:text-gray-200"
                    href={`/research/${encodeURIComponent(ticker)}`}
                >
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    {t('insider.backToTicker', { ticker })}
                </HistoryBackLink>
            ) : null}
            <header className="border-b border-gray-800 pb-4">
                <h1 className="text-xl font-bold text-gray-100 sm:text-2xl">{pageTitle}</h1>
            </header>
            <PlainSummary>{t('nav.descriptionsPlain.insider')}</PlainSummary>

            {!ticker ? (
                <nav aria-label={simple ? t('insider.header.tabsLabelPlain') : t('insider.header.tabsLabel')} className="flex gap-1 border-b border-gray-800">
                    {([
                        ['insider', tabInsider, `/insider${queryString ? `?${queryString}` : ''}`, !politiciansTab],
                        ['politicos', t('insider.header.tabPoliticians'), '/insider?vista=politicos#politicos', politiciansTab],
                    ] as const).map(([key, label, href, active]) => (
                        <Link
                            aria-current={active ? 'page' : undefined}
                            className={`inline-flex min-h-11 items-center border-b-2 px-4 text-sm font-semibold ${active ? 'border-teal-400 text-teal-300' : 'border-transparent text-gray-400 hover:text-gray-100'}`}
                            href={href}
                            key={key}
                        >
                            {label}
                        </Link>
                    ))}
                </nav>
            ) : null}
            {politiciansTab ? (
                <Suspense fallback={<InsiderSectionSkeleton label={t('common.states.loading')} />}>
                    <PoliticiansStream locale={locale} query={query} />
                </Suspense>
            ) : ticker ? (
                <Suspense fallback={<InsiderSectionSkeleton label={t('common.states.loading')} />}>
                    <TickerSignalsStream retryHref={retryHref} ticker={ticker} />
                </Suspense>
            ) : (
                <>
                    <InsiderFeedFilters days={days} side={side} />
                    <InsiderSignalsView initialTicker="" initialResult={null} initialFilings={null} />
                    <Suspense fallback={<InsiderSectionSkeleton label={t('common.states.loading')} />}>
                        <FeedStream days={days} locale={locale} retryHref={retryHref} side={side} />
                    </Suspense>
                </>
            )}
        </main>
    );
}

function InsiderSectionSkeleton({ label }: { label: string }) {
    return (
        <div aria-busy="true" className="flex flex-col gap-6" data-testid="insider-section-loading" role="status">
            <span className="sr-only">{label}</span>
            <Card className="p-4 sm:p-5">
                <Skeleton className="mb-4 h-6 w-56" />
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {Array.from({ length: 4 }).map((_, index) => (
                        <Skeleton className="h-16 w-full" key={index} />
                    ))}
                </div>
            </Card>
            <Card className="p-4 sm:p-5">
                <Skeleton className="mb-4 h-6 w-40" />
                {Array.from({ length: 6 }).map((_, index) => (
                    <Skeleton className="mb-3 h-10 w-full last:mb-0" key={index} />
                ))}
            </Card>
        </div>
    );
}

async function PoliticiansStream({ locale, query }: { locale: Locale; query: PoliticiansSearchParams }) {
    const politicians = await loadPoliticiansSection(query);
    return <PoliticiansListSection locale={locale} view={politicians} />;
}

async function TickerSignalsStream({ retryHref, ticker }: { retryHref: string; ticker: string }) {
    const t = await getT();
    let signals: InsiderSignalsResult | null = null;
    let filings: InsiderFilingsResult | null = null;
    // La lectura de señales y el histórico guardado son independientes.
    // Un fallo esperado en una de ellas no borra los datos de la otra.
    let offline = false;
    const failedRead = (error: unknown) => {
        if (isAuthError(error)) throw error;
        if (isBackendUnavailableError(error)) offline = true;
        else if (!isUnknownTicker(error)) throw error;
        return null;
    };
    [signals, filings] = await Promise.all([
        getInsiderSignals(ticker).catch(failedRead),
        getInsiderFilings(ticker).catch(failedRead),
    ]);
    if (offline && !signals && !filings) {
        return <BackendOffline feature={t('insider.meta.backendFeature')} retryHref={retryHref} />;
    }
    return (
        <InsiderSignalsView
            key={ticker}
            initialTicker={ticker}
            initialResult={signals}
            initialFilings={filings}
        />
    );
}

async function FeedStream({ days, locale, retryHref, side }: {
    days: number;
    locale: Locale;
    retryHref: string;
    side: 'all' | 'buy' | 'sell';
}) {
    const t = await getT();
    // Feed y agregado por empresa son lecturas independientes: que una
    // falle no puede tumbar la otra (estado honesto por seccion). Solo se
    // lee la pestaña activa: la de políticos no carga el feed ni al revés.
    let feed: InsiderFeedResult | null = null;
    let operations: InsiderOperationsResult | null = null;
    let feedError: unknown = null;
    let opsError: unknown = null;
    [feed, operations] = await Promise.all([
        getInsiderFeed(side, days).catch((error) => {
            if (isAuthError(error)) throw error;
            feedError = error;
            return null;
        }),
        getInsiderOperations(365).catch((error) => {
            if (isAuthError(error)) throw error;
            opsError = error;
            return null;
        }),
    ]);
    if (isBackendUnavailableError(feedError) && isBackendUnavailableError(opsError)) {
        return <BackendOffline feature={t('insider.meta.backendFeature')} retryHref={retryHref} />;
    }
    // El histórico abarca todos los emisores y el agregado solo las empresas
    // seguidas. Sin identificadores comunes el máximo es una cota inferior,
    // no el total de operaciones distintas. Ambas cifras las calcula el motor.
    const excluded = Math.max(operations?.excluded_future_rows ?? 0, feed?.excluded_future_rows ?? 0);
    let futureNotice: string | null = null;
    if (excluded > 0) {
        const count = new Intl.NumberFormat(locale === 'en' ? 'en-US' : 'es-ES').format(excluded);
        const inFeed = (feed?.excluded_future_rows ?? 0) > 0;
        const inOperations = (operations?.excluded_future_rows ?? 0) > 0;
        if (inFeed && inOperations) futureNotice = t('insider.header.excludedFutureRows', { count });
        else if (inFeed) futureNotice = t('insider.feed.excludedFutureRows', { count });
        else futureNotice = t('insider.operations.excludedFutureRows', { count });
    }
    return (
        <>
            {futureNotice ? (
                <p role="status" className="-mt-3 text-sm text-gray-400">{futureNotice}</p>
            ) : null}
            {/* Pestañas y filtros arriba controlan este feed: va justo
                debajo del buscador, no tras el agregado anual. */}
            <InsiderFeed days={days} feed={feed} showFilters={false} side={side} />
            <InsiderOperationsView days={365} result={operations} />
        </>
    );
}
