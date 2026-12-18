import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    degradedReasons, isTransientResearchFailure, launchResearchBatch, pick, researchFailureReason, settleResearchBatch, splitSettleByEntry, type ResearchSettled,
} from '@/lib/research/parallel-fetch';

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

describe('researchFailureReason', () => {
    it('distingue timeout, abort, mensaje y valores crudos', () => {
        expect(researchFailureReason(new DOMException('t', 'TimeoutError'))).toBe('timeout');
        expect(researchFailureReason(new DOMException('a', 'AbortError'))).toBe('abort');
        expect(researchFailureReason(new Error('boom'))).toBe('boom');
        expect(researchFailureReason({ message: '' })).toBe('[object Object]');
        expect(researchFailureReason('texto')).toBe('texto');
        expect(researchFailureReason(null)).toBe('null');
    });
});

describe('settleResearchBatch', () => {
    it('una tarea que falla no tumba a las demás', async () => {
        const out = await settleResearchBatch([
            { key: 'a', promise: Promise.resolve(1) },
            { key: 'b', promise: Promise.reject(new Error('x')) },
        ]);
        expect(out[0]).toEqual({ key: 'a', ok: true, value: 1 });
        expect(out[1]).toMatchObject({ key: 'b', ok: false, reason: 'x' });
    });
    it('un fallo transitorio se reintenta solo una vez y recupera (TIR en frio)', async () => {
        const retry = vi.fn(async () => 42);
        const err = Object.assign(new Error('motor 503'), { code: 'RESEARCH_API_ERROR', statusCode: 503 });
        const p = settleResearchBatch([{ key: 'tir', promise: Promise.reject(err), retry }], 12_000);
        await vi.advanceTimersByTimeAsync(401);
        expect(await p).toEqual([{ key: 'tir', ok: true, value: 42 }]);
        expect(retry).toHaveBeenCalledTimes(1);
    });
    it('un 4xx no se reintenta: no se arregla solo', async () => {
        const retry = vi.fn(async () => 42);
        const err = Object.assign(new Error('no encontrado'), { code: 'RESEARCH_API_ERROR', statusCode: 404 });
        const out = await settleResearchBatch([{ key: 'x', promise: Promise.reject(err), retry }], 12_000);
        expect(out[0]).toMatchObject({ key: 'x', ok: false, reason: 'no encontrado' });
        expect(retry).not.toHaveBeenCalled();
    });
    it('una lectura lenta pero en vuelo NO se relanza: la gracia recoge el dato (motor frío)', async () => {
        // Regresión «módulos de ficha en frío»: el presupuesto (12 s) es
        // menor que el timeout de las lecturas (15 s) y el arranque en
        // frío ronda 10 s. Antes, a los 8 s se lanzaba el reintento sobre
        // la lectura en vuelo (duplicando el fan-out) y a los 12 la
        // sección salía en error aunque el dato llegaba a los 14.
        const retry = vi.fn(async () => 7);
        const slow = new Promise<number>((resolve) => { setTimeout(() => resolve(42), 14_000); });
        const p = settleResearchBatch([{ key: 'thesis', promise: slow, retry }], 12_000);
        await vi.advanceTimersByTimeAsync(14_001);
        expect(await p).toEqual([{ key: 'thesis', ok: true, value: 42 }]);
        expect(retry).not.toHaveBeenCalled();
    });
    it('una lectura colgada de verdad agota presupuesto + gracia y degrada a timeout sin relanzar', async () => {
        const retry = vi.fn(async () => 7);
        const p = settleResearchBatch(
            [{ key: 'slow', promise: new Promise<number>(() => {}), retry }],
            12_000,
        );
        await vi.advanceTimersByTimeAsync(18_001);
        expect(await p).toEqual([{ key: 'slow', ok: false, reason: 'timeout' }]);
        expect(retry).not.toHaveBeenCalled();
    });
    it('isTransientResearchFailure distingue transitorio de permanente', () => {
        expect(isTransientResearchFailure(Object.assign(new Error('x'), { statusCode: 429 }))).toBe(true);
        expect(isTransientResearchFailure(Object.assign(new Error('x'), { code: 'EXTERNAL_API_ERROR' }))).toBe(true);
        expect(isTransientResearchFailure(new DOMException('t', 'TimeoutError'))).toBe(true);
        expect(isTransientResearchFailure(Object.assign(new Error('x'), { statusCode: 400 }))).toBe(false);
        expect(isTransientResearchFailure(new Error('boom'))).toBe(false);
    });
    it('una tarea colgada se corta por presupuesto como timeout', async () => {
        const hang = new Promise<number>(() => {});
        const p = settleResearchBatch([{ key: 'h', promise: hang }, { key: 'ok', promise: Promise.resolve(2) }], 1000);
        // Presupuesto 1000 + gracia en vuelo min(6000, 1000/2) = 1500.
        await vi.advanceTimersByTimeAsync(1501);
        expect(await p).toEqual([{ key: 'h', ok: false, reason: 'timeout' }, { key: 'ok', ok: true, value: 2 }]);
    });
});

describe('launchResearchBatch', () => {
    it('todas las tareas arrancan a la vez y comparten la señal', async () => {
        const seen: AbortSignal[] = [];
        const batch = launchResearchBatch([
            { key: 'a', run: async (s) => { seen.push(s); return 'A'; } },
            { key: 'b', run: async (s) => { seen.push(s); return 'B'; } },
        ]);
        expect(batch.size).toBe(2);
        expect(seen).toHaveLength(2);
        expect(seen[0]).toBe(batch.signal);
        const res = await batch.settle();
        expect(res.map((r) => r.ok)).toEqual([true, true]);
    });
    it('agotado el presupuesto aborta la señal y las tareas que la respetan fallan con abort', async () => {
        const batch = launchResearchBatch([
            { key: 'slow', run: (signal) => new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason))) },
        ], 500);
        const settled = batch.settle();
        await vi.advanceTimersByTimeAsync(501);
        expect(batch.signal.aborted).toBe(true);
        expect(await settled).toEqual([expect.objectContaining({ key: 'slow', ok: false, reason: 'abort' })]);
    });
    it('un rechazo no manejado antes de settle no revienta el proceso', async () => {
        const batch = launchResearchBatch([{ key: 'x', run: () => Promise.reject(new Error('tarde')) }]);
        await vi.advanceTimersByTimeAsync(10);
        expect(await batch.settle()).toEqual([expect.objectContaining({ ok: false, reason: 'tarde' })]);
    });
});

describe('pick / degradedReasons', () => {
    const settled: ResearchSettled<number>[] = [
        { key: 'a', ok: true, value: 0 },
        { key: 'b', ok: false, reason: 'timeout' },
    ];
    it('pick devuelve el valor (incluso 0) o el respaldo si falló o no existe', () => {
        expect(pick(settled, 'a', 9)).toBe(0);
        expect(pick(settled, 'b', 9)).toBe(9);
        expect(pick(settled, 'zzz', 9)).toBe(9);
    });
    it('degradedReasons lista solo los fallos', () => {
        expect(degradedReasons(settled)).toEqual([{ key: 'b', reason: 'timeout' }]);
        expect(degradedReasons([])).toEqual([]);
    });
});

describe('splitSettleByEntry', () => {
    it('la entrada se resuelve sin esperar al resto (el resto sigue pendiente)', async () => {
        let releaseRest: (value: string) => void = () => {};
        const slow = new Promise<string>((resolve) => { releaseRest = resolve; });
        const { entry, rest } = splitSettleByEntry([
            { key: 'main', promise: Promise.resolve('M') },
            { key: 'peers', promise: slow },
        ], 'main');
        let restDone = false;
        void rest.then(() => { restDone = true; });
        expect(await entry).toEqual([{ key: 'main', ok: true, value: 'M' }]);
        await Promise.resolve();
        expect(restDone).toBe(false);
        releaseRest('P');
        expect(await rest).toEqual([{ key: 'peers', ok: true, value: 'P' }]);
    });

    it('cada lado conserva su degradacion: fallo en el resto no toca la entrada y viceversa', async () => {
        const a = splitSettleByEntry([
            { key: 'main', promise: Promise.resolve(1) },
            { key: 'x', promise: Promise.reject(new Error('caida')) },
        ], 'main');
        expect(await a.entry).toEqual([{ key: 'main', ok: true, value: 1 }]);
        expect(await a.rest).toEqual([expect.objectContaining({ key: 'x', ok: false, reason: 'caida' })]);
        const b = splitSettleByEntry([
            { key: 'main', promise: Promise.reject(new Error('motor')) },
            { key: 'x', promise: Promise.resolve(2) },
        ], 'main');
        expect(await b.entry).toEqual([expect.objectContaining({ key: 'main', ok: false, reason: 'motor' })]);
        expect(await b.rest).toEqual([{ key: 'x', ok: true, value: 2 }]);
    });

    it('el presupuesto corta cada lado por separado, con el reloj desde el lanzamiento', async () => {
        const { entry, rest } = splitSettleByEntry([
            { key: 'main', promise: new Promise<number>(() => {}) },
            { key: 'x', promise: Promise.resolve(3) },
        ], 'main', 1000);
        await vi.advanceTimersByTimeAsync(1501);
        expect(await entry).toEqual([{ key: 'main', ok: false, reason: 'timeout' }]);
        expect(await rest).toEqual([{ key: 'x', ok: true, value: 3 }]);
    });

    it('sin clave de entrada todo va al resto y la entrada queda vacia; clave ausente tambien', async () => {
        const tasks = [{ key: 'a', promise: Promise.resolve(1) }, { key: 'b', promise: Promise.resolve(2) }];
        const none = splitSettleByEntry(tasks, undefined);
        expect(await none.entry).toEqual([]);
        expect((await none.rest).map((e) => e.key)).toEqual(['a', 'b']);
        const missing = splitSettleByEntry(tasks, 'zzz');
        expect(await missing.entry).toEqual([]);
        expect((await missing.rest).map((e) => e.key)).toEqual(['a', 'b']);
        expect(await splitSettleByEntry([], 'a').rest).toEqual([]);
    });
});

describe('splitSettleByEntry byKey: cada módulo espera solo su lectura', () => {
    it('insiders listo no espera a holders colgado (antes: lote entero, 18 s de esqueleto)', async () => {
        const { byKey, rest } = splitSettleByEntry([
            { key: 'insiders', promise: Promise.resolve('form4') },
            { key: 'holders', promise: new Promise<string>(() => {}) },
            { key: 'politicos', promise: Promise.resolve('trades') },
        ], undefined, 1000);
        // Sin avanzar el reloj: la lectura rápida ya está recogida.
        expect(await byKey.get('insiders')).toEqual({ key: 'insiders', ok: true, value: 'form4' });
        expect(await byKey.get('politicos')).toEqual({ key: 'politicos', ok: true, value: 'trades' });
        let restDone = false;
        void rest.then(() => { restDone = true; });
        await Promise.resolve();
        expect(restDone).toBe(false);
        await vi.advanceTimersByTimeAsync(1501);
        expect(await byKey.get('holders')).toEqual({ key: 'holders', ok: false, reason: 'timeout' });
        expect((await rest).map((e) => e.key)).toEqual(['insiders', 'holders', 'politicos']);
    });

    it('byKey y rest comparten resolución: el reintento no se duplica por recoger dos veces', async () => {
        const retry = vi.fn(async () => 42);
        const err = Object.assign(new Error('motor 503'), { statusCode: 503 });
        const { byKey, rest } = splitSettleByEntry([
            { key: 'tesis', promise: Promise.reject(err), retry },
        ], undefined, 12_000);
        await vi.advanceTimersByTimeAsync(401);
        expect(await byKey.get('tesis')).toEqual({ key: 'tesis', ok: true, value: 42 });
        expect(await rest).toEqual([{ key: 'tesis', ok: true, value: 42 }]);
        expect(retry).toHaveBeenCalledTimes(1);
    });
});
