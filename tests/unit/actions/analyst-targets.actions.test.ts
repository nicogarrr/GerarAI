import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, getResearchCompanyBasics, quoteSymbolFor } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    getResearchCompanyBasics: vi.fn(),
    quoteSymbolFor: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getResearchCompanyBasics }));
vi.mock('@/lib/market/quote-symbol', () => ({ quoteSymbolFor }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));

import {
    ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS,
    ANALYST_TARGETS_REQUEST_TIMEOUT_MS,
} from '@/lib/market/analyst-targets-budget';
import {
    getListingAnalystTargets,
    getListingAnalystTargetsBatch,
} from '@/lib/actions/analyst-targets.actions';

beforeEach(() => { vi.clearAllMocks(); });

describe('getListingAnalystTargets', () => {
    it('ticker vacío -> null sin llamar', async () => {
        expect(await getListingAnalystTargets('   ')).toBeNull();
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('quoteSymbol null explícito -> no se consulta nada (ticker desnudo = otro emisor)', async () => {
        expect(await getListingAnalystTargets('ALM.MC', null)).toBeNull();
        expect(getResearchCompanyBasics).not.toHaveBeenCalled();
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('omitido -> resuelve el listado via master; sin correspondencia -> null', async () => {
        getResearchCompanyBasics.mockResolvedValue(null);
        quoteSymbolFor.mockReturnValue(null);
        expect(await getListingAnalystTargets('ALM.MC')).toBeNull();
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('consenso ok: media > 0, divisa declarada en mayúsculas, firmas = filas', async () => {
        researchRequest.mockResolvedValue({
            status: 'available', source: 'Yahoo Finance', fetched_at: 1777000000,
            currency: 'usd', consensus: { mean: 185.5 }, rows: [{}, {}, {}], note: null,
        });
        const result = await getListingAnalystTargets('AAPL', 'AAPL');
        expect(result).toMatchObject({ status: 'available', mean: 185.5, currency: 'USD', firms: 3, fetchedAt: 1777000000 });
        expect(String(researchRequest.mock.calls[0][0])).toContain('/api/companies/AAPL/analyst-targets');
    });

    it('media 0, negativa o NaN -> null (un consenso inválido no es una cifra)', async () => {
        for (const mean of [0, -5, Number.NaN]) {
            researchRequest.mockResolvedValue({ status: 'available', consensus: { mean }, rows: [] });
            expect((await getListingAnalystTargets('AAPL', 'AAPL'))!.mean).toBeNull();
        }
    });

    it('defaults honestos: status/fuente cuando el backend no los trae; divisa vacía -> null', async () => {
        researchRequest.mockResolvedValue({ consensus: null, currency: '  ' });
        const result = await getListingAnalystTargets('AAPL', 'AAPL');
        expect(result).toMatchObject({ status: 'unavailable', mean: null, currency: null, firms: 0, source: expect.stringContaining('no oficial') });
    });

    it('backend caído -> null (la celda muestra su estado, nunca cifras inventadas)', async () => {
        researchRequest.mockRejectedValue(new Error('503'));
        expect(await getListingAnalystTargets('AAPL', 'AAPL')).toBeNull();
    });

    it('tope propio sin reintento: el lote no puede tardar más que el aborto del cliente (8 s)', async () => {
        // Con reintento tras timeout la lectura llegaba a ~15 s en servidor
        // y el cliente abortaba el lote a los 8 s: todas las filas a N/D.
        expect(ANALYST_TARGETS_REQUEST_TIMEOUT_MS).toBeLessThan(8_000);
        expect(ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS).toBeLessThan(8_000);
        researchRequest.mockResolvedValue({ status: 'available', consensus: { mean: 10 }, rows: [] });
        await getListingAnalystTargets('AAPL', 'AAPL');
        expect(researchRequest).toHaveBeenCalledWith(
            '/api/companies/AAPL/analyst-targets',
            { timeoutMs: ANALYST_TARGETS_REQUEST_TIMEOUT_MS, retryOnTimeout: false },
        );
    });
});

describe('getListingAnalystTargets presupuesto total', () => {
    it('basics lentos descuentan del presupuesto: sin margen no se lanza la lectura', async () => {
        let now = 1_000_000;
        const clock = vi.spyOn(Date, 'now').mockImplementation(() => now);
        try {
            getResearchCompanyBasics.mockImplementation(async () => {
                now += ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS - 300;
                return { ticker: 'AAPL' };
            });
            quoteSymbolFor.mockReturnValue('AAPL');
            const result = await getListingAnalystTargets('AAPL');
            expect(result).toMatchObject({ status: 'unavailable', mean: null, noteCode: 'fetch_failed' });
            expect(researchRequest).not.toHaveBeenCalled();
        } finally {
            clock.mockRestore();
        }
    });
});

describe('getListingAnalystTargetsBatch', () => {
    afterEach(() => { vi.useRealTimers(); });

    it('una fila colgada no retiene el consenso de las demás', async () => {
        vi.useFakeTimers();
        researchRequest.mockImplementation((path: string) => path.includes('SLOW')
            ? new Promise(() => {})
            : Promise.resolve({ status: 'available', currency: 'USD', consensus: { mean: 185.5 }, rows: [{}] }));
        const pending = getListingAnalystTargetsBatch([
            { symbol: 'AAPL', quoteSymbol: 'AAPL' },
            { symbol: 'SLOW', quoteSymbol: 'SLOW' },
        ]);
        await vi.advanceTimersByTimeAsync(ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS);
        const out = await pending;
        expect(out['AAPL:AAPL']).toMatchObject({ status: 'available', mean: 185.5 });
        // La lenta resuelve «no disponible» por fallo de lectura, no «sin objetivos».
        expect(out['SLOW:SLOW']).toMatchObject({ status: 'unavailable', mean: null, noteCode: 'fetch_failed' });
    });
});
