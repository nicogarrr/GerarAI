/**
 * La página /precios se queda creada pero apagada hasta que el dueño active
 * la parte comercial (pago, términos y SLA). Sin `PRICING_PAGE_ENABLED=1`
 * responde 404, no aparece en la navegación pública ni en el sitemap; el
 * formulario de lista de espera sigue existiendo en el código para cuando se
 * encienda.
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
