import { describe, expect, it } from 'vitest';

import { createServerTimer } from '@/lib/home/server-timing';

function fakeClock(...ticks: number[]) {
    let i = 0;
    return () => ticks[Math.min(i++, ticks.length - 1)];
}

describe('createServerTimer', () => {
    it('anota cada tramo y el total desde la creacion', async () => {
        // start=0, auth: 10->35, data: 40->100, header: 120
        const timer = createServerTimer(fakeClock(0, 10, 35, 40, 100, 120));
        await expect(timer.measure('auth', async () => 'ok')).resolves.toBe('ok');
        await expect(timer.measure('data', async () => 7)).resolves.toBe(7);
        expect(timer.header()).toBe('auth;dur=25.0, data;dur=60.0, total;dur=120.0');
    });

    it('un tramo que falla se mide igualmente y relanza el mismo error', async () => {
        const boom = new Error('boom');
        const timer = createServerTimer(fakeClock(0, 5, 9, 20));
        await expect(timer.measure('data', async () => { throw boom; })).rejects.toBe(boom);
        expect(timer.header()).toBe('data;dur=4.0, total;dur=20.0');
    });

    it('lap anota el tiempo desde la creacion y luego desde la marca anterior', () => {
        // start=0, lap auth a 30, lap x a 50, header a 80
        const timer = createServerTimer(fakeClock(0, 30, 50, 80));
        timer.lap('auth');
        timer.lap('x');
        expect(timer.header()).toBe('auth;dur=30.0, x;dur=20.0, total;dur=80.0');
    });

    it('lap rechaza nombres invalidos', () => {
        expect(() => createServerTimer(fakeClock(0)).lap('a b')).toThrow(/invalid Server-Timing/);
    });

    it('sin tramos solo devuelve el total', () => {
        expect(createServerTimer(fakeClock(0, 3)).header()).toBe('total;dur=3.0');
    });

    it('rechaza nombres de metrica que romperian la cabecera', async () => {
        const timer = createServerTimer(fakeClock(0));
        let ran = false;
        await expect(timer.measure('a;b', async () => { ran = true; })).rejects.toThrow(/invalid Server-Timing/);
        expect(ran).toBe(false);
    });

    it('usa performance.now por defecto', async () => {
        const timer = createServerTimer();
        await timer.measure('x', async () => undefined);
        expect(timer.header()).toMatch(/^x;dur=\d+\.\d, total;dur=\d+\.\d$/);
    });
});

describe('sectionResponse sin timer (compatibilidad)', () => {
    it('no añade Server-Timing y conserva cuerpo y Cache-Control', async () => {
        const { sectionResponse } = await import('@/lib/home/section-response');
        const ok = await sectionResponse(async () => ({ a: 1 }), { a: 0 });
        expect(ok.headers.get('Server-Timing')).toBeNull();
        expect(ok.headers.get('Cache-Control')).toBe('no-store');
        expect(await ok.json()).toEqual({ data: { a: 1 }, error: null });
        const bad = await sectionResponse(async () => { throw new Error('500 del backend'); }, { a: 0 });
        expect(bad.headers.get('Server-Timing')).toBeNull();
        expect((await bad.json()).data).toEqual({ a: 0 });
    });
});
