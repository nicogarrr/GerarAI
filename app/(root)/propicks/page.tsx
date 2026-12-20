import type { Metadata } from 'next';
import Link from 'next/link';
import { generateEnhancedProPicksWithRun, getAvailableStrategies } from '@/lib/actions/proPicks.actions';
import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import { STRATEGY_CATALOG } from '@/components/proPicks/monthlyRebalance';
import ProPicksTabs from '@/components/proPicks/ProPicksTabs';
import ProPicksLoadError from '@/components/proPicks/ProPicksLoadError';
import { InfoTip } from '@/components/ui/info-tip';
import { AppError } from '@/lib/types/errors';
import { isProPicksTab } from '@/lib/propicks/tabs';
import { getStrategyById } from '@/lib/utils/proPicksStrategies';
import { getLocale, getT } from '@/lib/i18n/server';

// Dinámica (antes `revalidate = 3600`): con ISR, un fallo transitorio del motor
// se congelaba en la caché durante una hora y el «Reintentar» no ayudaba de
// nada. `loading.tsx` sólo tiene sentido con renderizado dinámico.
export const dynamic = 'force-dynamic';
export const revalidate = 0;

type Query = Record<string, string | string[] | undefined>;
type PageProps = { searchParams: Promise<Query> };

export async function generateMetadata({ searchParams }: PageProps): Promise<Metadata> {
    const [{ tab }, t] = await Promise.all([searchParams, getT()]);
    const dca = tab === 'oportunidades';
    return {
        title: t(dca ? 'propicks.tabs.dca' : 'propicks.page.title'),
        description: t(dca ? 'propicks.radarDca.intro' : 'propicks.page.metaDescription'),
    };
}

// El reintento abre un documento nuevo, pero no abandona la vista que falló.
// Solo se conservan parámetros de lectura que consume esa vista.
function picksRetryQuery(params: Query) {
    const query = new URLSearchParams();
    const { tab, strategy, ticker } = params;
    if (isProPicksTab(tab)) query.set('tab', tab);
    if ((tab === undefined || tab === 'estrategia') && typeof strategy === 'string'
        && (STRATEGY_CATALOG.some((item) => item.id === strategy) || getStrategyById(strategy))) {
        query.set('strategy', strategy);
    }
    if (tab === 'paper' && ticker !== undefined) {
        // Paper rechaza explícitamente un ticker inválido o repetido. No
        // convertir esa referencia en el libro completo durante el reintento.
        const tickers = typeof ticker === 'string' ? [ticker] : ticker.slice(0, 2);
        for (const value of tickers) query.append('ticker', value);
    }
    if (tab === 'oportunidades') {
        for (const key of ['dcaPage', 'dcaLevel', 'dcaSector', 'dcaQ', 'dcaOutside', 'dcaQuality']) {
            const value = params[key];
            if (typeof value === 'string') query.set(key, value);
        }
    }
    return query.size ? query.toString() : undefined;
}

export default async function ProPicksPage({ searchParams }: PageProps) {
    const params = await searchParams;
    const { tab, strategy } = params;
    const [locale, t] = await Promise.all([getLocale(), getT()]);
    // El render inicial usa el run persistido: no consulta fuentes externas opcionales.
    const radarOnly = tab === 'oportunidades';
    let initialResult: Awaited<ReturnType<typeof generateEnhancedProPicksWithRun>> | undefined;
    let strategies: Awaited<ReturnType<typeof getAvailableStrategies>> = [];
    let watchlistItems: Array<{ symbol: string }> = [];
    try {
        if (!radarOnly) {
            let watchlistState: { items: Array<{ symbol: string }> };
            [initialResult, strategies, watchlistState] = await Promise.all([
                generateEnhancedProPicksWithRun({
                    timePeriod: 'month',
                    limit: 20,
                    minScore: 70,
                    sector: 'all',
                    sortBy: 'score',
                }, { includeSignalOverlays: false }),
                getAvailableStrategies(),
                getWatchlistState().catch(() => ({ items: [] as Array<{ symbol: string }>, unavailable: true })),
            ]);
            watchlistItems = watchlistState.items ?? [];
        }
    } catch (error) {
        // Esta página es de las más frágiles cuando el motor importa: sin catch
        // el fallo subía al ErrorBoundary global.
        // Un fallo de esta lectura no prueba que el motor entero esté caído.
        // La autenticación/navegación mantiene su ruta normal de error.
        if (error instanceof AppError && ['EXTERNAL_API_ERROR', 'RESEARCH_API_ERROR'].includes(error.code)) {
            return <ProPicksLoadError locale={locale} retryQuery={picksRetryQuery(params)} titleIsDca={tab === 'oportunidades'} statusCode={error.code === 'RESEARCH_API_ERROR' ? error.statusCode : undefined} />;
        }
        throw error;
    }

    // La fecha mostrada es el corte de datos (as_of) del último run real del
    // embudo, nunca la hora de carga de la página (F49). Sin run completado
    // es null y la tarjeta lo dice en vez de inventar una fecha.
    const generatedAt = initialResult?.runAsOf ?? undefined;
    // El universo es del MISMO run que la fecha (ronda A11): /research
    // contaba «Todas 2.139» y ProPicks «Universo: 2.141» sin fecha, la
    // misma definición en momentos distintos. Sin run, sin cifra.
    const universeSize = initialResult?.universeSize ?? undefined;

    // El selector antiguo enlazaba solo ?strategy=. Admitimos ese formato
    // con un id conocido, sin desplazar una pestaña explícita (DCA, paper…).
    const selected = typeof strategy === 'string'
        && (STRATEGY_CATALOG.some(s => s.id === strategy) || strategies.some(s => s.id === strategy))
        ? strategy : undefined;
    const initialTab = isProPicksTab(tab) ? tab : tab === undefined && selected ? 'estrategia' : 'picks';
    const initialStrategy = initialTab === 'estrategia' ? selected : undefined;
    const initialFollowedSymbols = watchlistItems.map((item) => item.symbol);

    // Las pestañas cambian sin solicitar la página de nuevo. El cliente elige
    // la cabecera que corresponde al panel; los textos siguen en el servidor.
    const header = (dca: boolean) => {
        const title = t(dca ? 'propicks.tabs.dca' : 'propicks.page.title');
        return (
            <div className="mb-6 border-b border-gray-700/50 pb-5">
                <div className="mb-2 flex items-center gap-1">
                    <h1 className="text-2xl font-bold tracking-tight text-gray-100 sm:text-3xl">{title}</h1>
                    {dca ? (
                        <InfoTip key="dca" label={title}>
                            <p>{t('propicks.radarDca.intro')}</p>
                            <p>{t('propicks.radarDca.levelExplained')}</p>
                            <p>{t('propicks.radarDca.orderExplained')}</p>
                        </InfoTip>
                    ) : (
                        <InfoTip label={t('propicks.page.title')}>
                            <p>{t('propicks.page.subtitle')}</p>
                            <p>{t('propicks.page.methodFunnel')}</p>
                            <p>{t('propicks.page.methodBacktest')}</p>
                            <p>
                                {t('propicks.page.recommendationsNote')}{' '}
                                <Link className="text-blue-400 underline" href="/recomendaciones">{t('recommendations.page.title')}</Link>
                            </p>
                        </InfoTip>
                    )}
                </div>
                <Link className="mt-1 inline-flex min-h-11 items-center text-sm text-blue-400 underline" href="/propicks/estrategias">{t('propicks.audit.title')}</Link>
            </div>
        );
    };

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-[1600px] flex-col overflow-x-clip">
            <ProPicksTabs
                key={radarOnly ? 'radar-only' : 'full'} radarOnly={radarOnly}
                headers={{ overview: header(false), dca: header(true) }}
                initialTab={initialTab} initialStrategy={initialStrategy} strategies={strategies} initialPicks={initialResult?.picks ?? []}
                generatedAt={generatedAt} passedCount={initialResult?.passedCount} universeSize={universeSize}
                initialFollowedSymbols={initialFollowedSymbols} shared={initialResult?.shared}
            />
        </main>
    );
}
