import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AppError } from '@/lib/types/errors';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { findUnavailableViewFailure } from '@/lib/research/view-outage';
import { ENTRY_WORKSPACE, entrySettledFor, splitViewReads } from '@/lib/research/view-entry';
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

    it('entrada colgada: el timeout de presupuesto degrada a BackendOffline en vez de perderse en viewData', async () => {
        const { entry, rest } = splitSettleByEntry([
            { key: 'thesis', promise: new Promise<string>(() => {}) },
            { key: 'peers', promise: Promise.resolve('p') },
        ], 'thesis', 500);
        await vi.advanceTimersByTimeAsync(501);
        expect(await entry).toEqual([{ key: 'thesis', ok: false, reason: 'timeout' }]);
        expect(await rest).toEqual([{ key: 'peers', ok: true, value: 'p' }]);
        expect(findUnavailableViewFailure(await entry, isBackendUnavailableError)).toMatchObject({ key: 'thesis', reason: 'timeout' });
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

describe('logica de la ficha extraida: splitViewReads / entrySettledFor / ENTRY_WORKSPACE', () => {
    const views = ['thesis', 'financials', 'valuation', 'changes'] as const;

    it('cada pestana con entrada usa SU clave (y no otra): solo esa lectura bloquea', async () => {
        for (const view of views) {
            const others = views.filter((v) => v !== view);
            const tasks = [view, ...others, 'peers'].map((key) => ({ key, promise: Promise.resolve(key) }));
            const s = splitViewReads(view, tasks);
            expect(s.entryKey).toBe(view);
            expect((await s.entry).map((e) => e.key)).toEqual([view]);
            expect((await s.rest).map((e) => e.key)).toEqual([...others, 'peers']);
        }
    });

    it('ENTRY_WORKSPACE: cada pestana con entrada apunta a su propio workspace; overview no figura', () => {
        expect(ENTRY_WORKSPACE).toEqual({ thesis: 'thesis', financials: 'financials', valuation: 'valuation', changes: 'changes' });
        expect(ENTRY_WORKSPACE.overview).toBeUndefined();
    });

    it('overview no tiene entrada: entryKey undefined, entry vacio, todo en rest', async () => {
        const s = splitViewReads('overview', [{ key: 'peers', promise: Promise.resolve(1) }]);
        expect(s.entryKey).toBeUndefined();
        expect(await s.entry).toEqual([]);
        expect((await s.rest).map((e) => e.key)).toEqual(['peers']);
    });

    it('entrySettledFor solo deja la lectura de entrada de ESA pestana; overview deja vacio', () => {
        const settled = [
            { key: 'valuation', ok: false as const, reason: 'x', error: down() },
            { key: 'peers', ok: false as const, reason: 'y', error: down() },
            { key: 'thesis', ok: true as const, value: 1 },
        ];
        expect(entrySettledFor('valuation', settled).map((e) => e.key)).toEqual(['valuation']);
        expect(entrySettledFor('thesis', settled).map((e) => e.key)).toEqual(['thesis']);
        expect(entrySettledFor('overview', settled)).toEqual([]);
        // La caida de una no-entrada nunca tumba la pagina:
        expect(findUnavailableViewFailure(entrySettledFor('thesis', settled), isBackendUnavailableError)).toBeNull();
        expect(findUnavailableViewFailure(entrySettledFor('valuation', settled), isBackendUnavailableError)).toMatchObject({ key: 'valuation' });
    });

    it('el presupuesto llega al lado rest a traves de splitViewReads', async () => {
        const s = splitViewReads('valuation', [{ key: 'peers', promise: new Promise<number>(() => {}) }], 300);
        await vi.advanceTimersByTimeAsync(301);
        expect(await s.rest).toEqual([{ key: 'peers', ok: false, reason: 'timeout' }]);
    });
});


it('an outage in document loading stays out of the page-level offline decision', async () => {
    const result = splitViewReads('documents', [{ key: 'documents', promise: Promise.reject(down()) }]);
    expect(result.entryKey).toBeUndefined();
    expect(await result.entry).toEqual([]);
    expect(await result.rest).toEqual([expect.objectContaining({ key: 'documents', ok: false })]);
});
