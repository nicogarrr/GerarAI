import type { Metadata } from 'next';
import PlanView from '@/components/plan/PlanView';
import { ObjetivosFireCard } from '@/components/plan/ObjetivosFireCard';
import { isObjetivosFireEnabled } from '@/lib/config/objetivos-fire';
import { PlanCachedView } from '@/components/plan/PlanCachedView';
import BackendOffline from '@/components/system/BackendOffline';
import { getPlan, getPlanContributionSplit, getPlanContributions, getPlanCurrencyContractEnabled, getPlanDrift } from '@/lib/actions/plan.actions';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getT } from '@/lib/i18n/server';
import Link from 'next/link';
import PersonalFinanceView from '@/components/plan/PersonalFinanceView';
import { PortfolioMovementsLink } from '@/components/plan/PlanPortfolioCrossLinks';
import { getPersonalFinance } from '@/lib/actions/personal-finance.actions';
import { windowRange } from '@/lib/plan/personal-finance';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('plan.meta.title'),
        description: t('plan.meta.description'),
    };
}

export default async function PlanPage({
    searchParams,
}: {
    searchParams: Promise<{ tab?: string | string[] }>;
}) {
    const t = await getT();
    const tabParam = (await searchParams).tab;
    const tab = (Array.isArray(tabParam) ? tabParam[0] : tabParam) === 'gastos-ahorro'
        ? 'gastos-ahorro'
        : 'plan';
    // Clave de la copia guardada (por usuario). Las acciones la resuelven
    // igual antes de llamar al backend, así que este orden no cambia el
    // comportamiento sin sesión: el mismo error se lanza, solo antes.
    const userId = (await requireAuthenticatedUser()).id;

    // Pestaña «Gastos y ahorro»: vive dentro de Plan (sin botón nuevo en la
    // barra móvil ni menú duplicado). Si el backend aún no responde, la vista
    // enseña el error con reintento en vez de tumbar toda la página.
    if (tab === 'gastos-ahorro') {
        const range = windowRange('6m');
        const result = await getPersonalFinance(range.from, range.to);
        return (
            <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
                {/* Misma cabecera que la pestaña Plan: sin h1 la vista
                    entraba directa a las pestañas y el enlace a movimientos
                    quedaba suelto en su propia línea. */}
                <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                    <h1 className="mt-1 text-3xl font-bold text-gray-100">{t('plan.personalFinance.tab')}</h1>
                </header>
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <PlanTabs tab={tab} planLabel={t('plan.personalFinance.tabPlan')} gastosLabel={t('plan.personalFinance.tab')} />
                    <PortfolioMovementsLink />
                </div>
                <PersonalFinanceView initialData={result.ok ? result.data : null} initialWindow="6m" initialRange={range} />
            </main>
        );
    }

    let plan: Awaited<ReturnType<typeof getPlan>>;
    let contributions: Awaited<ReturnType<typeof getPlanContributions>>;
    let drift: Awaited<ReturnType<typeof getPlanDrift>>;
    let split: Awaited<ReturnType<typeof getPlanContributionSplit>>;
    let currencyContractEnabled = false;
    try {
        [plan, contributions, drift, split] = await Promise.all([
            getPlan(),
            getPlanContributions(),
            getPlanDrift(),
            getPlanContributionSplit(),
        ]);
        // Con plan, la capability ya viaja en su respuesta. Sin plan,
        // getPlan la normaliza a null y hace falta una lectura extra para
        // que el diálogo de alta no esconda el selector de divisa.
        currencyContractEnabled = plan === null
            ? await getPlanCurrencyContractEnabled()
            : plan.currency_contract_enabled === true;
    } catch (error) {
        // Sin este catch, un backend apagado llegaba al ErrorBoundary global y
        // un fallo parcial se traducía en un `null`/`[]` indistinguible de
        // "todavía no tienes plan": el usuario no podía saber si GerarAI estaba
        // roto. Ahora los tres estados son distinguibles.
        if (isBackendUnavailableError(error)) {
            // Motor caído: el plan guardado (con su fecha) antes que el error
            // a pantalla completa; sin copia, el error honesto de siempre.
            return (
                <PlanCachedView
                    userId={userId}
                    fallback={<BackendOffline feature={t('plan.offlineFeature')} retryHref="/plan" />}
                />
            );
        }
        throw error;
    }

    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full flex max-w-[1600px] flex-col gap-6">
            <header className="flex flex-col gap-3 border-b border-gray-800 pb-5 lg:flex-row lg:items-end lg:justify-between">
                <div>
                    <h1 className="mt-1 text-3xl font-bold text-gray-100">{t('plan.title')}</h1>

                </div>

            </header>
            <PlanTabs tab={tab} planLabel={t('plan.personalFinance.tabPlan')} gastosLabel={t('plan.personalFinance.tab')} />

            <PlanView
                initialPlan={plan}
                initialContributions={contributions}
                initialDrift={drift}
                initialSplit={split}
                currencyContractEnabled={currencyContractEnabled}
                cacheUserId={userId}
            />
            {/* Tras el plan (o su guía de creación sin plan): la tarjeta FIRE
                es un escenario con supuestos, no la primera pantalla. Sin
                plan encabezaba con 0 €/mes y «91 años» antes que el CTA. */}
            {/* Con FX incompleto el backend retira las sugerencias porque
                pesos y total son parciales (suggestions_blocked): la tarjeta
                no debe resucitar importes de compra/venta ni un progreso
                FIRE calculados sobre ese total parcial. */}
            {isObjetivosFireEnabled() && drift && typeof drift.portfolio_value_base === 'number'
                && drift.suggestions_blocked !== true && drift.status !== 'incomplete_fx' ? (
                <ObjetivosFireCard
                    patrimonio={drift.portfolio_value_base}
                    currency={typeof drift.base_currency === 'string' ? drift.base_currency : 'EUR'}
                    aportacionMensualInicial={
                        plan && typeof plan.monthly_contribution === 'number' &&
                        (plan.monthly_contribution_currency == null ||
                            String(plan.monthly_contribution_currency).toUpperCase() ===
                                String(drift.base_currency ?? '').toUpperCase())
                            ? plan.monthly_contribution
                            : 0
                    }
                    horizonteAnosInicial={
                        plan && typeof plan.horizon_years === 'number' ? plan.horizon_years : 20
                    }
                    // Origen explícito: sin plan guardado la tarjeta es una
                    // simulación con valores de ejemplo (0 €/mes, 20 años) y
                    // debe decirlo en cada bloque; con plan, aportación y
                    // horizonte son los guardados. Sin plan tampoco se le
                    // pasan desviaciones: no hay pesos objetivo que rebalancear.
                    planGuardado={plan?.plan_exists === true}
                    aportacionGuardada={
                        plan?.plan_exists === true &&
                        typeof plan.monthly_contribution === 'number' &&
                        (plan.monthly_contribution_currency == null ||
                            String(plan.monthly_contribution_currency).toUpperCase() ===
                                String(drift.base_currency ?? '').toUpperCase())
                    }
                    horizonteGuardado={
                        plan?.plan_exists === true && typeof plan.horizon_years === 'number'
                    }
                    deviations={
                        plan?.plan_exists === true && Array.isArray(drift.deviations)
                            ? drift.deviations
                            : []
                    }
                />
            ) : null}
        </main>
    );
}


/** Dos pestañas dentro de Plan; enlaces reales (Cmd+clic y URL compartible). */
function PlanTabs({ tab, planLabel, gastosLabel }: { tab: string; planLabel: string; gastosLabel: string }) {
    const base = 'inline-flex min-h-11 items-center rounded-lg px-3 text-sm font-medium transition-colors';
    const active = 'bg-teal-950 text-teal-200 border border-teal-800/60';
    const idle = 'text-gray-300 border border-gray-800 hover:border-gray-600 hover:text-gray-100';
    return (
        <nav aria-label={planLabel} className="flex flex-wrap gap-2">
            <Link href="/plan" aria-current={tab === 'plan' ? 'page' : undefined}
                className={`${base} ${tab === 'plan' ? active : idle}`}>
                {planLabel}
            </Link>
            <Link href="/plan?tab=gastos-ahorro" aria-current={tab === 'gastos-ahorro' ? 'page' : undefined}
                className={`${base} ${tab === 'gastos-ahorro' ? active : idle}`}>
                {gastosLabel}
            </Link>
        </nav>
    );
}
