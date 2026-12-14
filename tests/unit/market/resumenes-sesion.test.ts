import { describe, expect, it } from 'vitest';

import {
    estadoResumenIA,
    isResumenSlot,
    resumenMomento,
} from '@/lib/market/resumenes-sesion';

// Fechas en UTC; Madrid va UTC+1 en diciembre.
describe('resumenMomento (hora de Madrid)', () => {
    it('lunes 07:00 Madrid: vigente el semanal del domingo, siguiente la preapertura', () => {
        const momento = resumenMomento(new Date('2026-12-14T06:00:00Z'));
        expect(momento.vigente).toBe('semanal');
        expect(momento.siguiente).toBe('preapertura');
        expect(momento.siguienteEnDias).toBe(0);
        expect(momento.siguienteHora).toBe('08:30');
    });

    it('lunes 15:00 Madrid: vigente el de mediodía, siguiente el cierre', () => {
        const momento = resumenMomento(new Date('2026-12-14T14:00:00Z'));
        expect(momento.vigente).toBe('mediodia');
        expect(momento.siguiente).toBe('cierre');
        expect(momento.siguienteHora).toBe('22:15');
    });

    it('viernes 23:00 Madrid: vigente el cierre, siguiente el semanal del domingo', () => {
        const momento = resumenMomento(new Date('2026-12-18T22:00:00Z'));
        expect(momento.vigente).toBe('cierre');
        expect(momento.siguiente).toBe('semanal');
        expect(momento.siguienteEnDias).toBe(2);
    });

    it('domingo 20:00 Madrid: vigente el semanal, siguiente la preapertura del lunes', () => {
        const momento = resumenMomento(new Date('2026-12-13T19:00:00Z'));
        expect(momento.vigente).toBe('semanal');
        expect(momento.siguiente).toBe('preapertura');
        expect(momento.siguienteEnDias).toBe(1);
    });
});

describe('estadoResumenIA', () => {
    it('con cuota agotada declara la pausa con motivo y fecha de vuelta', () => {
        expect(estadoResumenIA({
            can_start: false,
            state: 'paused',
            reason: 'quota',
            resets_at: '2026-12-25T11:18:00Z',
            retry_after_seconds: null,
        })).toEqual({
            estado: 'en_pausa',
            reason: 'quota',
            resetsAt: '2026-12-25T11:18:00Z',
            retryAfterSeconds: null,
        });
    });

    it('sin respuesta del backend no inventa motivo', () => {
        expect(estadoResumenIA(null)).toEqual({
            estado: 'en_pausa',
            reason: 'not_probed',
            resetsAt: null,
            retryAfterSeconds: null,
        });
    });

    it('disponible solo si el backend dice que puede arrancar', () => {
        expect(estadoResumenIA({
            can_start: true, state: 'degraded', reason: 'fallback', resets_at: null, retry_after_seconds: null,
        })).toEqual({ estado: 'disponible' });
    });
});

describe('isResumenSlot', () => {
    it('acepta los cuatro momentos y rechaza el resto', () => {
        expect(isResumenSlot('preapertura')).toBe(true);
        expect(isResumenSlot('semanal')).toBe(true);
        expect(isResumenSlot('apertura')).toBe(false);
        expect(isResumenSlot(null)).toBe(false);
    });
});
