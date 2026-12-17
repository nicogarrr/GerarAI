import type { Alert } from '@/lib/actions/alerts.actions';

/**
 * Última observación del motor frente al umbral: precio de cierre o
 * variación porcentual, y su distancia.
 *
 * La distancia de una regla de precio es el movimiento que el precio
 * evaluado tendría que hacer para llegar al umbral, así que el
 * denominador es el precio evaluado, no el umbral: con precio 80 y
 * umbral 100 falta un +25 % (20/80), no un 20 % (20/100); con precio
 * 125 y umbral 100 sobra un 20 % (25/125), no un 25 %. Dividir por el
 * umbral mezclaba la base y la distancia no era el movimiento real.
 */
export function alertPriceView(alert: Alert): { value: number; distance: number } | null {
    if (alert.type !== 'price_above' && alert.type !== 'price_below' && alert.type !== 'price_change') {
        return null;
    }
    const raw = alert.lastValue;
    if (raw == null || String(raw).trim() === '' || !String(alert.condition.value ?? '').trim()) return null;
    const value = Number(raw);
    const threshold = Number(alert.condition.value);
    if (!Number.isFinite(value) || !Number.isFinite(threshold)) return null;
    if (alert.type === 'price_change') {
        // En una regla de cambio el umbral son puntos porcentuales: la
        // distancia es la resta, no un cociente.
        return { value, distance: Math.abs(value - threshold) };
    }
    if (value === 0) return null;
    return { value, distance: Math.abs((threshold - value) / value) * 100 };
}
