import { PLAN_LIMITS, type PlanId, type PlanLimits } from './plans';

/**
 * Estado de suscripción tal como lo deja el webhook de Stripe y
 * resolución del plan efectivo. Puro y testeable: sin BD ni red.
 *
 * Reglas: active/trialing dan el plan pagado; past_due lo mantiene
 * durante un periodo de gracia tras el fin del periodo pagado (Stripe
 * reintenta el cobro; cortar el día 1 castiga una tarjeta caducada);
 * canceled/unpaid/incomplete_expired conservan el plan solo hasta el
 * fin del periodo ya pagado. Sin suscripción o fuera de plazo: free.
 * La beta actual no pasa por aquí: nadie pierde acceso por este código
 * mientras BILLING_ENABLED siga apagado.
 */
export type SubscriptionStatus =
    | 'active'
    | 'trialing'
    | 'past_due'
    | 'canceled'
    | 'unpaid'
    | 'incomplete'
    | 'incomplete_expired'
    | 'paused';

export interface SubscriptionState {
    plan: PlanId;
    status: SubscriptionStatus | null;
    /** Fin del periodo pagado (epoch ms) o null si no consta. */
    currentPeriodEndMs: number | null;
    cancelAtPeriodEnd: boolean;
}

export const PAST_DUE_GRACE_MS = 7 * 24 * 60 * 60 * 1000;

export const FREE_SUBSCRIPTION: SubscriptionState = {
    plan: 'free',
    status: null,
    currentPeriodEndMs: null,
    cancelAtPeriodEnd: false,
};

export function resolveEffectivePlan(state: SubscriptionState, nowMs: number): PlanId {
    if (state.plan === 'free' || state.status === null) return 'free';
    switch (state.status) {
        case 'active':
        case 'trialing':
            return state.plan;
        case 'past_due':
            return state.currentPeriodEndMs !== null
                && nowMs <= state.currentPeriodEndMs + PAST_DUE_GRACE_MS
                ? state.plan
                : 'free';
        case 'canceled':
        case 'unpaid':
        case 'paused':
            return state.currentPeriodEndMs !== null && nowMs <= state.currentPeriodEndMs
                ? state.plan
                : 'free';
        case 'incomplete':
        case 'incomplete_expired':
            return 'free';
        default:
            return 'free';
    }
}

export function limitsFor(state: SubscriptionState, nowMs: number): PlanLimits {
    return PLAN_LIMITS[resolveEffectivePlan(state, nowMs)];
}

export function canUse(
    state: SubscriptionState,
    feature: Exclude<keyof PlanLimits, 'portfolios'>,
    nowMs: number,
): boolean {
    return limitsFor(state, nowMs)[feature];
}
