import type { Metadata } from 'next';
import Link from 'next/link';
import { getFormat, getT } from '@/lib/i18n/server';
import { i18nPageMetadata } from '@/lib/i18n/metadata';
import { getLiveMarkets } from '@/lib/actions/live-quotes.actions';
import { getFreeIndicators } from '@/lib/actions/free-sources.actions';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { horizonDefaults } from '@/lib/profile/horizon';
import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { PageHeader } from '@/components/ui/page-header';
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

export default async function MercadosPage() {
    const t = await getT();
    const fmt = await getFormat();
    // Si Yahoo falla ahora, el panel arranca vacio y reintenta solo al minuto:
    // el error inicial nunca deja la pagina en blanco.
    const initial = await getLiveMarkets().catch(() => null);
    // El horizonte ordena los accesos de cada perfil (intradía: alertas,
    // paper y riesgo primero; largo: tesis, DCA y fiscalidad). Orden, no
    // exclusión: todo sigue accesible desde el menú.
    const horizon = await requireAuthenticatedUser().then((u) => u.tradingHorizon).catch(() => null);
    const modules = horizonDefaults(horizon).primaryModules
        .map((id) => MODULE_LINKS[id])
        .filter(Boolean);
    // Fuentes gratuitas sin clave tras flag (apagado por defecto): si el
    // flag está apagado o una fuente falla, no se pinta ninguna cifra.
    const free = await getFreeIndicators(horizon).catch(() => ({ enabled: false, indicators: [] }));
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-3xl">
            <PageHeader
                title={t('markets.metaTitle')}
                description={t('markets.pageDescription')}
            />
            <nav aria-label={t('markets.horizon.title')} className="mb-4 flex flex-wrap gap-2">
                {modules.map((mod) => (
                    <Link key={mod.href} href={mod.href} className="inline-flex min-h-11 items-center rounded-lg border border-gray-800 px-3 text-sm text-gray-300 transition hover:border-teal-400/40 hover:text-teal-300">
                        {t(mod.labelKey)}
                    </Link>
                ))}
            </nav>
            {free.enabled ? (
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
            ) : null}
            <LiveMarketsPanel initial={initial} />
        </main>
    );
}
