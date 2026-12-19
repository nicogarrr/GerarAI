// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { holdingDisplayMode, valuationHoldLabel } from '@/lib/portfolio/holding-display';

describe('holdingDisplayMode', () => {
    it('con coste y divisa disponible muestra la rentabilidad', () => {
        expect(holdingDisplayMode({ cost: 1000, value: 1100, valueMissing: false, fxMissing: false })).toBe('gain');
    });
    it('sin base de coste pero con valor convertible muestra solo el valor (rentabilidad N/D)', () => {
        expect(holdingDisplayMode({ cost: 0, value: 1100, valueMissing: false, fxMissing: false })).toBe('value');
    });
    it('con coste pero sin tipo de cambio no puede mostrar rentabilidad: cae a valor', () => {
        expect(holdingDisplayMode({ cost: 1000, value: 1100, valueMissing: false, fxMissing: true })).toBe('value');
    });
    it('sin coste y sin valor: N/D', () => {
        expect(holdingDisplayMode({ cost: 0, value: 0, valueMissing: true, fxMissing: false })).toBe('na');
        expect(holdingDisplayMode({ cost: 0, value: 0, valueMissing: false, fxMissing: true })).toBe('na');
    });
    it('valoración en suspensión: nunca el valor guardado, aunque viaje un número (A21)', () => {
        expect(holdingDisplayMode({ cost: 1000, value: 1100, valueMissing: false, fxMissing: true, valuationHold: { reason: 'split', effectiveDate: '2026-06-02' } })).toBe('na');
    });
    it('coste en revisión: sin G/P por posición, cae a valor como en Cartera (A21)', () => {
        expect(holdingDisplayMode({ cost: 1000, value: 1100, valueMissing: false, fxMissing: false, costReviewMessage: 'Revisión IBKR' })).toBe('value');
    });
    it('sin cotización pero con venta ejecutada: G/P estimada como en Cartera (A22)', () => {
        expect(holdingDisplayMode({ cost: 1000, value: 1100, valueMissing: false, fxMissing: false, quoteMissing: true, pnlBasis: 'last_sell' })).toBe('gain');
        expect(holdingDisplayMode({ cost: 1000, value: 1100, valueMissing: false, fxMissing: false, quoteMissing: true, pnlBasis: null })).toBe('value');
    });
    it('un corto valorado sin coste conserva el valor firmado, no una G/P', () => {
        const short = { cost: null, value: -50, gainPercent: null, valueMissing: false, fxMissing: false };
        expect(holdingDisplayMode(short)).toBe('value');
        expect(holdingDisplayMode({ ...short, valueMissing: true })).toBe('na');
        expect(holdingDisplayMode({ ...short, value: 0 })).toBe('na');
        expect(holdingDisplayMode({ ...short, value: Number.POSITIVE_INFINITY })).toBe('na');
        expect(holdingDisplayMode({ ...short, valuationHold: { reason: 'split', effectiveDate: null } })).toBe('na');
    });
    it('un valor ausente (valueMissing) no cuenta como valor aunque llegue un número', () => {
        expect(holdingDisplayMode({ cost: 0, value: 500, valueMissing: true, fxMissing: false })).toBe('na');
    });
});

describe('valuationHoldLabel', () => {
    it('explica el motivo con la fecha en formato dd/mm/aaaa', () => {
        expect(valuationHoldLabel({ reason: 'split', effectiveDate: '2026-06-02' }))
            .toBe('Valoración pendiente: split del 02/06/2026 sin precio post-split verificado');
    });
    it('sin fecha no inventa ninguna', () => {
        expect(valuationHoldLabel({ reason: 'split', effectiveDate: null }))
            .toBe('Valoración pendiente: sin precio post-split verificado');
    });
});
