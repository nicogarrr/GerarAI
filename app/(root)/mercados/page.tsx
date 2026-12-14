import { Suspense } from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { getLiveMarketGroup } from '@/lib/actions/live-quotes.actions';
import { getFreeIndicators } from '@/lib/actions/free-sources.actions';
import { getOfficialMacroForHorizon } from '@/lib/actions/official-macro.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { horizonDefaults, type TradingHorizon } from '@/lib/profile/horizon';
import { OfficialMacroPanel } from '@/components/markets/OfficialMacroPanel';
import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { PageHeader } from '@/components/ui/page-header';
import { HubChildren } from '@/components/layout/HubChildren';
import { Skeleton } from '@/components/ui/skeleton';
import type { Formatters } from '@/lib/format';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('markets.metaTitle', 'markets.metaDescription');
}

const MODULE_LINKS: Record<string, { href: string; labelKey: TranslationKey }> = {
    mercados: { href: '/mercados', labelKey: 'markets.horizon.modules.mercados' },
    alerts: { href: '/alerts', labelKey: 'markets.horizon.modules.alerts' },
    'paper-trading': { href: '/paper-trading', labelKey: 'markets.horizon.modules.paper' },
    risk: { href: '/risk', labelKey: 'markets.horizon.modules.risk' },
    watchlist: { href: '/watchlist', labelKey: 'markets.horizon.modules.watchlist' },
    screener: { href: '/screener', labelKey: 'markets.horizon.modules.screener' },
    research: { href: '/research', labelKey: 'markets.horizon.modules.research' },
    portfolio: { href: '/portfolio', labelKey: 'markets.horizon.modules.portfolio' },
    propicks: { href: '/propicks', labelKey: 'markets.horizon.modules.propicks' },
    plan: { href: '/plan', labelKey: 'markets.horizon.modules.plan' },
    dca: { href: '/dca', labelKey: 'markets.horizon.modules.dca' },
    taxes: { href: '/taxes', labelKey: 'markets.horizon.modules.taxes' },
};

/**
 * Fuentes gratuitas sin clave tras flag (apagado por defecto): si el
 * flag está apagado o una fuente falla, no se pinta ninguna cifra.
 * Sección diferida: sus tres lecturas externas (hasta 8 s cada una) ya
 * no bloquean la cabecera ni el panel de cotizaciones.
 */
async function FreeIndicatorsSection({ horizon, t, fmt }: { horizon: TradingHorizon | null; t: TranslateFn; fmt: Formatters }) {
    const free = await getFreeIndicators(horizon).catch(() => ({ enabled: false, indicators: [] }));
    if (!free.enabled) return null;
    return (
        <section aria-label={t('markets.horizon.freeTitle')} className="mb-4 rounded-xl border border-gray-800 bg-surface-1 p-4">
            <h2 className="text-sm font-semibold text-gray-200">{t('markets.horizon.freeTitle')}</h2>
            <ul className="mt-2 space-y-1 text-sm text-gray-300">
                {free.indicators.map((item) => (
                    <li key={item.id} className="flex flex-wrap justify-between gap-2">
                        <span>{t(item.labelKey as TranslationKey)}</span>
                        <span className="tabular-nums">
                            {item.unit === 'percent'
                                ? fmt.formatPercent(item.value, { fromRatio: false })
                                : item.unit === 'usd'
                                    ? fmt.formatMoneyCompact(item.value, 'USD')
                                    : fmt.formatNumber(item.value, { minimumFractionDigits: 4, maximumFractionDigits: 4 })}
                            {' · '}{item.date}{' · '}{item.source}
                        </span>
                    </li>
                ))}
            </ul>
            {free.indicators.length === 0 ? (
                <p className="mt-2 text-sm text-gray-400">{t('markets.horizon.freeNone')}</p>
            ) : null}
        </section>
    );
}

/** Macro is separate from quotes: a slow provider never blocks either existing panel. */
async function OfficialMacroSection({ horizon, t, fmt }: { horizon: TradingHorizon | null; t: TranslateFn; fmt: Formatters }) {
    const sources = await getOfficialMacroForHorizon(horizon).catch(() => []);
    if (!sources.length) return null;
    return <OfficialMacroPanel sources={sources} t={t} fmt={fmt} />;
}

/**
 * Panel de cotizaciones diferido tras Suspense: solo se pide el grupo de
 * la pestaña inicial (Índices) y el resto se carga bajo demanda al abrir
 * cada pestaña, con caché selectiva por grupo. La ronda a Yahoo (con la
 * caché SWR normalmente instantánea; en frío, segundos) llega en streaming
 * sin retener cabecera ni accesos. Si Yahoo falla ahora, el panel arranca
 * vacío y reintenta solo al minuto: el error inicial nunca deja la página
 * en blanco.
 */
async function LiveMarketsSection() {
    const initial = await getLiveMarketGroup('indice').catch(() => null);
    return <LiveMarketsPanel initial={initial} />;
}

export default async function MercadosPage() {
    // i18n y sesión en paralelo (antes: cadena secuencial t → formato →
    // Yahoo → sesión → fuentes gratuitas reteniendo el primer byte).
    const [t, fmt, horizon] = await Promise.all([
        getT(),
        getFormat(),
        // El horizonte ordena los accesos de cada perfil (intradía: alertas,
        // paper y riesgo primero; largo: tesis, DCA y fiscalidad). Orden, no
        // exclusión: todo sigue accesible desde el menú.
        requireAuthenticatedUser().then((u) => u.tradingHorizon).catch(() => null),
    ]);
    const modules = horizonDefaults(horizon).primaryModules
        .map((id) => MODULE_LINKS[id])
        .filter(Boolean);
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
            <PageHeader
                title={t('markets.metaTitle')}
                description={t('markets.pageDescription')}
            />
            {/* Hijos del hub (Calendario macro y Cripto): antes solo se
                llegaba por el lateral; los accesos por horizonte de abajo
                son atajos a otros hubs, no el índice de Mercados. */}
            <div className="mb-4">
                <HubChildren hubHref="/mercados" compact />
            </div>
            <nav aria-label={t('markets.horizon.title')} className="mb-4 flex touch-pan-x gap-2 overflow-x-auto overscroll-x-contain pb-1 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden sm:flex-wrap sm:overflow-visible sm:pb-0">
                {modules.map((mod) => (
                    <Link key={mod.href} href={mod.href} className="inline-flex min-h-11 shrink-0 items-center whitespace-nowrap rounded-lg border border-gray-800 px-3 text-sm text-gray-300 transition hover:border-teal-400/40 hover:text-teal-300">
                        {t(mod.labelKey)}
                    </Link>
                ))}
            </nav>
            <Suspense fallback={null}>
                <FreeIndicatorsSection horizon={horizon} t={t} fmt={fmt} />
            </Suspense>
            <Suspense fallback={null}>
                <OfficialMacroSection horizon={horizon} t={t} fmt={fmt} />
            </Suspense>
            <Suspense
                fallback={(
                    <div aria-busy="true" aria-label={t('common.states.loading')} className="mt-4 space-y-2" role="status">
                        <Skeleton className="h-4 w-48" />
                        <Skeleton className="h-10 w-full" />
                        <Skeleton className="h-64 w-full" />
                    </div>
                )}
            >
                <LiveMarketsSection />
            </Suspense>
        </main>
    );
}
