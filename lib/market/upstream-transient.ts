/**
 * ¿Un fallo de proveedor es TRANSITORIO (reintentar tiene sentido) o la
 * respuesta es una negativa válida (no hay cotización para ese símbolo)?
 *
 * Solo una negativa válida puede entrar en la caché negativa de cotizaciones:
 * un 429, un 5xx, un timeout o un fallo de red no dicen nada del símbolo y
 * cachearlos escondería un dato real hasta el TTL.
 *
 * Negativa válida = HTTP 4xx distinto de 408/425/429 (p. ej. el 403/404 con
 * que Finnhub free rechaza símbolos que no cubre). Todo lo demás, incluido
 * un error sin código HTTP o desconocido, es transitorio (conservador).
 */
import { ExternalAPIError, RateLimitError } from '@/lib/types/errors';

const TRANSIENT_4XX = new Set([408, 425, 429]);

export function isTransientHttpStatus(status: number): boolean {
    return status >= 500 || TRANSIENT_4XX.has(status) || status < 400;
}

export function isTransientUpstreamError(error: unknown): boolean {
    if (error instanceof RateLimitError) return true;
    if (error instanceof ExternalAPIError) {
        const original = error.originalError as { status?: unknown } | null | undefined;
        const status = original && typeof original === 'object' ? original.status : undefined;
        return typeof status === 'number' ? isTransientHttpStatus(status) : true;
    }
    return true;
}
