import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AppError } from '@/lib/types/errors';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { findUnavailableViewFailure } from '@/lib/research/view-outage';
import { RESEARCH_RENDER_BUDGET_MS, splitSettleByEntry } from '@/lib/research/parallel-fetch';

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

const down = () => new AppError('motor caido', 'EXTERNAL_API_ERROR', 502);

describe('splitSettleByEntry: comportamiento que usa la ficha (cierra huecos de #6831)', () => {
    it('clave de entrada undefined (overview): entry vacio, todo va a rest y la caida no dispara BackendOffline', async () => {
        const { entry, rest } = splitSettleByEntry([
            { key: 'peers', promise: Promise.reject(down()) },
            { key: 'terminal', promise: Promise.resolve(1) },
        ], undefined);
        const entrySettled = await entry;
        expect(entrySettled).toEqual([]);
        expect(findUnavailableViewFailure(entrySettled, isBackendUnavailableError)).toBeNull();
        const restSettled = await rest;
        expect(restSettled.map((e) => e.key)).toEqual(['peers', 'terminal']);
        // La caida sigue visible para su seccion (viewData la relanza), no se pierde.
        expect(findUnavailableViewFailure(restSettled, isBackendUnavailableError)).toMatchObject({ key: 'peers' });
    });

    it('con clave de entrada: caida de la entrada si degrada a BackendOffline; caida de una no-entrada no', async () => {
        const tasks = (entryFails: boolean) => [
            { key: 'valuation', promise: entryFails ? Promise.reject(down()) : Promise.resolve(1) },
            { key: 'peers', promise: entryFails ? Promise.resolve(2) : Promise.reject(down()) },
        ];
        const a = splitSettleByEntry(tasks(true), 'valuation');
        expect(findUnavailableViewFailure(await a.entry, isBackendUnavailableError)).toMatchObject({ key: 'valuation' });
        await a.rest;
        const b = splitSettleByEntry(tasks(false), 'valuation');
        expect(findUnavailableViewFailure(await b.entry, isBackendUnavailableError)).toBeNull();
        expect(findUnavailableViewFailure(await b.rest, isBackendUnavailableError)).toMatchObject({ key: 'peers' });
    });

    it('presupuesto del lado rest: una lectura colgada corta a timeout con el presupuesto dado, sin tocar a la rapida ni a la entrada', async () => {
        const { entry, rest } = splitSettleByEntry([
            { key: 'main', promise: Promise.resolve('m') },
            { key: 'fast', promise: Promise.resolve('f') },
            { key: 'hung', promise: new Promise<string>(() => {}) },
        ], 'main', 500);
        let restDone = false;
        void rest.then(() => { restDone = true; });
        await vi.advanceTimersByTimeAsync(499);
        expect(restDone).toBe(false);
        await vi.advanceTimersByTimeAsync(2);
        expect(await entry).toEqual([{ key: 'main', ok: true, value: 'm' }]);
        expect(await rest).toEqual([
            { key: 'fast', ok: true, value: 'f' },
            { key: 'hung', ok: false, reason: 'timeout' },
        ]);
    });

    it('sin presupuesto explicito el lado rest usa RESEARCH_RENDER_BUDGET_MS', async () => {
        const { rest } = splitSettleByEntry([{ key: 'hung', promise: new Promise<string>(() => {}) }], 'main');
        let restDone = false;
        void rest.then(() => { restDone = true; });
        await vi.advanceTimersByTimeAsync(RESEARCH_RENDER_BUDGET_MS - 1);
        expect(restDone).toBe(false);
        await vi.advanceTimersByTimeAsync(2);
        expect(await rest).toEqual([{ key: 'hung', ok: false, reason: 'timeout' }]);
    });
});
