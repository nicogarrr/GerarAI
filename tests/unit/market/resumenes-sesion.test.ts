import { describe, expect, it } from 'vitest';

import {
    RESUMENES_DISPONIBILIDAD_PLAZO_MS,
    RESUMENES_PULSO_PLAZO_MS,
    conPlazo,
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

describe('conPlazo (carga fría de /resumenes)', () => {
    it('devuelve el valor si llega dentro del plazo', async () => {
        await expect(conPlazo(Promise.resolve('foto'), 1_000, null)).resolves.toBe('foto');
    });

    it('vencido el plazo devuelve el respaldo sin esperar a la carga lenta', async () => {
        const lenta = new Promise<string>((resolve) => setTimeout(() => resolve('tarde'), 60));
        const inicio = Date.now();
        await expect(conPlazo(lenta, 10, null)).resolves.toBeNull();
        expect(Date.now() - inicio).toBeLessThan(60);
        // La carga subyacente no se cancela: sigue y puede poblar la caché.
        await expect(lenta).resolves.toBe('tarde');
    });

    it('un rechazo dentro del plazo devuelve el respaldo, no lanza', async () => {
        await expect(conPlazo(Promise.reject(new Error('yahoo')), 1_000, null)).resolves.toBeNull();
    });

    it('un rechazo tardío tras el plazo queda absorbido', async () => {
        const lenta = new Promise<string>((_resolve, reject) =>
            setTimeout(() => reject(new Error('tarde')), 20));
        await expect(conPlazo(lenta, 5, null)).resolves.toBeNull();
        // Deja vencer el rechazo tardío: si quedara sin manejar, vitest
        // lo señalaría como unhandled rejection.
        await new Promise((resolve) => setTimeout(resolve, 40));
    });

    it('plazo no positivo o no finito espera sin límite', async () => {
        await expect(conPlazo(Promise.resolve(1), 0, null)).resolves.toBe(1);
        await expect(conPlazo(Promise.resolve(2), Number.NaN, null)).resolves.toBe(2);
    });

    it('los plazos de la página son cortos frente al esqueleto degradado (15 s)', () => {
        expect(RESUMENES_PULSO_PLAZO_MS).toBeGreaterThan(0);
        expect(RESUMENES_PULSO_PLAZO_MS).toBeLessThan(15_000);
        expect(RESUMENES_DISPONIBILIDAD_PLAZO_MS).toBeGreaterThan(0);
        expect(RESUMENES_DISPONIBILIDAD_PLAZO_MS).toBeLessThan(RESUMENES_PULSO_PLAZO_MS);
    });
});
