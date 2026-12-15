/**
 * /precios existe siempre y dice la verdad de cada momento: sin
 * `PRICING_PAGE_ENABLED=1` es la página de beta gratuita (sin planes ni
 * cifras, porque el precio sigue siendo decisión del dueño) y con el flag
 * encendido muestra los planes previstos y el formulario de lista de
 * espera. Antes respondía 404 vacío pese a estar permitida en robots.txt
 * y anunciada como «Free beta» en agent-tools (retest 2026-12-15).
 *
 * No es `NEXT_PUBLIC_*`: la decisión se lee en el servidor (layout, sitemap y
 * page). Un cliente no debe decidir si la página existe.
 */
export function isPricingPageEnabled(
    env: Record<string, string | undefined> = process.env,
): boolean {
    return (env.PRICING_PAGE_ENABLED ?? '').trim() === '1';
}

/**
 * Precios previstos (informe de competencia España, 2026-12-12): Free,
 * Núcleo 9,99 €/mes o 99 €/año y Pro 19,99 €/mes o 199 €/año. Son la
 * referencia numérica única; los textos de la página viven en i18n
 * (`landing.precios.*`) y un test comprueba que dicen estas cifras. El
 * cobro NO está activo: publicar estos precios no cobra nada a nadie.
 */
export const PLANNED_PLAN_PRICES_EUR = {
    free: { monthly: 0, annual: 0 },
    inversor: { monthly: 9.99, annual: 99 },
    pro: { monthly: 19.99, annual: 199 },
} as const;

export type PricingPlanId = keyof typeof PLANNED_PLAN_PRICES_EUR;

/**
 * Plan preseleccionado en el formulario de /precios a partir de `?plan=`.
 * Cada CTA enlaza con su plan (`?plan=pro#solicitar`): sin esto, pulsar
 * «Quiero el plan Pro» o «Solicitar acceso» en Gratis registraba la
 * solicitud como Núcleo, que era el valor por defecto del formulario.
 * Un valor desconocido o ausente cae al plan recomendado, nunca a un
 * plan inventado que el formulario no sepa enviar.
 */
export function parsePricingPlanParam(
    value: string | string[] | undefined,
): PricingPlanId {
    const plan = Array.isArray(value) ? value[0] : value;
    return plan === 'free' || plan === 'pro' ? plan : 'inversor';
}
