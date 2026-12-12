import type { Metadata } from 'next';
import Link from 'next/link';
import { generateEnhancedProPicksWithRun, getAvailableStrategies } from '@/lib/actions/proPicks.actions';
import { getWatchlistState } from '@/lib/actions/watchlist.actions';
import ProPicksTabs from '@/components/proPicks/ProPicksTabs';
import ProPicksLoadError from '@/components/proPicks/ProPicksLoadError';
import { MethodologyDisclosure } from '@/components/ui/methodology-disclosure';
import { JourneyHelpLink } from '@/components/help/JourneyHelpLink';
import { AppError } from '@/lib/types/errors';
import { isProPicksTab } from '@/lib/propicks/tabs';
import { getLocale, getT } from '@/lib/i18n/server';

// Dinámica (antes `revalidate = 3600`): con ISR, un fallo transitorio del motor
// se congelaba en la caché durante una hora y el «Reintentar» no ayudaba de
// nada. `loading.tsx` sólo tiene sentido con renderizado dinámico.
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('propicks.page.title'),
        description: t('propicks.page.metaDescription'),
    };
}

export default async function ProPicksPage({ searchParams }: { searchParams: Promise<{ tab?: string | string[] }> }) {
    const { tab } = await searchParams;
    // `handleTabChange` escribe ?tab= para TODAS las vistas (incluidas las
    // subvistas de Picks: oportunidades, joyas, deepvalue, radar), pero la
    // página solo restauraba 'paper' y caía a 'picks' en el resto: un enlace
    // a /propicks?tab=oportunidades (o el redirect /dca) aterrizaba en Picks
    // (auditoría 7: la DCA no tenía entrada direccionable). Se restaura
    // cualquier vista válida; lo demás cae a 'picks' como antes.
    const initialTab = isProPicksTab(tab) ? tab : 'picks';
    const [locale, t] = await Promise.all([getLocale(), getT()]);
    // El render inicial usa el run persistido: no consulta fuentes externas opcionales.
    let initialResult: Awaited<ReturnType<typeof generateEnhancedProPicksWithRun>>;
    let strategies: Awaited<ReturnType<typeof getAvailableStrategies>>;
    let watchlistItems: Array<{ symbol: string }> = [];
    try {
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
    } catch (error) {
        // Esta página es de las más frágiles cuando el motor importa: sin catch
        // el fallo subía al ErrorBoundary global.
        // Un fallo de esta lectura no prueba que el motor entero esté caído.
        // La autenticación/navegación mantiene su ruta normal de error.
        if (error instanceof AppError && ['EXTERNAL_API_ERROR', 'RESEARCH_API_ERROR'].includes(error.code)) {
            return <ProPicksLoadError locale={locale} statusCode={error.code === 'RESEARCH_API_ERROR' ? error.statusCode : undefined} />;
        }
        throw error;
    }

    // La fecha mostrada es el corte de datos (as_of) del último run real del
    // embudo, nunca la hora de carga de la página (F49). Sin run completado
    // es null y la tarjeta lo dice en vez de inventar una fecha.
    const generatedAt = initialResult.runAsOf ?? undefined;
    // El universo es del MISMO run que la fecha (ronda A11): /research
    // contaba «Todas 2.139» y ProPicks «Universo: 2.141» sin fecha, la
    // misma definición en momentos distintos. Sin run, sin cifra.
    const universeSize = initialResult.universeSize ?? undefined;

    const initialFollowedSymbols = watchlistItems.map((item) => item.symbol);

    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-7xl flex-col overflow-x-clip p-4 sm:p-6">
            {/* Header */}
            <div className="mb-6 border-b border-gray-700/50 pb-5">
                <h1 className="mb-2 text-2xl font-bold tracking-tight text-gray-100 sm:text-3xl">{t('propicks.page.title')}</h1>
                <p className="mb-3 max-w-2xl text-sm leading-6 text-gray-300">{t('propicks.page.subtitle')}</p>
                <MethodologyDisclosure>
                    <p>{t('propicks.page.methodFunnel')}</p>
                    <p>{t('propicks.page.methodBacktest')}</p>
                </MethodologyDisclosure>
                <Link className="mt-1 inline-flex min-h-11 items-center text-sm text-blue-400 underline" href="/propicks/estrategias">{t('propicks.audit.title')}</Link>
                <span className="ml-4"><JourneyHelpLink journey="propicks" label={t('propicks.helpJourney')} /></span>
                {/* A13: dos rankings que compiten sin explicarse (ProPicks
                    «Selección IA» y /recomendaciones). Esta página busca
                    ideas nuevas en todo el universo; Recomendaciones ordena
                    lo que el usuario ya sigue en cartera y watchlist. */}
                <p className="mt-2 text-sm text-gray-400">
                    {t('propicks.page.recommendationsNote')}{' '}
                    <Link className="inline-flex min-h-11 items-center text-sm text-blue-400 underline" href="/recomendaciones">{t('recommendations.page.title')}</Link>
                </p>
            </div>

            {/* Picks IA + Backtesting por estrategia */}
            <ProPicksTabs initialTab={initialTab} strategies={strategies} initialPicks={initialResult.picks} generatedAt={generatedAt} passedCount={initialResult.passedCount} universeSize={universeSize} initialFollowedSymbols={initialFollowedSymbols} shared={initialResult.shared} />
        </main>
    );
}
