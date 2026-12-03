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
