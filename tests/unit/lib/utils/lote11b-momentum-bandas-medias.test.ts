// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ sector: vi.fn() }));
vi.mock('@/lib/actions/sectorData.actions', () => ({ getSectorAverages: mocks.sector }));

import { calculateAdvancedStockScore } from '@/lib/utils/advancedStockScoring';

beforeEach(() => mocks.sector.mockReset().mockResolvedValue(null));

/** 260 velas: bases de 3M/6M/12M = 100 (indices 197/134/8), ultimo = `ultimo`,
 *  pico opcional para controlar la proximidad al maximo de 52 semanas. */
function velas(ultimo: number, pico?: number) {
    const base = Date.UTC(2025, 0, 1) / 1000;
    const prices = Array.from({ length: 260 }, () => 100);
    if (pico !== undefined) prices[50] = pico;
    prices[259] = ultimo;
    return { prices, dates: Array.from({ length: 260 }, (_, i) => base + i * 86_400) };
}

const momentum = async (ultimo: number, pico?: number) =>
    (await calculateAdvancedStockScore(
        { metrics: {}, profile: { finnhubIndustry: 'Technology' }, quote: {} },
        velas(ultimo, pico),
    )).categoryScores.momentum;

describe('lote 11.5: bandas medias de momentum (mutantes de umbral)', () => {
    it('retorno 12%: 3M>10 (20), 6M>10 (15), 12M>0 (10), 52W 100% (20) = 65', async () => {
        expect(await momentum(112)).toBe(65);
    });
    it('retorno 6%: 3M>5 (15), 6M>0 (10), 12M>0 (10), 52W 100% (20) = 55', async () => {
        expect(await momentum(106)).toBe(55);
    });
    it('retorno 0% con pico 120: minimos (5+5+5), 52W 83% (>80, 10) = 25', async () => {
        expect(await momentum(100, 120)).toBe(25);
    });
    it('retorno 10% con pico 120: 3M>5 (15), 6M>0 (10), 12M>0 (10), 52W 91,7% (>90, 15) = 50', async () => {
        expect(await momentum(110, 120)).toBe(50);
    });
    it('12M 32% y 6M 12% y 3M 5%: 20+15+10, 52W 100% (20) = 65', async () => {
        // Base 12M mas baja para separar el tramo >30 del resto.
        const base = Date.UTC(2025, 0, 1) / 1000;
        const prices = Array.from({ length: 260 }, () => 100);
        prices[8] = 83; // 12M: (108-83)/83 = 30,1% -> 20
        prices[134] = 96.4; // 6M: (108-96,4)/96,4 = 12% -> 15
        prices[197] = 102.9; // 3M: (108-102,9)/102,9 = 5% -> 10
        prices[259] = 108;
        const series = { prices, dates: Array.from({ length: 260 }, (_, i) => base + i * 86_400) };
        const r = await calculateAdvancedStockScore(
            { metrics: {}, profile: { finnhubIndustry: 'Technology' }, quote: {} }, series,
        );
        expect(r.categoryScores.momentum).toBe(65);
    });
    it('12M 20% cae en el tramo (15,30]: 3M 0 (5), 6M 0 (5), 12M (15), 52W 100% (20) = 45 (mata mutante del borde >15)', async () => {
        const base = Date.UTC(2025, 0, 1) / 1000;
        const prices = Array.from({ length: 260 }, () => 100);
        for (let i = 134; i < 260; i++) prices[i] = 120; // 3M y 6M planos en 120, 12M base 100 -> 20%
        const series = { prices, dates: Array.from({ length: 260 }, (_, i) => base + i * 86_400) };
        const r = await calculateAdvancedStockScore(
            { metrics: {}, profile: { finnhubIndustry: 'Technology' }, quote: {} }, series,
        );
        expect(r.categoryScores.momentum).toBe(45);
    });
    it('12M negativo, 6M 25%, 3M negativo: 5+20+5, 52W 100% (20) = 50', async () => {
        const base = Date.UTC(2025, 0, 1) / 1000;
        const prices = Array.from({ length: 260 }, () => 100);
        prices[8] = 130; // 12M negativo -> 5
        prices[134] = 100; // 6M 25% -> 20
        prices[197] = 130; // 3M negativo -> 5
        prices[259] = 125;
        const series = { prices, dates: Array.from({ length: 260 }, (_, i) => base + i * 86_400) };
        const r = await calculateAdvancedStockScore(
            { metrics: {}, profile: { finnhubIndustry: 'Technology' }, quote: {} }, series,
        );
        expect(r.categoryScores.momentum).toBe(50);
    });
});
