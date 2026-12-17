import { describe, expect, it } from 'vitest';
import type { Alert } from '@/lib/actions/alerts.actions';
import { alertPriceView } from '@/lib/alerts/price-view';

const make = (overrides: Partial<Alert> = {}): Alert => ({
    _id: '1', symbol: 'AAPL', type: 'price_above', condition: { operator: '>', value: 100 },
    isActive: true, createdAt: '2026-10-01T00:00:00Z', updatedAt: '2026-10-01T00:00:00Z',
    channels: ['in_app'], triggerCount: 0, ...overrides,
});

describe('alertPriceView: distancia al umbral', () => {
    it('el denominador es el precio evaluado: 80 frente a 100 falta un 25 %', () => {
        // 20/80 = 25 % de subida para llegar; dividir por el umbral
        // (20/100) decía 20 %, que no es el movimiento necesario.
        expect(alertPriceView(make({ lastValue: '80' }))).toEqual({ value: 80, distance: 25 });
    });
    it('por encima del umbral: 125 frente a 100 sobra un 20 %', () => {
        expect(alertPriceView(make({
            type: 'price_below', condition: { operator: '<', value: 100 }, lastValue: '125',
        }))).toEqual({ value: 125, distance: 20 });
    });
    it('en el umbral la distancia es cero y sin precio evaluado no hay distancia', () => {
        expect(alertPriceView(make({ lastValue: '100' }))?.distance).toBe(0);
        expect(alertPriceView(make({ lastValue: null }))).toBeNull();
        expect(alertPriceView(make({ lastValue: '0' }))).toBeNull();
    });
    it('price_change sigue en puntos porcentuales, sin cociente', () => {
        expect(alertPriceView(make({
            type: 'price_change', condition: { operator: '>', value: 5 }, lastValue: '3.5',
        }))).toEqual({ value: 3.5, distance: 1.5 });
    });
});
