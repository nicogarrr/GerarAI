/**
 * Informe de huecos de material posterior: clasificacion pura sobre un registro sintetico.
 * Ejecucion: node --experimental-strip-types --test scripts/ir-post-event-gaps.test.ts
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import { postEventGaps } from './ir-post-event-gaps.mjs';

const A = (kind: string) => ({ kind, url: 'https://x.test/a', source: 'https://x.test/s' });
const REG = {
    ZZZ: {
        events: [
            { date: '2026-11-01', period: 'T3', url: 'https://x.test/1', assets: [A('webcast')] }, // hueco
            { date: '2026-08-01', period: 'T2', url: 'https://x.test/2', assets: [A('directo'), A('transcripcion')] },
            { date: '2026-05-01', period: 'T1', url: 'https://x.test/3', assets: [A('webcast'), A('grabacion')] },
            { date: '2026-02-01', period: 'T4', url: 'https://x.test/4' }, // sin material
            { date: '2026-02-02', period: 'T4b', url: 'https://x.test/5', assets: [A('presentacion')] }, // sin directo: no es hueco
        ],
    },
    AAA: {
        events: [
            { date: '2026-12-07', period: 'hoy', url: 'https://x.test/6', assets: [A('webcast')] }, // hoy = futuro
            { date: '2026-12-06', period: 'ayer', url: 'https://x.test/7', assets: [A('webcast')] }, // ayer = pasado, hueco
            { date: '07/12/2026', period: 'rara', url: 'https://x.test/8', assets: [A('webcast')] },
        ],
    },
};

test('clasifica por fecha, directo y material posterior', () => {
    const r = postEventGaps(REG, '2026-12-07');
    assert.equal(r.eventos, 8);
    assert.equal(r.pasados, 6);
    assert.equal(r.futuros, 1);
    assert.equal(r.fecha_ilegible, 1);
    assert.equal(r.pasados_sin_material, 1);
    assert.equal(r.pasados_con_directo, 4);
    assert.equal(r.pasados_con_grabacion, 1);
    assert.equal(r.pasados_con_transcripcion, 1);
    assert.equal(r.huecos_directo_sin_material_posterior, 2);
    assert.deepEqual(
        r.huecos.map((h: { ticker: string; date: string }) => `${h.ticker} ${h.date}`),
        ['AAA 2026-12-06', 'ZZZ 2026-11-01'],
    );
});

test('una fecha de corte invalida lanza en vez de adivinar', () => {
    assert.throws(() => postEventGaps(REG, 'hoy'));
    assert.throws(() => postEventGaps(REG, '2026-13-45'));
});

test('sobre el registro real los contadores cuadran y no hay fechas ilegibles', async () => {
    // @ts-expect-error TS5097: la extension explicita la exige node --experimental-strip-types.
    const { IR_REGISTRY } = await import('../lib/ir-registry.ts');
    const r = postEventGaps(IR_REGISTRY, '2099-01-01');
    assert.equal(r.fecha_ilegible, 0);
    assert.equal(r.futuros, 0);
    assert.equal(r.pasados, r.eventos);
    assert.ok(r.huecos.length <= r.pasados_con_directo);
});
