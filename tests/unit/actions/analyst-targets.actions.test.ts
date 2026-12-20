import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, getResearchCompanyBasics, getResearchCompaniesBasics, quoteSymbolFor } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    getResearchCompanyBasics: vi.fn(),
    getResearchCompaniesBasics: vi.fn(),
    quoteSymbolFor: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({ getResearchCompanyBasics, getResearchCompaniesBasics }));
vi.mock('@/lib/market/quote-symbol', () => ({ quoteSymbolFor }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'u1' }) }));

import {
    ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS,
    ANALYST_TARGETS_CONCURRENCY,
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

    it('quoteSymbol null explícito -> terminal no_listing sin consultar (ticker desnudo = otro emisor)', async () => {
        // Terminal con motivo, no null transitorio: reintentar no crea un
        // listado verificado y la celda no debe ofrecer reintento.
        expect(await getListingAnalystTargets('ALM.MC', null)).toMatchObject({ status: 'empty', mean: null, noteCode: 'no_listing' });
        expect(getResearchCompanyBasics).not.toHaveBeenCalled();
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('omitido -> resuelve el listado via master; sin correspondencia -> terminal no_listing', async () => {
        getResearchCompanyBasics.mockResolvedValue(null);
        quoteSymbolFor.mockReturnValue(null);
        expect(await getListingAnalystTargets('ALM.MC')).toMatchObject({ status: 'empty', mean: null, noteCode: 'no_listing' });
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('consenso ok: media > 0, divisa declarada en mayúsculas, firmas = filas', async () => {
        researchRequest.mockResolvedValue({
            status: 'available', source: 'Yahoo Finance', fetched_at: 1777000000,
            currency: 'usd', consensus: { mean: 185.5 }, rows: [{}, {}, {}], note: null,
        });
        const result = await getListingAnalystTargets('AAPL', 'AAPL');
        expect(result).toMatchObject({ status: 'available', mean: 185.5, currency: 'USD', firms: 3, fetchedAt: 1777000000 });
        expect(String(researchRequest.mock.calls[0][0])).toContain('/api/companies/AAPL/analyst-targets?budget_ms=');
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
        // El presupuesto viaja al motor 500 ms por debajo del timeout
        // de esta capa: la ruta no espera 13 s (ficha con prensa) por
        // una fila de lista abandonada a los 6 s.
        expect(researchRequest).toHaveBeenCalledWith(
            `/api/companies/AAPL/analyst-targets?budget_ms=${ANALYST_TARGETS_REQUEST_TIMEOUT_MS - 500}`,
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
        // La lectura colgada se libera al final: el limitador de
        // concurrencia es del módulo y un hueco ocupado para siempre
        // dejaba al test de cola con un hueco menos (5 salidas en vez
        // de ANALYST_TARGETS_CONCURRENCY) en el gate pre-deploy.
        let releaseSlow!: (value: unknown) => void;
        researchRequest.mockImplementation((path: string) => path.includes('SLOW')
            ? new Promise((resolve) => { releaseSlow = resolve; })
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
        releaseSlow({ status: 'available', currency: 'USD', consensus: { mean: 1 }, rows: [{}] });
        await vi.advanceTimersByTimeAsync(0);
    });

    it('sin listado (cartera): UNA llamada agregada de basics para todas las filas, no un basics por fila', async () => {
        // El basics individual reintenta 4 s + 12 s: dentro del
        // presupuesto de fila caía a «no disponible» y Posiciones
        // pintaba N/D mientras la ficha enseñaba el consenso.
        getResearchCompaniesBasics.mockResolvedValue({
            AAA: { exchange: 'NASDAQ', currency: 'USD' },
            BBB: { exchange: 'BME', currency: 'EUR' },
        });
        quoteSymbolFor.mockImplementation((basics: { exchange?: string } | null, ticker: string) =>
            basics?.exchange === 'BME' ? `${ticker}.MC` : ticker);
        researchRequest.mockResolvedValue({
            status: 'available', currency: 'USD', consensus: { mean: 53.32 }, rows: [{}],
        });
        const out = await getListingAnalystTargetsBatch([{ symbol: 'AAA' }, { symbol: 'BBB' }]);
        expect(getResearchCompaniesBasics).toHaveBeenCalledTimes(1);
        expect(getResearchCompaniesBasics).toHaveBeenCalledWith(['AAA', 'BBB']);
        expect(getResearchCompanyBasics).not.toHaveBeenCalled();
        expect(out['AAA:']).toMatchObject({ status: 'available', mean: 53.32 });
        expect(out['BBB:']).toMatchObject({ status: 'available', mean: 53.32 });
        const paths = researchRequest.mock.calls.map((call) => String(call[0]));
        expect(paths).toContain('/api/companies/AAA/analyst-targets?budget_ms=5500');
        expect(paths).toContain('/api/companies/BBB.MC/analyst-targets?budget_ms=5500');
    });

    it('agregado presente pero símbolo sin listado verificado -> no_listing sin consultar consenso; las demás filas entregan', async () => {
        getResearchCompaniesBasics.mockResolvedValue({ AAA: { exchange: 'NASDAQ', currency: 'USD' } });
        quoteSymbolFor.mockImplementation((basics: unknown, ticker: string) => (basics ? ticker : null));
        researchRequest.mockResolvedValue({
            status: 'available', currency: 'USD', consensus: { mean: 10 }, rows: [{}],
        });
        const out = await getListingAnalystTargetsBatch([{ symbol: 'AAA' }, { symbol: 'NOPE' }]);
        expect(out['AAA:']).toMatchObject({ status: 'available', mean: 10 });
        expect(out['NOPE:']).toMatchObject({ status: 'empty', mean: null, noteCode: 'no_listing' });
        expect(researchRequest).toHaveBeenCalledTimes(1);
    });

    it('agregado no disponible (null) -> vía por fila de siempre, acotada al lote', async () => {
        getResearchCompaniesBasics.mockResolvedValue(null);
        getResearchCompanyBasics.mockResolvedValue({ exchange: 'NASDAQ', currency: 'USD' });
        quoteSymbolFor.mockReturnValue('AAA');
        researchRequest.mockResolvedValue({
            status: 'available', currency: 'USD', consensus: { mean: 10 }, rows: [{}],
        });
        const out = await getListingAnalystTargetsBatch([{ symbol: 'AAA' }]);
        expect(getResearchCompanyBasics).toHaveBeenCalledWith('AAA');
        expect(out['AAA:']).toMatchObject({ status: 'available', mean: 10 });
    });
    it('la ráfaga del lote respeta el tope de consensos en vuelo y todas las filas entregan', async () => {
        // Sin tope, un grupo de 12 (y varios grupos montando a la vez en
        // cartera) lanzaba todas las lecturas contra el motor a la vez,
        // compitiendo con monitor/métricas de la misma pantalla.
        let inFlight = 0;
        let maxInFlight = 0;
        researchRequest.mockImplementation(async () => {
            inFlight += 1;
            maxInFlight = Math.max(maxInFlight, inFlight);
            await new Promise((resolve) => setTimeout(resolve, 10));
            inFlight -= 1;
            return { status: 'available', currency: 'USD', consensus: { mean: 10 }, rows: [{}] };
        });
        const items = Array.from({ length: 12 }, (_, i) => ({ symbol: `S${i}`, quoteSymbol: `S${i}` }));
        const out = await getListingAnalystTargetsBatch(items);
        expect(maxInFlight).toBeLessThanOrEqual(ANALYST_TARGETS_CONCURRENCY);
        expect(maxInFlight).toBeGreaterThan(1);
        expect(Object.values(out).every((row) => row?.status === 'available')).toBe(true);
    });

    it('un rechazo por fila o del agregado no tumba el lote entero', async () => {
        // Agregado caído con rechazo (no null): degrada a vía por fila.
        // Y una fila cuyo basics individual rechaza resuelve «no
        // disponible» sin arrastrar a las demás del lote.
        getResearchCompaniesBasics.mockRejectedValue(new Error('master caído'));
        getResearchCompanyBasics.mockImplementation(async (symbol: string) => {
            if (symbol === 'BOOM') throw new Error('basics BOOM');
            return { exchange: 'NASDAQ', currency: 'USD' };
        });
        quoteSymbolFor.mockImplementation((_basics: unknown, ticker: string) => ticker);
        researchRequest.mockResolvedValue({
            status: 'available', currency: 'USD', consensus: { mean: 10 }, rows: [{}],
        });
        const out = await getListingAnalystTargetsBatch([
            { symbol: 'AAA' },
            { symbol: 'BOOM' },
            { symbol: 'ZZZ', quoteSymbol: 'ZZZ' },
        ]);
        expect(out['AAA:']).toMatchObject({ status: 'available', mean: 10 });
        expect(out['BOOM:']).toMatchObject({ status: 'unavailable', mean: null, noteCode: 'fetch_failed' });
        expect(out['ZZZ:ZZZ']).toMatchObject({ status: 'available', mean: 10 });
    });

    // Último del fichero a propósito: las lecturas colgadas ocupan el
    // limitador del módulo y no deben contaminar otros tests.
    it('fila que agota su presupuesto en cola no lanza la lectura al llegar su turno', async () => {
        vi.useFakeTimers();
        researchRequest.mockImplementation(() => new Promise(() => {}));
        const items = Array.from(
            { length: ANALYST_TARGETS_CONCURRENCY + 2 },
            (_, i) => ({ symbol: `Q${i}`, quoteSymbol: `Q${i}` }),
        );
        const pending = getListingAnalystTargetsBatch(items);
        await vi.advanceTimersByTimeAsync(ANALYST_TARGETS_BATCH_ITEM_BUDGET_MS);
        const out = await pending;
        // Solo salieron las que cabían en el tope; las de la cola
        // resolvieron «no disponible» sin ocupar el backend.
        expect(researchRequest).toHaveBeenCalledTimes(ANALYST_TARGETS_CONCURRENCY);
        expect(Object.values(out).every(
            (row) => row?.status === 'unavailable' && row?.noteCode === 'fetch_failed',
        )).toBe(true);
    });
});
