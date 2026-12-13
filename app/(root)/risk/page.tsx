import type { Metadata } from 'next';
import Link from 'next/link';
import RiskDashboardView from '@/components/risk/RiskDashboardView';
import BackendOffline from '@/components/system/BackendOffline';
import { InfoTip } from '@/components/ui/info-tip';
import { getRiskDashboard, type RiskDashboardRecord } from '@/lib/actions/risk.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { getT } from '@/lib/i18n/server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { horizonDefaults } from '@/lib/profile/horizon';
import { i18nPageMetadata } from '@/lib/i18n/metadata';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    return i18nPageMetadata('risk.meta.title', 'risk.meta.description');
}

export default async function RiskPage() {
    const t = await getT();
    let dashboard: RiskDashboardRecord;
    try {
        dashboard = await getRiskDashboard();
    } catch (error) {
        // `catch(() => null)` dejaba a RiskDashboardView sin datos: el mismo
        // texto salía para "cartera vacía" y para "motor apagado".
        if (isBackendUnavailableError(error)) {
            return <BackendOffline feature={t('risk.meta.backendFeature')} retryHref="/risk" />;
        }
        throw error;
    }

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <p className="text-sm font-semibold uppercase text-teal-300">{t('risk.header.eyebrow')}</p>
                    <h1 className="mt-1 flex items-center gap-1 text-3xl font-bold text-gray-100">{t('risk.header.title')}<InfoTip label={t('risk.header.title')}>
                        <p>{t('risk.header.subtitle')}</p>
                        <p>{t('risk.methodology.noRiskMeasures')}</p>
                        <p>{t('risk.methodology.detailPre')}<Link className="inline-flex min-h-11 items-center text-teal-300 underline hover:text-teal-200" href="/portfolio/intelligence">{t('risk.methodology.linkIntelligence')}</Link>{t('risk.methodology.detailPost')}</p>
                    </InfoTip></h1>
                    {/*
                        El triángulo portfolio / intelligence / risk tenía tres
                        nombres para "riesgo" y las concentraciones en dos sitios.
                        Aquí vive la concentración (pesos, top 1 y top 5, sector,
                        posición y sus alertas) y solo ella: el riesgo y el
                        rendimiento medidos (volatilidad, drawdown, VaR, TWR,
                        Sharpe) están en Inteligencia de cartera.
                    */}
                </div>
            </header>

            <RiskDashboardView initialDashboard={dashboard} autoRefreshMinutes={horizonDefaults(await requireAuthenticatedUser().then((u) => u.tradingHorizon).catch(() => null)).reviewMinutes} />
        </main>
    );
}
