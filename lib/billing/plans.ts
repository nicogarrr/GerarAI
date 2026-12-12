import { PLANNED_PLAN_PRICES_EUR, type PricingPlanId } from '@/lib/config/pricing';

/**
 * Planes y límites: única referencia para landing (/precios), app
 * (/api/billing/status) y entitlements. Los precios viven en
 * lib/config/pricing.ts (informe competencia España 2026-12-12:
 * Free / Núcleo 9,99 €/mes o 99 €/año / Pro 19,99 €/mes o 199 €/año,
 * IVA no incluido). Aquí solo van capacidades y límites, y un test
 * comprueba que el copy de la landing dice lo mismo que estos límites.
 *
 * El cobro NO está activo: estos límites no se aplican a nadie hasta que
 * el dueño encienda BILLING_ENABLED con cuenta Stripe y dictamen legal.
 */
export type PlanId = PricingPlanId;
export type BillingInterval = 'monthly' | 'annual';

export interface PlanLimits {
    /** Carteras reales (la demo no cuenta). */
    portfolios: number;
    /** Tesis viva: aviso con cita exacta cuando un resultado toca el supuesto. */
    livingThesis: boolean;
    /** Cartera reconciliada contra extracto (posiciones + efectivo). */
    reconciledPortfolio: boolean;
    /** Informe fiscal IRPF / Modelo 720 / pack asesor. */
    taxReportEs: boolean;
    /** Alertas fuera de la app (email y Telegram). */
    externalAlerts: boolean;
    /** Cerebro y grupo de expertos con fuentes citadas. */
    brain: boolean;
    /** Exportaciones CSV/PDF e histórico completo de versiones. */
    fullExports: boolean;
}

export const PLAN_LIMITS: Record<PlanId, PlanLimits> = {
    free: {
        portfolios: 1,
        livingThesis: false,
        reconciledPortfolio: false,
        taxReportEs: false,
        externalAlerts: false,
        brain: false,
        fullExports: false,
    },
    inversor: {
        portfolios: 3,
        livingThesis: true,
        reconciledPortfolio: true,
        taxReportEs: true,
        externalAlerts: true,
        brain: false,
        fullExports: false,
    },
    pro: {
        portfolios: 10,
        livingThesis: true,
        reconciledPortfolio: true,
        taxReportEs: true,
        externalAlerts: true,
        brain: true,
        fullExports: true,
    },
};

export const PLAN_PRICES_EUR = PLANNED_PLAN_PRICES_EUR;

export function isPaidPlan(plan: string): plan is 'inversor' | 'pro' {
    return plan === 'inversor' || plan === 'pro';
}

export function parseBillingInterval(value: unknown): BillingInterval | null {
    return value === 'monthly' || value === 'annual' ? value : null;
}

/** Variable de entorno con el Price ID de Stripe de cada plan/intervalo. */
export const STRIPE_PRICE_ENV: Record<'inversor' | 'pro', Record<BillingInterval, string>> = {
    inversor: { monthly: 'STRIPE_PRICE_INVERSOR_MONTHLY', annual: 'STRIPE_PRICE_INVERSOR_ANNUAL' },
    pro: { monthly: 'STRIPE_PRICE_PRO_MONTHLY', annual: 'STRIPE_PRICE_PRO_ANNUAL' },
};
