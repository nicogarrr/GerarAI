import { withAuthErrors } from '@/lib/auth/route-auth';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { billingConfig } from '@/lib/billing/config';
import { resolveEffectivePlan } from '@/lib/billing/entitlements';
import { PLAN_LIMITS, PLAN_PRICES_EUR } from '@/lib/billing/plans';
import { getSubscription } from '@/lib/billing/store';

/**
 * Estado de plan para la app. Sin secretos ni ids de Stripe.
 * Con el cobro apagado (beta gratuita) dice solo enabled:false y plan
 * free, sin tocar BD y SIN precios ni límites de planes previstos:
 * anunciar cifras de un cobro que no existe contradice la beta sin
 * cobro, igual que en /precios y en el JSON-LD. Precios y límites
 * (lib/billing/plans) solo salen con el cobro encendido de verdad.
 */
async function getHandler() {
    const user = await requireAuthenticatedUser();
    const config = billingConfig();
    if (!config.enabled) {
        return Response.json(
            {
                enabled: false,
                plan: 'free',
                status: null,
                cancelAtPeriodEnd: false,
                currentPeriodEnd: null,
                limits: null,
                pricesEur: null,
                vatIncluded: false,
            },
            { headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const subscription = await getSubscription(user.id);
    const plan = resolveEffectivePlan(subscription, Date.now());
    return Response.json(
        {
            enabled: true,
            plan,
            status: subscription.status,
            cancelAtPeriodEnd: subscription.cancelAtPeriodEnd,
            currentPeriodEnd: subscription.currentPeriodEndMs
                ? new Date(subscription.currentPeriodEndMs).toISOString()
                : null,
            limits: PLAN_LIMITS[plan],
            pricesEur: PLAN_PRICES_EUR,
            vatIncluded: false,
        },
        { headers: { 'Cache-Control': 'no-store' } },
    );
}

export const GET = withAuthErrors(getHandler);
