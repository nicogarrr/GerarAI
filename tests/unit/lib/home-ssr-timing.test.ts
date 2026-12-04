import { describe, expect, it } from 'vitest';

import { createSsrTimer, MW_START_HEADER, SSR_TIMING_LOG_MIN_MS } from '@/lib/home/ssr-timing';

function clock(steps: number[]) {
    let i = 0;
    return () => steps[Math.min(i++, steps.length - 1)];
}

describe('createSsrTimer', () => {
    it('no registra nada si el layout es rapido y no hay cola', () => {
        const timer = createSsrTimer(clock([0, 10, 20, 30]), () => 5000);
        expect(timer.line('/inicio', null)).toBeNull();
    });

    it('registra tramos, cola y total cuando el layout pasa el umbral', async () => {
        // start=0, auth: 0->1500, i18n: 1500->1600, line: total 2000
        const timer = createSsrTimer(clock([0, 0, 1500, 1500, 1600, 2000]), () => 10_000);
        await timer.measure('auth', async () => 'u');
        await timer.measure('i18n', async () => 't');
        expect(timer.line('/inicio', '9000')).toBe('[ssr-timing] /inicio rid=9000 queue=1000 auth=1500 i18n=100 total=2000 ms');
    });

    it('registra por cola aunque el layout sea rapido', () => {
        const timer = createSsrTimer(clock([0, 5]), () => 20_000);
        const line = timer.line('/portfolio', String(20_000 - SSR_TIMING_LOG_MIN_MS));
        expect(line).toBe('[ssr-timing] /portfolio rid=19000 queue=1000 total=5 ms');
    });

    it('ignora una cabecera de cola invalida y limpia la ruta', () => {
        const timer = createSsrTimer(clock([0, 2000]), () => 1);
        expect(timer.line('/research/GOOGL?x=<script>', 'abc')).toBe('[ssr-timing] /research/GOOGLxscript total=2000 ms');
        const t2 = createSsrTimer(clock([0, 2000]), () => 1);
        expect(t2.line('/a', '0')).toBe('[ssr-timing] /a total=2000 ms');
    });

    it('la cola nunca es negativa', () => {
        const timer = createSsrTimer(clock([0, 2000]), () => 100);
        expect(timer.line('/a', '5000')).toBe('[ssr-timing] /a rid=5000 queue=0 total=2000 ms');
    });

    it('anota la duracion aunque la lectura falle y relanza el error', async () => {
        const timer = createSsrTimer(clock([0, 0, 1200, 1300]), () => 1);
        await expect(timer.measure('auth', async () => { throw new Error('x'); })).rejects.toThrow('x');
        expect(timer.line('/a', null)).toBe('[ssr-timing] /a auth=1200 total=1300 ms');
    });

    it('rechaza nombres invalidos', async () => {
        const timer = createSsrTimer();
        await expect(timer.measure('Bad Name', async () => 1)).rejects.toThrow(/invalid/);
    });

    it('expone el nombre de la cabecera interna', () => {
        expect(MW_START_HEADER).toBe('x-mw-start');
    });

    it('en scope page no calcula cola: anade rid, scope y since-mw', async () => {
        // wall: 1o al crear (wallStart), 2o en line() (fin de pagina).
        const walls = [10_000, 13_500];
        let w = 0;
        const timer = createSsrTimer(clock([0, 0, 2500, 3200]), () => walls[Math.min(w++, 1)]);
        await timer.measure('snapshot', async () => 's');
        expect(timer.line('/research/KO', '9000', { scope: 'page' })).toBe(
            '[ssr-timing] /research/KO rid=9000 scope=page snapshot=2500 since-mw=4500 total=3200 ms',
        );
    });

    it('en scope page sin sello del middleware no inventa rid ni since-mw', () => {
        const timer = createSsrTimer(clock([0, 1500]), () => 1);
        expect(timer.line('/research/KO', null, { scope: 'page' })).toBe('[ssr-timing] /research/KO scope=page total=1500 ms');
    });

    it('en scope page rapido no registra aunque haya sello viejo', () => {
        const timer = createSsrTimer(clock([0, 50]), () => 100_000);
        expect(timer.line('/research/KO', '1', { scope: 'page' })).toBeNull();
    });
});
