import { describe, expect, it } from 'vitest';

import { FIRST_RUN_ROUTE, shouldShowFirstRun } from '@/lib/home/first-run';

describe('shouldShowFirstRun (primera entrada)', () => {
    it('sin nivel elegido aterriza en «Empieza aquí», no en el panel', () => {
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: undefined })).toBe(true);
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: '0' })).toBe(true);
    });

    it('con nivel elegido Inicio es el panel de siempre', () => {
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: undefined })).toBe(false);
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: '1' })).toBe(false);
    });

    it('?panel=1 es la salida al panel sin fingir una elección de nivel', () => {
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: '1' })).toBe(false);
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: ['1', '0'] })).toBe(false);
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: [] })).toBe(true);
    });

    it('?guia=1 mantiene la guía tras elegir nivel para seguir la ruta corta', () => {
        // Elegir nivel no expulsa al panel: la guía sigue con los tres
        // pasos visibles hasta que la persona decide entrar.
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: undefined, guideParam: '1' })).toBe(true);
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: undefined, guideParam: '1' })).toBe(true);
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: undefined, guideParam: ['1', '0'] })).toBe(true);
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: undefined, guideParam: '0' })).toBe(false);
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: undefined, guideParam: [] })).toBe(false);
    });

    it('?panel=1 manda sobre ?guia=1: entrar al panel siempre funciona', () => {
        expect(shouldShowFirstRun({ experienceChosen: true, panelParam: '1', guideParam: '1' })).toBe(false);
        expect(shouldShowFirstRun({ experienceChosen: false, panelParam: '1', guideParam: '1' })).toBe(false);
    });

    it('la ruta corta son tres pasos en orden con destino directo', () => {
        expect(FIRST_RUN_ROUTE.map((step) => step.key)).toEqual(['follow', 'read', 'alert']);
        expect(FIRST_RUN_ROUTE.map((step) => step.href)).toEqual([
            '/watchlist?anadir=1',
            '/research',
            '/alerts',
        ]);
    });
});
