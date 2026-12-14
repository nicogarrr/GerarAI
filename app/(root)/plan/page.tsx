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

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return {
        title: t('plan.meta.title'),
        description: t('plan.meta.description'),
    };
}

export default async function PlanPage() {
    const t = await getT();
    // Clave de la copia guardada (por usuario). Las acciones la resuelven
    // igual antes de llamar al backend, así que este orden no cambia el
    // comportamiento sin sesión: el mismo error se lanza, solo antes.
    const userId = (await requireAuthenticatedUser()).id;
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

            {isObjetivosFireEnabled() && drift && typeof drift.portfolio_value_base === 'number' ? (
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
                    deviations={Array.isArray(drift.deviations) ? drift.deviations : []}
                />
            ) : null}
            <PlanView
                initialPlan={plan}
                initialContributions={contributions}
                initialDrift={drift}
                initialSplit={split}
                currencyContractEnabled={currencyContractEnabled}
                cacheUserId={userId}
            />
        </main>
    );
}
