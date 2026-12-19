/**
 * Impacto para el usuario de un estado degradado, separado de la
 * degradación de un proveedor externo.
 *
 * Antes la sonda mezclaba en el mismo «degradado» la cuota de IA
 * agotada o un proveedor de datos con límites (el resto del servicio
 * operativo, se sirve la última copia) con un inicio de sesión roto o
 * la base de datos degradada. El historial sumaba ambas cosas en un
 * solo «con limitaciones» y /estado podía decir «Operativo (16 de
 * 16)» sobre un 68,7 % de comprobaciones operativas en 30 días: la
 * cifra se leía como disponibilidad del servicio cuando buena parte
 * era cuota/límites de terceros.
 *
 * Regla general, sin nombres de ticker ni de proveedor:
 * - `none`: todo consta operativo.
 * - `provider`: lo único no operativo es una limitación de proveedor
 *   externo ya identificada como tal por la sonda (cuota de IA
 *   conocida o proveedores de datos con límites/freno). El resto del
 *   servicio consta operativo; puede afectar a la IA o a la frescura
 *   de algún dato, no es una caída del servicio.
 * - `service`: algún componente propio no está operativo o no se pudo
 *   comprobar (incluida una IA degradada por causa no identificada
 *   como cuota: no saber no se reclasifica como proveedor).
 * - `outage`: caída declarada. Nunca se suaviza a proveedor.
 */

export type StatusImpact = 'none' | 'provider' | 'service' | 'outage';

export function isStatusImpact(value: unknown): value is StatusImpact {
    return value === 'none' || value === 'provider' || value === 'service' || value === 'outage';
}

/**
 * Clasifica a partir de los componentes no operativos y de cuáles de
 * ellos constan como limitación de proveedor externo. Un componente
 * no operativo que no conste como proveedor manda: basta uno propio
 * (o sin comprobar) para que el impacto sea del servicio.
 */
export function classifyStatusImpact(input: {
    status: 'ok' | 'degraded' | 'down';
    nonOkComponents: readonly string[];
    providerLimitedComponents: readonly string[];
}): StatusImpact {
    if (input.status === 'down') return 'outage';
    if (input.status === 'ok' && input.nonOkComponents.length === 0) return 'none';
    const providerLimited = new Set(input.providerLimitedComponents);
    if (
        input.nonOkComponents.length > 0
        && input.nonOkComponents.every((component) => providerLimited.has(component))
    ) {
        return 'provider';
    }
    return 'service';
}
