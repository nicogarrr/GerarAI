import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser, invalidate } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    invalidate: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch: (_k: string, fetcher: () => Promise<unknown>) => fetcher() }));
vi.mock('@/lib/cache/requestCache', () => ({ requestCache: { invalidate } }));

import { AppError } from '@/lib/types/errors';
import {
    addTransaction,
    updateTransaction,
    deleteTransaction,
    deleteHolding,
    getPortfolioTransactions,
    getPortfolioTransactionPage,
    getPortfolioSummary,
    getPortfolioScores,
    quickAddPosition,
    refreshPortfolioHoldings,
    updateAllPortfolioPrices,
    importFromIBKR,
    importIBKRXml,
    importIBKRCsv,
    getPortfolioTearsheet,
    getPortfolioTearsheetStrict,
    getPortfolioForecast,
    getPortfolioDividendProjection,
    getPortfolioMoves,
    getPortfolioDataQuality,
    syncPortfolioDividends,
    getCompanyHolding,
    getPortfolioFxContext,
} from '@/lib/actions/portfolio.actions';

const position = (over: object = {}) => ({
    ticker: 'AAPL', quantity: 10, average_cost: 100,
    market_price: 150, market_value: 1500, unrealized_pnl: 500,
    valuation_hold: null,
    currency: 'USD', native_currency: 'USD', base_currency: 'EUR',
    realized_pnl: 0, cost_basis: 1000, as_of: '2026-10-27',
    market_value_native: 1500, market_value_base: 1350,
    cost_basis_native: 1000, unrealized_pnl_native: 500,
    cost_basis_base: 900, unrealized_pnl_base: 450, realized_pnl_base: 0, fx_rate: 0.9,
    first_buy_date: '2025-01-01', holding_days: 300, fiscal_bucket: 'corto_plazo',
    ...over,
});

const backendSummary = (over: object = {}) => ({
    total_value: 3350, equity_value: 1350, cash: { EUR: 2000 },
    status: 'ok', base_currency: 'EUR', missing_fx: [], ...over,
});

const seedSummary = (positions: object[], summary: object = {}) => {
    researchRequest.mockImplementation(async (path: string) => {
        if (path === '/api/portfolio/positions?page=1&page_size=200') return positions;
        if (path === '/api/portfolio/summary') return backendSummary(summary);
        if (path === '/api/portfolio/data-quality') throw new Error('sin calidad');
        throw new AppError('404', 'RESEARCH_API_ERROR', 404);
    });
};

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
    delete process.env.FINNHUB_API_KEY;
});

describe('aislamiento por usuario', () => {
    it('pedir la cartera de otro -> AuthorizationError antes de cualquier llamada', async () => {
        await expect(getPortfolioSummary('tenant-two')).rejects.toMatchObject({ code: 'AUTHORIZATION_ERROR' });
        expect(researchRequest).not.toHaveBeenCalled();
    });
});

describe('addTransaction / updateTransaction', () => {
    it('valida cantidad, precio y comisiones antes de escribir', async () => {
        await expect(addTransaction('tenant-one', 'AAPL', 'buy', 0, 100, new Date())).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await expect(addTransaction('tenant-one', 'AAPL', 'buy', 1, -5, new Date())).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await expect(addTransaction('tenant-one', 'AAPL', 'buy', 1, 100, new Date(), undefined, 'USD', -1)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        await expect(updateTransaction('tenant-one', '1', 'AAPL', 'buy', 1, 100, new Date(), undefined, 'USD', Number.NaN)).rejects.toMatchObject({ code: 'VALIDATION_ERROR' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('vender más de lo que tienes o mezclar divisas vuelve como resultado en español (no un error que Next oculta en prod)', async () => {
        researchRequest.mockRejectedValueOnce(new AppError('Insufficient shares for sale', 'RESEARCH_API_ERROR', 409));
        const sell = await addTransaction('tenant-one', 'AAPL', 'sell', 50, 100, new Date('2026-10-27T12:00:00Z'));
        expect(sell).toEqual({ success: false, error: expect.stringMatching(/^No puedes vender más acciones de las que tienes/) });
        researchRequest.mockRejectedValueOnce(new AppError('Position cannot mix transaction currencies', 'RESEARCH_API_ERROR', 422));
        const edit = await updateTransaction('tenant-one', '7', 'AAPL', 'buy', 1, 100, new Date('2026-10-27T12:00:00Z'), undefined, 'EUR');
        expect(edit).toEqual({ success: false, error: expect.stringMatching(/otra divisa/) });
        expect(invalidate).not.toHaveBeenCalled();
        researchRequest.mockRejectedValueOnce(new AppError('boom', 'RESEARCH_API_ERROR', 500));
        await expect(addTransaction('tenant-one', 'AAPL', 'buy', 1, 100, new Date())).rejects.toMatchObject({ statusCode: 500 });
    });

    it('escribe con ticker/divisa en mayúsculas, fecha YYYY-MM-DD e invalida las lecturas', async () => {
        researchRequest.mockResolvedValue({});
        const result = await addTransaction('tenant-one', 'aapl', 'buy', 2, 150.5, new Date('2026-10-27T15:00:00Z'), undefined, 'eur', 1.5);
        expect(result).toEqual({ success: true });
        expect(JSON.parse(researchRequest.mock.calls[0][1].body)).toEqual({
            ticker: 'AAPL', action: 'buy', credit_cash: false, quantity: 2, price: 150.5,
            trade_date: '2026-10-27', notes: null, currency: 'EUR', fees: 1.5,
        });
        for (const suffix of ['positions', 'summary', 'transactions', 'scores', 'tearsheet', 'dividends']) {
            expect(invalidate).toHaveBeenCalledWith(`portfolio:tenant-one:${suffix}`);
        }
    });

    it('transmite la clave de reintento sin regenerarla', async () => {
        researchRequest.mockResolvedValue({});
        const key = 'a0c97bb1-b4c9-45d8-a575-cd7d3b9777c2';
        await addTransaction('tenant-one', 'aapl', 'buy', 1, 150, new Date('2026-10-27T12:00:00Z'), undefined, 'EUR', 0, key);
        expect(JSON.parse(researchRequest.mock.calls[0][1].body).idempotency_key).toBe(key);
    });

    it('una venta manual acredita la caja, una compra no', async () => {
        researchRequest.mockResolvedValue({});
        await addTransaction('tenant-one', 'aapl', 'sell', 2, 150, new Date('2026-10-27T12:00:00Z'), undefined, 'eur', 1);
        const body = JSON.parse(researchRequest.mock.calls[0][1].body);
        expect(body).toMatchObject({ ticker: 'AAPL', action: 'sell', credit_cash: true, quantity: 2, price: 150, currency: 'EUR', fees: 1 });
        expect(researchRequest.mock.calls[0][1].method).toBe('POST');
    });

    it.each([['GBp', 'GBp'], [' GBp ', 'GBp'], ['GBP', 'GBP'], ['gbp', 'GBP'], ['GBX', 'GBX'], ['ZAc', 'ZAC'], ['ILa', 'ILA']])('preserva la unidad %s en alta y edición como %s', async (currency, expected) => {
        researchRequest.mockResolvedValue({});
        await addTransaction('tenant-one', 'TEST', 'buy', 1, 425.5, new Date('2026-10-27T00:00:00Z'), undefined, currency);
        expect(JSON.parse(researchRequest.mock.calls[0][1].body).currency).toBe(expected);
        await updateTransaction('tenant-one', '7', 'TEST', 'buy', 1, 425.5, new Date('2026-10-27T00:00:00Z'), undefined, currency);
        expect(JSON.parse(researchRequest.mock.calls[1][1].body).currency).toBe(expected);
    });

    it('update sin comisiones omite fees (el backend conserva la registrada)', async () => {
        researchRequest.mockResolvedValue({});
        await updateTransaction('tenant-one', '7', 'AAPL', 'sell', 1, 160, new Date('2026-10-27T00:00:00Z'));
        expect(JSON.parse(researchRequest.mock.calls[0][1].body)).not.toHaveProperty('fees');
        expect(researchRequest.mock.calls[0][0]).toBe('/api/portfolio/transactions/7');
        expect(researchRequest.mock.calls[0][1].method).toBe('PUT');
    });
});

describe('deleteTransaction / deleteHolding', () => {
    it('borrar una compra que respalda una venta posterior (409) vuelve como resultado en español', async () => {
        researchRequest.mockRejectedValueOnce(new AppError('Insufficient shares for sale', 'RESEARCH_API_ERROR', 409));
        const result = await deleteTransaction('tenant-one', '7');
        expect(result).toEqual({ success: false, error: expect.stringMatching(/^No se puede borrar: una venta posterior/) });
        expect(invalidate).not.toHaveBeenCalled();
    });
    it('borra y reinvalida', async () => {
        researchRequest.mockResolvedValue({});
        await deleteTransaction('tenant-one', '7');
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/transactions/7', { method: 'DELETE' });
        await deleteHolding('tenant-one', 'aapl');
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/holdings/AAPL', { method: 'DELETE' });
        expect(invalidate).toHaveBeenCalledWith('portfolio:tenant-one:positions');
    });
});

describe('lecturas de transacciones', () => {
    const tx = { id: 1, ticker: 'AAPL', action: 'buy', quantity: 1, price: 100, fees: 1, currency: 'USD', trade_date: '2026-01-01', created_at: 'c', updated_at: 'u' };

    it('mapea la lista completa', async () => {
        researchRequest.mockResolvedValue([tx]);
        const [item] = await getPortfolioTransactions('tenant-one');
        expect(item).toMatchObject({ _id: '1', symbol: 'AAPL', type: 'buy', fees: 1, date: '2026-01-01' });
    });

    it('offset inseguro (negativo, decimal, NaN) cae a 0', async () => {
        researchRequest.mockResolvedValue({ items: [], total: 0 });
        for (const offset of [-5, 1.5, Number.NaN]) {
            const page = await getPortfolioTransactionPage('tenant-one', offset);
            expect(page.offset).toBe(0);
            expect(researchRequest).toHaveBeenLastCalledWith('/api/portfolio/transactions/page?limit=50&offset=0', { fast: true });
        }
    });

    it('pasa los filtros de ticker y tipo al backend (que filtra antes de paginar)', async () => {
        researchRequest.mockResolvedValue({ items: [], total: 0 });
        const page = await getPortfolioTransactionPage('tenant-one', 50, { ticker: 'SAN.MC', type: 'sell' });
        expect(researchRequest).toHaveBeenLastCalledWith('/api/portfolio/transactions/page?limit=50&offset=50&ticker=SAN.MC&action=sell', { fast: true });
        expect(page.filters).toEqual({ ticker: 'SAN.MC', type: 'sell' });
    });
});

describe('getPortfolioSummary: dinero y suspensión de valoración', () => {
    it('mapea posiciones, ordena por valor desc y suma la caja por divisa', async () => {
        seedSummary([
            position({ ticker: 'PEQUE', market_value_base: 100 }),
            position({ ticker: 'GRANDE', market_value_base: 5000 }),
        ], { cash: { EUR: 1000, USD: 500 } });
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.holdings.map((h) => h.symbol)).toEqual(['GRANDE', 'PEQUE']);
        expect(summary.cash).toBe(1500);
        expect(summary.totalCost).toBe(1800);
        expect(summary.totalGain).toBe(900);
        expect(summary.totalGainPercent).toBeCloseTo(50, 1);
        expect(summary.quality).toBeNull(); // data-quality caída -> null, no rompe
    });

    it('IAW-06: la G/P estimada por última venta no entra en ningún agregado (cartera mixta)', async () => {
        // Regresión medida por el revisor: 1.000/100 verificada + 1.000/900
        // estimada por última venta daba coste 2.000, G/P 1.000, +50 %,
        // excluidas 0. La estimación vive solo en su fila, con marca.
        seedSummary([
            position({ ticker: 'REAL', market_value_base: 1100, cost_basis_base: 1000, unrealized_pnl_base: 100 }),
            position({ ticker: 'EST', quote_missing: true, pnl_basis: 'last_sell', market_value_base: 1900, cost_basis_base: 1000, unrealized_pnl_base: 900 }),
        ]);
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.holdings.find((h) => h.symbol === 'EST')?.pnlBasis).toBe('last_sell');
        // La fila EST conserva su cifra estimada íntegra.
        expect(summary.holdings.find((h) => h.symbol === 'EST')?.gainPercent).toBeCloseTo(90, 6);
        // El agregado solo ve la posición verificada.
        expect(summary.totalCost).toBe(1000);
        expect(summary.totalGain).toBe(100);
        expect(summary.totalGainPercent).toBeCloseTo(10, 6);
        expect(summary.totalsExcluded).toBe(1);
    });

    it('A3: una posición sin cotización real no entra en coste ni plusvalía totales', async () => {
        seedSummary([
            position(),
            position({ ticker: 'SINCOT', quote_missing: true, unrealized_pnl: null, unrealized_pnl_native: null, unrealized_pnl_base: null }),
        ]);
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.holdings.find((h) => h.symbol === 'SINCOT')?.quoteMissing).toBe(true);
        expect(summary.holdings.find((h) => h.symbol === 'AAPL')?.quoteMissing).toBe(false);
        // Solo AAPL: su coste 900 sin el de SINCOT (que diluía la rentabilidad con una ganancia 0 inventada).
        expect(summary.totalCost).toBe(900);
        expect(summary.totalGain).toBe(450);
    });

    it('valoración en suspensión: motivo propio, nunca un precio rancio', async () => {
        seedSummary([position({ valuation_hold: { reason: 'split sin verificar', effective_date: '2026-10-01', since: null } })]);
        const [h] = (await getPortfolioSummary('tenant-one')).holdings;
        expect(h.currentPrice).toBeNull();
        expect(h.valuationHold).toEqual({ reason: 'split sin verificar', effectiveDate: '2026-10-01' });
        expect(h.fxMissing).toBe(false);
        expect(h.valueMissing).toBe(true);
    });

    it('coste y rendimiento solo con posiciones valoradas: una sin precio no diluye el % (cuadra con /inicio)', async () => {
        seedSummary([
            position({ ticker: 'VALORADA', market_value_base: 1500, cost_basis_base: 1000, unrealized_pnl_base: 500 }),
            position({ ticker: 'SINPRECIO', market_value_base: null, cost_basis_base: 1000, unrealized_pnl_base: null }),
            position({ ticker: 'SUSPENDIDA', cost_basis_base: 700, unrealized_pnl_base: null, valuation_hold: { reason: 'split', effective_date: null, since: null } }),
        ]);
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.totalCost).toBe(1000);
        expect(summary.totalGain).toBe(500);
        expect(summary.totalGainPercent).toBeCloseTo(50, 6);
        expect(summary.totalsExcluded).toBe(2);
    });

    it('un coste IBKR pendiente de revisión no entra en coste/rendimiento', async () => {
        seedSummary([
            position({ ticker: 'LIMPIA', market_value_base: 1500, cost_basis_base: 1000, unrealized_pnl_base: 500 }),
            position({ ticker: 'REVISAR', market_value_base: 900, cost_basis_base: 3000, unrealized_pnl_base: -2100, cost_reconciliation: { status: 'currency_unverified', message: 'Divisa del coste sin verificar' } }),
        ]);
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.totalCost).toBe(1000);
        expect(summary.totalGainPercent).toBeCloseTo(50, 6);
        expect(summary.totalsExcluded).toBe(1);
    });

    it('bases nulas -> null propagado (nunca 0): coste/valor/G/P/% y totales null', async () => {
        seedSummary([position({
            average_cost: null, market_value_base: null, cost_basis_base: null, unrealized_pnl_base: null,
        })]);
        const summary = await getPortfolioSummary('tenant-one');
        const [h] = summary.holdings;
        expect(h.fxMissing).toBe(true);
        expect(h.valueMissing).toBe(true);
        expect(h.avgPrice).toBeNull();
        expect(h.value).toBeNull();
        expect(h.cost).toBeNull();
        expect(h.gain).toBeNull();
        expect(h.gainPercent).toBeNull();
        // Sin ninguna posición valorada no hay totales que pintar: null, no 0.
        expect(summary.totalCost).toBeNull();
        expect(summary.totalGain).toBeNull();
        expect(summary.totalGainPercent).toBeNull();
    });

    it('distingue un valor convertido válido sin coste de un valor pendiente de FX', async () => {
        seedSummary([
            position({ ticker: 'SINCOSTE', market_value_base: 1350, cost_basis_base: null, unrealized_pnl_base: null }),
            position({ ticker: 'SINCAMBIO', market_value_base: null, cost_basis_base: null }),
            position({ ticker: 'SINPRECIO', market_value_base: null, market_value_native: null, quote_missing: true }),
            position({ ticker: 'MISMAUNIDAD', market_value_base: null, native_currency: 'GBp', base_currency: 'GBP' }),
        ]);
        const holdings = (await getPortfolioSummary('tenant-one')).holdings;
        expect(holdings.find((h) => h.symbol === 'SINCOSTE')).toMatchObject({ value: 1350, fxMissing: false, valueMissing: false, cost: null, gainPercent: null });
        expect(holdings.find((h) => h.symbol === 'SINCAMBIO')).toMatchObject({ value: null, fxMissing: true, valueMissing: true });
        expect(holdings.find((h) => h.symbol === 'SINPRECIO')).toMatchObject({ value: null, fxMissing: false, valueMissing: true });
        expect(holdings.find((h) => h.symbol === 'MISMAUNIDAD')).toMatchObject({ value: null, fxMissing: false, valueMissing: true });
    });

    it('una posición sin valor ordena al final, no como si valiera 0', async () => {
        seedSummary([
            position({ ticker: 'SINVALOR', market_value_base: null, cost_basis_base: null, unrealized_pnl_base: null }),
            position({ ticker: 'CONVALOR', market_value_base: 10 }),
        ]);
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.holdings.map((h) => h.symbol)).toEqual(['CONVALOR', 'SINVALOR']);
    });
});

describe('getPortfolioScores: null es ausencia, no un cero', () => {
    it('sin posiciones -> todos null', async () => {
        seedSummary([]);
        expect(await getPortfolioScores('tenant-one')).toEqual({
            quality: null, growth: null, value: null, dividend: null, cagr3y: null,
        });
    });

    it('sin métricas cualificadas -> scores null (un fallo del backend no es "tu cartera vale 0/100")', async () => {
        seedSummary([position()]);
        const scores = await getPortfolioScores('tenant-one');
        expect(scores.quality).toBeNull();
        expect(scores.growth).toBeNull();
        expect(scores.value).toBeNull();
        expect(scores.dividend).toBeNull();
    });

    it('dividendo: banda 0-6 % con cobertura; endpoint caído -> null', async () => {
        seedSummary([position()]);
        researchRequest.mockImplementation(async (path: string) => {
            if (path === '/api/portfolio/positions?page=1&page_size=200') return [position()];
            if (path === '/api/portfolio/summary') return backendSummary();
            if (path === '/api/portfolio/data-quality') throw new Error('x');
            if (path === '/api/portfolio/snapshots?page=1&page_size=200') return [];
            if (path === '/api/portfolio/tearsheet') return { status: 'ok', metrics: null, exposure: null };
            if (path === '/api/portfolio/dividends') return { portfolio_yield: 0.03, coverage: { positions_with_dividend_data: 2 } };
            throw new AppError('404', 'RESEARCH_API_ERROR', 404);
        });
        expect((await getPortfolioScores('tenant-one')).dividend).toBe(50);
        researchRequest.mockImplementation(async (path: string) => {
            if (path === '/api/portfolio/positions?page=1&page_size=200') return [position()];
            if (path === '/api/portfolio/summary') return backendSummary();
            if (path === '/api/portfolio/data-quality') throw new Error('x');
            if (path === '/api/portfolio/dividends') throw new Error('caído');
            return [];
        });
        expect((await getPortfolioScores('tenant-one')).dividend).toBeNull();
    });

    it('dividendo: cobertura parcial por valor no puntúa como cartera completa', async () => {
        seedSummary([position()]);
        researchRequest.mockImplementation(async (path: string) => {
            if (path === '/api/portfolio/positions?page=1&page_size=200') return [position()];
            if (path === '/api/portfolio/summary') return backendSummary();
            if (path === '/api/portfolio/data-quality') throw new Error('x');
            if (path === '/api/portfolio/snapshots?page=1&page_size=200') return [];
            if (path === '/api/portfolio/tearsheet') return { status: 'ok', metrics: null, exposure: null };
            // Yield de las cubiertas 6 % pero solo la mitad del valor tiene
            // datos: el score es el límite inferior del libro (3 % -> 50),
            // nunca 100 como si la cobertura fuera total.
            if (path === '/api/portfolio/dividends') return { portfolio_yield: 0.06, coverage: { positions_with_dividend_data: 1, covered_value_fraction: 0.5 } };
            throw new AppError('404', 'RESEARCH_API_ERROR', 404);
        });
        expect((await getPortfolioScores('tenant-one')).dividend).toBe(50);
    });

    it('bandas históricas: con 2 observaciones son provisionales encogidas; con 30, firmes', async () => {
        // Serie verificada de n retornos diarios del 1 %: base + n fotos.
        const seedHistory = (returns: number) => {
            const snapshots = Array.from({ length: returns + 1 }, (_, i) => ({
                snapshot_date: new Date(Date.UTC(2026, 0, 1 + i)).toISOString().slice(0, 10),
                base_currency: 'EUR',
                pricing_coverage: 1,
                total_value_base: 1000 * 1.01 ** i,
                net_external_flow_base: 0,
                daily_return: i === 0 ? null : 0.01,
                cumulative_twr: i === 0 ? null : 1.01 ** i - 1,
            }));
            researchRequest.mockImplementation(async (path: string) => {
                if (path === '/api/portfolio/positions?page=1&page_size=200') return [position()];
                if (path === '/api/portfolio/summary') return backendSummary();
                if (path === '/api/portfolio/data-quality') throw new Error('x');
                if (path === '/api/portfolio/snapshots?page=1&page_size=200') return snapshots;
                if (path === '/api/portfolio/tearsheet') return {
                    status: 'ok',
                    metrics: {
                        n_observations: returns,
                        cumulative_return: 1.01 ** returns - 1,
                        sharpe: 1, win_rate: 0.6, max_drawdown: -0.05,
                    },
                    trace: { method: 'test', n_snapshots: returns + 1, n_returns: returns },
                    exposure: null,
                };
                if (path === '/api/portfolio/dividends') throw new Error('sin dividendos');
                throw new AppError('404', 'RESEARCH_API_ERROR', 404);
            });
        };

        seedHistory(2);
        const short = await getPortfolioScores('tenant-one');
        // Derivadas de las métricas reales pero provisionales y encogidas
        // hacia 50 (2/30): no se venden como banda firme ni se ocultan
        // dejando la pestaña Factores casi vacía. El retorno acumulado
        // del historial disponible es un hecho y se conserva.
        expect(short.provisionalFactors).toBe(true);
        expect(short.quality).not.toBeNull();
        expect(Math.abs((short.quality as number) - 50)).toBeLessThanOrEqual(3);
        expect(short.growth).not.toBeNull();
        expect(short.value).not.toBeNull();
        expect(short.cagr3y).toBeCloseTo(2.01, 2);
        expect(short.historyObservations).toBe(2);
        expect(short.historySnapshots).toBe(3);

        seedHistory(30);
        const enough = await getPortfolioScores('tenant-one');
        expect(enough.provisionalFactors).toBe(false);
        expect(enough.quality).not.toBeNull();
        expect(enough.growth).not.toBeNull();
        expect(enough.value).not.toBeNull();
        expect(enough.historyObservations).toBe(30);
        expect(enough.historySnapshots).toBe(31);
    });
});

describe('pesos de cartera', () => {
    it('no exporta getPortfolioWithWeights: su denominador incluía la caja y los pesos no sumaban 100 %', async () => {
        const mod = await import('@/lib/actions/portfolio.actions');
        expect('getPortfolioWithWeights' in mod).toBe(false);
    });
});

describe('quickAddPosition', () => {
    it('quickAddPosition es una compra hoy', async () => {
        researchRequest.mockResolvedValue({});
        expect(await quickAddPosition('tenant-one', 'AAPL', 2, 100)).toEqual({ success: true });
        expect(JSON.parse(researchRequest.mock.calls[0][1].body).action).toBe('buy');
    });

});

describe('refreshPortfolioHoldings: declara lo que SE ESCRIBIÓ', () => {
    const close = Date.parse('2026-10-28T20:00:00Z') / 1000;
    beforeEach(() => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(new Date('2026-10-29T04:30:00Z'));
    });
    afterEach(() => {
        vi.useRealTimers();
        vi.unstubAllGlobals();
        vi.unstubAllEnvs();
    });
    it.each([undefined, close - 3600, close - 86400])('no graba una cotización sin cierre válido (%s)', async (t) => {
        vi.stubEnv('FINNHUB_API_KEY', 'key');
        vi.resetModules();
        const mod = await import('@/lib/actions/portfolio.actions');
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ c: 151, t }) })));
        const result = await mod.refreshPortfolioHoldings([{ symbol: 'AAPL' } as never]);
        expect(result).toMatchObject({ ok: false, skipped: ['AAPL'] });
        expect(researchRequest).not.toHaveBeenCalled();
    });
    it('sin posiciones: resultado vacío y tranquilo, nunca un error (en prod se veía «motor no responde»)', async () => {
        await expect(refreshPortfolioHoldings([])).resolves.toEqual({ ok: true, updated: [], skipped: [], failed: [], holdings: [] });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('sin clave de proveedor: ok false, todo skipped, y NO se invalida nada', async () => {
        const result = await refreshPortfolioHoldings([{ symbol: 'AAPL' } as never]);
        expect(result).toEqual({ ok: false, updated: [], skipped: ['AAPL'], failed: [] });
        expect(invalidate).not.toHaveBeenCalled();
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('con clave: escribe los precios con cotización, declara skipped/failed y relee', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        vi.resetModules();
        const mod = await import('@/lib/actions/portfolio.actions');
        vi.stubGlobal('fetch', vi.fn(async (url: string) => {
            if (String(url).includes('AAPL')) return { ok: true, json: async () => ({ c: 151, t: close }) } as Response;
            return { ok: false } as Response;
        }));
        researchRequest.mockImplementation(async (path: string, opts?: { method?: string }) => {
            if (opts?.method === 'PATCH') return {};
            if (path === '/api/portfolio/positions?page=1&page_size=200') return [position()];
            if (path === '/api/portfolio/summary') return backendSummary();
            if (path === '/api/portfolio/data-quality') throw new Error('x');
            throw new AppError('404', 'RESEARCH_API_ERROR', 404);
        });
        const result = await mod.refreshPortfolioHoldings([{ symbol: 'AAPL' } as never, { symbol: 'MSFT' } as never]);
        expect(result).toMatchObject({ ok: true, updated: ['AAPL'], skipped: ['MSFT'], failed: [] });
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/prices', {
            method: 'PATCH', body: JSON.stringify({ ticker: 'AAPL', price: 151, as_of: '2026-10-28' }),
        });
        expect(invalidate).toHaveBeenCalled();
        vi.unstubAllGlobals();
    });

    it('escritura OK + relectura KO -> holdingsStale, no error (los precios están grabados)', async () => {
        process.env.FINNHUB_API_KEY = 'key';
        vi.resetModules();
        const mod = await import('@/lib/actions/portfolio.actions');
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({ c: 151, t: close }) } as Response)));
        researchRequest.mockImplementation(async (path: string, opts?: { method?: string }) => {
            if (opts?.method === 'PATCH') return {};
            throw new Error('relectura caída');
        });
        const input = [{ symbol: 'AAPL' } as never];
        const result = await mod.refreshPortfolioHoldings(input);
        expect(result).toMatchObject({ ok: true, updated: ['AAPL'], holdingsStale: true, holdings: input });
        vi.unstubAllGlobals();
    });
});

describe('updateAllPortfolioPrices: invalida y relee (nunca dispara el refresh masivo)', () => {
    it('devuelve summary + scores frescos', async () => {
        seedSummary([]);
        const result = await updateAllPortfolioPrices('tenant-one');
        expect(invalidate).toHaveBeenCalledWith('portfolio:tenant-one:positions');
        expect(result.summary.holdings).toEqual([]);
        expect(result.scores.quality).toBeNull();
        expect(researchRequest.mock.calls.some((c) => String(c[0]).includes('refresh-market'))).toBe(false);
    });
});

describe('importaciones IBKR: el rechazo 4xx llega con su motivo', () => {
    it('OK -> invalida y devuelve el resultado', async () => {
        researchRequest.mockResolvedValue({ status: 'ok', positions_imported: 3 });
        expect(await importFromIBKR('tenant-one')).toMatchObject({ status: 'ok', positions_imported: 3 });
        expect(invalidate).toHaveBeenCalled();
    });

    it('422 con motivo -> resultado rejected, no excepción enmascarada', async () => {
        researchRequest.mockRejectedValue(new AppError('La cuenta del Flex no coincide', 'RESEARCH_API_ERROR', 422));
        const result = await importFromIBKR('tenant-one');
        expect(result).toMatchObject({ status: 'rejected', message: 'La cuenta del Flex no coincide', positions_imported: 0 });
        researchRequest.mockRejectedValue(new AppError('XML mal formado', 'RESEARCH_API_ERROR', 400));
        expect(await importIBKRXml('tenant-one', '<xml/>')).toMatchObject({ status: 'rejected' });
        researchRequest.mockRejectedValue(new AppError('cabecera ausente', 'RESEARCH_API_ERROR', 422));
        expect(await importIBKRCsv('tenant-one', 'a,b')).toMatchObject({ status: 'rejected' });
    });

    it('mensaje que es solo el código HTTP no sirve como motivo -> propaga', async () => {
        researchRequest.mockRejectedValue(new AppError('422 Unprocessable Entity', 'RESEARCH_API_ERROR', 422));
        await expect(importFromIBKR('tenant-one')).rejects.toThrow('422');
    });

    it('500 -> propaga (no es un rechazo del usuario)', async () => {
        researchRequest.mockRejectedValue(new AppError('boom', 'RESEARCH_API_ERROR', 500));
        await expect(importFromIBKR('tenant-one')).rejects.toMatchObject({ statusCode: 500 });
    });
});

describe('lecturas simples', () => {
    it('tearsheet caído -> null (nunca lanza por falta de historial)', async () => {
        researchRequest.mockRejectedValue(new Error('500'));
        expect(await getPortfolioTearsheet('tenant-one')).toBeNull();
        expect(await getPortfolioDataQuality('tenant-one')).toBeNull();
    });

    it('tearsheet estricto: un 500 del backend PROPAGA (la página lo muestra como error)', async () => {
        researchRequest.mockRejectedValue(new Error('500'));
        await expect(getPortfolioTearsheetStrict('tenant-one')).rejects.toThrow('500');
    });

    it('tearsheet estricto: historial insuficiente es respuesta 200 con métricas null, NO error', async () => {
        researchRequest.mockResolvedValue({ status: 'ok', metrics: null, exposure: null });
        const value = await getPortfolioTearsheetStrict('tenant-one');
        expect(value).toEqual({ status: 'ok', metrics: null, exposure: null });
    });

    it('forecast y proyección de dividendos van sin caché', async () => {
        researchRequest.mockResolvedValue({ positions: [] });
        await getPortfolioForecast();
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/forecast', { fast: true });
        await getPortfolioDividendProjection();
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/dividends/projection', { fast: true });
    });

    it('syncPortfolioDividends sincroniza, invalida y devuelve el resumen', async () => {
        researchRequest.mockResolvedValue({ companies: 4, synced: 3, unavailable: 1 });
        const summary = await syncPortfolioDividends('tenant-one');
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/dividends/sync', { method: 'POST' });
        expect(invalidate).toHaveBeenCalledWith('portfolio:tenant-one:dividends');
        // A15 flujos: el resumen no se traga; la UI distingue éxito parcial.
        expect(summary).toEqual({ companies: 4, synced: 3, unavailable: 1 });
    });
});

describe('getCompanyHolding: posición de la ficha con las cifras de Cartera', () => {
    it('devuelve la posición del ticker y su peso con la regla del donut (solo posiciones con valor)', async () => {
        seedSummary([
            position(),
            position({ ticker: 'MSFT', market_value_base: 2050, cost_basis_base: 2000, unrealized_pnl_base: 50 }),
            position({ ticker: 'NOFX', market_value_base: null, cost_basis_base: null }),
        ]);
        const context = await getCompanyHolding('aapl');
        expect(context.status).toBe('held');
        if (context.status !== 'held') return;
        expect(context.holding).toMatchObject({ symbol: 'AAPL', quantity: 10, value: 1350, gain: 450, baseCurrency: 'EUR' });
        // 1350 / (1350 + 2050): NOFX sin valor no entra en el reparto.
        expect(context.weightPercent).toBeCloseTo(39.705882, 5);
    });
    it('con cortos el peso de la ficha es el del donut/watchlist (bruto Σ|posición|), no el del neto', async () => {
        // Largo 150 + corto −50: el reparto canónico (buildAllocationSlices)
        // divide por el bruto 200 → 75 %/−25 %. La ficha dividía por el neto
        // firmado (100) y pintaba 150 %/−50 % para la misma cartera.
        seedSummary([
            position({ market_value_base: 150 }),
            position({ ticker: 'CORTO', quantity: -5, market_value_base: -50, cost_basis_base: -40, unrealized_pnl_base: -10 }),
        ]);
        const largo = await getCompanyHolding('AAPL');
        expect(largo.status === 'held' && largo.weightPercent).toBeCloseTo(75, 10);
        const corto = await getCompanyHolding('CORTO');
        expect(corto.status === 'held' && corto.weightPercent).toBeCloseTo(-25, 10);
        // Neto negativo (50 − 100): antes la ficha no pintaba peso (neto ≤ 0)
        // mientras Cartera repartía 33,3 %/−66,7 % sobre el bruto 150.
        seedSummary([
            position({ market_value_base: 50 }),
            position({ ticker: 'CORTO', quantity: -5, market_value_base: -100, cost_basis_base: -80, unrealized_pnl_base: -20 }),
        ]);
        const largoNetoNegativo = await getCompanyHolding('AAPL');
        expect(largoNetoNegativo.status === 'held' && largoNetoNegativo.weightPercent).toBeCloseTo(100 / 3, 10);
        const cortoNetoNegativo = await getCompanyHolding('CORTO');
        expect(cortoNetoNegativo.status === 'held' && cortoNetoNegativo.weightPercent).toBeCloseTo(-200 / 3, 10);
    });
    it('una posición sin valor no tiene peso inventado', async () => {
        seedSummary([position({ market_value_base: null, cost_basis_base: null }), position({ ticker: 'MSFT' })]);
        const context = await getCompanyHolding('AAPL');
        expect(context.status === 'held' && context.weightPercent).toBeNull();
    });
    it('distingue «sin posición» de un fallo de carga y no tapa la autenticación', async () => {
        seedSummary([position({ ticker: 'MSFT' })]);
        expect(await getCompanyHolding('AAPL')).toEqual({ status: 'not_held' });
        researchRequest.mockRejectedValue(new AppError('caído', 'RESEARCH_API_ERROR', 502));
        expect(await getCompanyHolding('AAPL')).toEqual({ status: 'error', message: 'No se pudo cargar tu posición en esta empresa.' });
        researchRequest.mockRejectedValue(new AppError('sin sesión', 'RESEARCH_API_ERROR', 401));
        await expect(getCompanyHolding('AAPL')).rejects.toThrow('sin sesión');
    });
    it('la fecha «Datos de tu cartera a …» es la de ESTA posición, no la más antigua de toda la cartera', async () => {
        // El resumen agregado da la fecha mínima de todas las posiciones (MSFT,
        // con cotización vieja); la ficha de AAPL debe mostrar la suya.
        seedSummary(
            [position({ as_of: '2026-10-29' }), position({ ticker: 'MSFT', as_of: '2026-10-20' })],
            { data_as_of: '2026-10-20' },
        );
        const aapl = await getCompanyHolding('AAPL');
        expect(aapl.status === 'held' && aapl.positionsAsOf).toBe('2026-10-29');
        const msft = await getCompanyHolding('MSFT');
        expect(msft.status === 'held' && msft.positionsAsOf).toBe('2026-10-20');
    });
});

describe('getPortfolioFxContext (A9: objetivo de ADR en la watchlist)', () => {
    it('devuelve los tipos de la cartera y su divisa base para convertir el objetivo', async () => {
        const fx_rates = [{ scope: 'positions', currency: 'USD', rate: 0.9, as_of: '2026-10-29' }];
        seedSummary([], { fx_rates, base_currency: 'EUR' });
        await expect(getPortfolioFxContext('tenant-one')).resolves.toEqual({ fxRates: fx_rates, baseCurrency: 'EUR' });
    });
    it('con el motor caído no rompe la watchlist: lista vacía y vuelve la etiqueta «(ADR, USD)»', async () => {
        researchRequest.mockRejectedValue(new AppError('caído', 'RESEARCH_API_ERROR', 503));
        await expect(getPortfolioFxContext('tenant-one')).resolves.toEqual({ fxRates: [], baseCurrency: null });
    });
});

describe('getPortfolioSummary: el sello de valoración viaja al front', () => {
    it('respuesta CON computed_at -> summary.valuedAt con ese instante exacto', async () => {
        seedSummary([position()], { computed_at: '2026-12-03T18:55:12+00:00' });
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.valuedAt).toBe('2026-12-03T18:55:12+00:00');
    });

    it('respuesta SIN computed_at -> valuedAt null, nunca una hora inventada', async () => {
        seedSummary([position()]);
        const summary = await getPortfolioSummary('tenant-one');
        expect(summary.valuedAt).toBeNull();
    });
});


describe('portfolio moves GET', () => {
    it('keeps the empty backend digest distinct from a failed tenant read', async () => {
        const emptyDigest = { status: 'sin datos', coverage: 'sin datos', items: [] };
        researchRequest.mockResolvedValueOnce(emptyDigest).mockRejectedValueOnce(new AppError('boom', 'RESEARCH_API_ERROR', 500));
        await expect(getPortfolioMoves()).resolves.toEqual(emptyDigest);
        expect(researchRequest).toHaveBeenCalledWith('/api/portfolio/moves', { fast: true });
        await expect(getPortfolioMoves()).rejects.toThrow('boom');
    });
});
