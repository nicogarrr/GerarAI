import { beforeEach, describe, expect, it, vi } from 'vitest';

const { requireAuthenticatedUser, getCandles } = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getCandles: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/actions/finnhub.actions', () => ({ getCandles }));

import { runWalkForwardBacktest } from '@/lib/actions/propicks-backtest.actions';

/** Replica los cortes del módulo (fines de mes UTC) para construir velas que los cubran. */
function cutoffsFor(months: number): Date[] {
    const now = new Date();
    const baseY = now.getUTCFullYear();
    const baseM = now.getUTCMonth();
    const cutoffs: Date[] = [];
    for (let i = 0; i <= months; i++) {
        cutoffs.push(new Date(Date.UTC(baseY, baseM - (months - i), 0, 23, 59, 59)));
    }
    return cutoffs;
}

/** Serie diaria artificial: path(i) da el cierre del día i entre from y to. */
function series(fromSec: number, toSec: number, path: (dayIndex: number, total: number) => number) {
    const t: number[] = [];
    const c: number[] = [];
    const total = Math.floor((toSec - fromSec) / 86400) + 1;
    for (let sec = fromSec, i = 0; sec <= toSec; sec += 86400, i++) {
        t.push(sec);
        c.push(path(i, total));
    }
    return { s: 'ok', t, c };
}

/** Monta getCandles: AAPL sube siempre; el resto plano; SPY plano. Extra: overrides por símbolo. */
function seedCandles(months: number, overrides: Record<string, (i: number, total: number) => number> = {}) {
    const cuts = cutoffsFor(months);
    const from = Math.floor(cuts[0].getTime() / 1000) - 420 * 86400;
    const to = Math.floor(cuts[months].getTime() / 1000) + 86400;
    const total = Math.floor((to - from) / 86400) + 1;
    getCandles.mockImplementation(async (symbol: string) => {
        const path = overrides[symbol] ?? (symbol === 'AAPL' ? (i: number) => 100 + i * 0.1 : () => 100);
        return series(from, to, path);
    });
    return { cuts, from, to, total };
}

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
});

describe('runWalkForwardBacktest', () => {
    it('exige sesión y nunca lanza: devuelve { error }', async () => {
        requireAuthenticatedUser.mockRejectedValue(new Error('No autenticado'));
        expect(await runWalkForwardBacktest()).toEqual({ error: 'No autenticado' });
        expect(getCandles).not.toHaveBeenCalled();
    });

    it('sin datos de mercado -> error honesto', async () => {
        getCandles.mockResolvedValue(null);
        expect(await runWalkForwardBacktest({ months: 1 })).toEqual({
            error: 'No hay datos de mercado suficientes para el backtest walk-forward',
        });
    });

    it('selecciona el símbolo con mejor momentum y cobra costes de rotación', async () => {
        seedCandles(1);
        const result = await runWalkForwardBacktest({ months: 1, topN: 1 });
        expect(result).not.toHaveProperty('error');
        if ('error' in result || 'timeout' in result) return;
        expect(result.months).toBe(1);
        const mes = result.tablaMensual[0];
        expect(mes.picks).toEqual(['AAPL']);
        expect(mes.turnover).toBe(100); // primer mes: cartera entera nueva
        expect(mes.retBruto).toBeGreaterThan(0);
        // coste = 2 patas x 15pb con rotación total
        expect(mes.retNeto).toBeCloseTo(mes.retBruto - 0.3, 2);
        expect(mes.spy).toBe(0); // SPY plano
        expect(result.maxDD).toBeLessThanOrEqual(0);
        expect(result.snapshots).toHaveLength(1);
        expect(result.snapshots[0].symbols).toEqual(['AAPL']);
        // Base declarada: USD sin FX, coste modelado y SPY sin costes;
        // el bruto nunca se presenta como neto ni en euros.
        expect(result.basis).toEqual({
            currency: 'USD', fxApplied: false, costBpsPerLeg: 15,
            benchmarkCostBps: 0, dividendsIncluded: false, taxesIncluded: false,
            coverage: { monthsCompared: 1, monthsOmitted: 0, picksPriced: 1, picksTotal: 1 },
        });
    });

    it('RM-02: no reutiliza el cierre de entrada como salida si SPY dejó de cotizar', async () => {
        const { cuts, from, to } = seedCandles(1);
        getCandles.mockImplementation(async (symbol: string) =>
            series(from, symbol === 'SPY' ? cuts[0].getTime() / 1000 : to, () => 100));
        const result = await runWalkForwardBacktest({ months: 1, topN: 1 });
        if ('error' in result || 'timeout' in result) throw new Error('se puede medir el modelo');
        expect(result.tablaMensual[0].spy).toBeNull();
        expect(result.spy).toBeNull();
        expect(result.partialComparison).toBeUndefined();
        expect(result.basis.coverage).toEqual({ monthsCompared: 0, monthsOmitted: 1, picksPriced: 1, picksTotal: 1 });
    });

    it('RM-02: compara solo meses emparejados, sin saltar de un cierre al siguiente tras una laguna', async () => {
        const { cuts, from } = seedCandles(4);
        const t = cuts.map((cut) => cut.getTime() / 1000);
        getCandles.mockImplementation(async (symbol: string) => {
            if (symbol === 'SPY') {
                return { s: 'ok', t: [t[0], t[1], t[3], t[4]], c: [100, 101, 200, 220] };
            }
            if (symbol !== 'AAPL') return null;
            const history = series(from, t[0] - 86400, () => 100);
            return { s: 'ok', t: [...history.t, ...t], c: [...history.c, 100, 110, 220, 220, 198] };
        });
        const result = await runWalkForwardBacktest({ months: 4, topN: 1 });
        if ('error' in result || 'timeout' in result) throw new Error('se puede medir el modelo');
        expect(result.tablaMensual.map((r) => r.spy)).toEqual([1, null, null, 10]);
        expect(result.tablaMensual[3].through).toBe(cuts[4].toISOString());
        expect(result.retornoNeto).toBe(97.46);
        expect(result.spy).toBeNull();
        expect(result.partialComparison).toEqual({ net: -1.27, spy: 11.1 });
        expect(result.basis.coverage).toEqual({ monthsCompared: 2, monthsOmitted: 2, picksPriced: 4, picksTotal: 4 });
    });

    it('RM-02: una salida de un pick ausente no se rellena con el cierre anterior ni se reparte su peso', async () => {
        const { cuts, from, to } = seedCandles(2);
        getCandles.mockImplementation(async (symbol: string) => {
            if (!['SPY', 'AAPL', 'MSFT'].includes(symbol)) return null;
            return series(from, symbol === 'MSFT' ? cuts[1].getTime() / 1000 : to, () => 100);
        });
        const result = await runWalkForwardBacktest({ months: 2, topN: 2 });
        if ('error' in result || 'timeout' in result) throw new Error('el primer mes es completo');
        expect(result.months).toBe(1);
        expect(result.basis.coverage).toEqual({ monthsCompared: 1, monthsOmitted: 1, picksPriced: 3, picksTotal: 4 });
        expect(result.partialComparison).toEqual({ net: -0.3, spy: 0 });
    });

    it('admite exactamente 253 cierres y conserva un cero real con días festivos', async () => {
        const [start, end] = cutoffsFor(1).map((cut) => cut.getTime() / 1000);
        getCandles.mockImplementation(async (symbol: string) => {
            if (!['SPY', 'AAPL'].includes(symbol)) return null;
            const before = series(start - 255 * 86400, start - 3 * 86400, () => 100);
            return { s: 'ok', t: [...before.t, end - 3 * 86400], c: [...before.c, 100] };
        });
        const result = await runWalkForwardBacktest({ months: 1, topN: 1 });
        if ('error' in result || 'timeout' in result) throw new Error('hay suficientes cierres');
        expect(result.tablaMensual[0].spy).toBe(0);
        expect(result.spy).toBe(0);
    });

    it.each([
        { age: 7, spyLag: 0, expected: 10 },
        { age: 1, spyLag: 1, expected: null },
    ])('RM-02: compara por sesión UTC (antigüedad $age, desfase SPY $spyLag días)', async ({ age, spyLag, expected }) => {
        const [start, end] = cutoffsFor(1).map((cut) => cut.getTime() / 1000);
        getCandles.mockImplementation(async (symbol: string) => {
            if (symbol === 'SPY') return {
                s: 'ok', t: [start - 3600, end - (age + spyLag) * 86400 - 3600], c: [100, 110],
            };
            if (symbol !== 'AAPL') return null;
            const before = series(start - 252 * 86400, start, () => 100);
            return { s: 'ok', t: [...before.t, end - age * 86400], c: [...before.c, 110] };
        });
        const result = await runWalkForwardBacktest({ months: 1, topN: 1 });
        if ('error' in result || 'timeout' in result) throw new Error('hay suficientes cierres');
        expect(result.tablaMensual[0].spy).toBe(expected);
        expect(result.spy).toBe(expected);
    });

    it('RM-02: ocho días sin cierre dejan de contar aunque falte la misma semana en todas las series', async () => {
        const { cuts, from } = seedCandles(1);
        getCandles.mockResolvedValue(series(from, cuts[1].getTime() / 1000 - 8 * 86400, () => 100));
        expect(await runWalkForwardBacktest({ months: 1 })).toHaveProperty('error');
    });

    it('PROHIBIDO mirar el futuro: una subida entre cortes no influye en la selección', async () => {
        seedCandles(1, {
            // NVDA plano hasta después del corte de selección, luego x10:
            // si la selección usara datos futuros, NVDA sería el pick.
            NVDA: (i, total) => (i < total - 10 ? 100 : 1000),
        });
        const result = await runWalkForwardBacktest({ months: 1, topN: 1 });
        if ('error' in result || 'timeout' in result) throw new Error('no debería fallar');
        expect(result.tablaMensual[0].picks).toEqual(['AAPL']);
    });

    it('meses y topN se acotan (0 -> 1, 5000 -> 36; topN 0 -> 1)', async () => {
        seedCandles(36);
        const clamped = await runWalkForwardBacktest({ months: 5000, topN: 0 });
        if ('error' in clamped || 'timeout' in clamped) throw new Error('no debería fallar');
        expect(clamped.months).toBe(36);
        expect(clamped.tablaMensual.every((m) => m.picks.length === 1)).toBe(true);
    });

    it('rotación 0 % cuando los picks no cambian entre meses', async () => {
        seedCandles(2);
        const result = await runWalkForwardBacktest({ months: 2, topN: 1 });
        if ('error' in result || 'timeout' in result) throw new Error('no debería fallar');
        expect(result.tablaMensual[0].turnover).toBe(100);
        expect(result.tablaMensual[1].turnover).toBe(0);
        // sin rotación, neto = bruto
        expect(result.tablaMensual[1].retNeto).toBeCloseTo(result.tablaMensual[1].retBruto, 2);
    });

    it('un símbolo sin 253 sesiones antes del corte no es elegible', async () => {
        const { to, total } = seedCandles(1);
        // MSFT: solo 100 velas al final (IPO reciente): aunque sube, no puede ser pick.
        getCandles.mockImplementation(async (symbol: string) => {
            if (symbol === 'MSFT') {
                const t: number[] = [];
                const c: number[] = [];
                for (let i = 0; i < 100; i++) {
                    t.push(to - (99 - i) * 86400);
                    c.push(100 + i); // sube mucho
                }
                return { s: 'ok', t, c };
            }
            if (symbol === 'AAPL') return series(to - (total - 1) * 86400, to, (i) => 100 + i * 0.1);
            return series(to - (total - 1) * 86400, to, () => 100);
        });
        const result = await runWalkForwardBacktest({ months: 1, topN: 2 });
        if ('error' in result || 'timeout' in result) throw new Error('no debería fallar');
        expect(result.tablaMensual[0].picks).not.toContain('MSFT');
    });

    it('velas con s distinto de "ok" se ignoran', async () => {
        seedCandles(1);
        getCandles.mockImplementation(async (symbol: string) => {
            if (symbol === 'AAPL') return { s: 'no_data', t: [], c: [] };
            return null;
        });
        expect(await runWalkForwardBacktest({ months: 1 })).toEqual({
            error: 'No hay datos de mercado suficientes para el backtest walk-forward',
        });
    });

    it('limita la descarga a 45 s, no abre más lotes y admite un reintento', async () => {
        vi.useFakeTimers();
        try {
            let release!: (value: null) => void;
            const held = new Promise<null>((resolve) => { release = resolve; });
            getCandles.mockReturnValue(held);
            const pending = runWalkForwardBacktest({ months: 1 });
            await vi.advanceTimersByTimeAsync(44_999);
            expect(getCandles).toHaveBeenCalledTimes(8);
            await vi.advanceTimersByTimeAsync(1);
            await expect(pending).resolves.toEqual({ timeout: 'price_prefetch' });
            release(null);
            await vi.advanceTimersByTimeAsync(0);
            expect(getCandles).toHaveBeenCalledTimes(8);
            seedCandles(1);
            await expect(runWalkForwardBacktest({ months: 1 })).resolves.toMatchObject({ months: 1 });
        } finally {
            vi.useRealTimers();
        }
    });
});
