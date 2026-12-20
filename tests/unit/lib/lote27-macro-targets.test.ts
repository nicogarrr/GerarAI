/**
 * Lote 27 de cobertura frontend: actions/macro-calendar (los 12 wrappers por
 * endpoint oficial) y actions/analyst-targets (consenso Yahoo no oficial).
 * Baselines medidos ejecutando las suites importadoras en origin/main.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
    researchRequest: vi.fn(),
    getResearchCompanyBasics: vi.fn(),
    getResearchCompaniesBasics: vi.fn(async () => null),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireAuthenticatedUser }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.researchRequest }));
vi.mock('@/lib/actions/market-workspace.actions', () => ({
    getResearchCompanyBasics: mocks.getResearchCompanyBasics,
    getResearchCompaniesBasics: mocks.getResearchCompaniesBasics,
}));

import {
    getBeaIndicators, getBlsIndicators, getCensusIndicators, getCotIndicators,
    getEcbIndicators, getEightKDigest, getEurostatIndicators, getMacroEvents,
    getOecdIndicators, getSofrIndicators, getTreasuryIndicators, getWorldBankIndicators,
} from '@/lib/actions/macro-calendar.actions';
import {
    getListingAnalystTargets, getListingAnalystTargetsBatch,
} from '@/lib/actions/analyst-targets.actions';

beforeEach(() => {
    vi.clearAllMocks();
    // Drena la cola de mockResolvedValueOnce/Rejected: un test que falla a
    // medias dejaria valores encolados para el siguiente.
    mocks.researchRequest.mockReset();
    mocks.getResearchCompanyBasics.mockReset();
    mocks.researchRequest.mockResolvedValue({ status: 'ok' });
});

describe('macro-calendar.actions: cada indicador oficial con su endpoint y sesión', () => {
    it('eventos FOMC/BLS paginados de 10 y digest 8-K de 5', async () => {
        await getMacroEvents(3);
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/macro-calendar/events?page=3&page_size=10', { timeoutMs: 8000, retryOnTimeout: false });
        await getMacroEvents();
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/macro-calendar/events?page=1&page_size=10', { timeoutMs: 8000, retryOnTimeout: false });
        await getEightKDigest(2);
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/macro-calendar/8k?page=2&page_size=5', { timeoutMs: 8000, retryOnTimeout: false });
    });
    it('los diez paneles de indicadores consultan su fuente oficial', async () => {
        const casos: [() => Promise<unknown>, string][] = [
            [getEurostatIndicators, '/api/macro-calendar/eurostat'],
            [getEcbIndicators, '/api/macro-calendar/ecb'],
            [getCotIndicators, '/api/macro-calendar/cot'],
            [getBeaIndicators, '/api/macro-calendar/bea'],
            [getCensusIndicators, '/api/macro-calendar/census'],
            [getTreasuryIndicators, '/api/macro-calendar/treasury'],
            [getSofrIndicators, '/api/macro-calendar/sofr'],
            [getWorldBankIndicators, '/api/macro-calendar/worldbank'],
            [getOecdIndicators, '/api/macro-calendar/oecd'],
            [getBlsIndicators, '/api/macro-calendar/bls'],
        ];
        for (const [fn, path] of casos) {
            mocks.researchRequest.mockClear();
            await fn();
            expect(mocks.researchRequest).toHaveBeenCalledWith(path, { timeoutMs: 8000, retryOnTimeout: false });
        }
    });
    it('sesión exigida antes de consultar', async () => {
        mocks.requireAuthenticatedUser.mockRejectedValueOnce(new Error('no auth'));
        await expect(getEurostatIndicators()).rejects.toThrow('no auth');
        expect(mocks.researchRequest).not.toHaveBeenCalled();
    });
});

describe('analyst-targets.actions: un fallo o una ausencia devuelven estado, nunca cifras inventadas', () => {
    it('ticker vacío -> null sin llamar; quoteSymbol null explícito = sin listado verificado, estado empty con motivo, no se consulta nada', async () => {
        expect(await getListingAnalystTargets('   ')).toBeNull();
        const sinListado = await getListingAnalystTargets('AAPL', null);
        expect(sinListado).toMatchObject({ status: 'empty', mean: null, noteCode: 'no_listing' });
        expect(mocks.researchRequest).not.toHaveBeenCalled();
        expect(mocks.getResearchCompanyBasics).not.toHaveBeenCalled();
    });
    it('sin quoteSymbol resuelve el listado con basics (cartera); con quoteSymbol lo usa directo', async () => {
        mocks.getResearchCompanyBasics.mockResolvedValueOnce({ exchange: 'NYSE EURONEXT - EURONEXT AMSTERDAM' });
        mocks.researchRequest.mockResolvedValueOnce({ status: 'available', consensus: { mean: 900 }, rows: [{}] });
        await getListingAnalystTargets('asml');
        expect(mocks.getResearchCompanyBasics).toHaveBeenCalledWith('ASML');
        expect(mocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/ASML.AS/analyst-targets?budget_ms=5500', { timeoutMs: 6000, retryOnTimeout: false });
        mocks.researchRequest.mockClear();
        mocks.researchRequest.mockResolvedValueOnce({ status: 'empty' });
        await getListingAnalystTargets('SAN', 'SAN.MC');
        expect(mocks.getResearchCompanyBasics).toHaveBeenCalledTimes(1); // no otra llamada
        expect(mocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/SAN.MC/analyst-targets?budget_ms=5500', { timeoutMs: 6000, retryOnTimeout: false });
    });
    it('normaliza: mean solo si finito y > 0, divisa recortada en mayúsculas, firms = filas, defaults honestos', async () => {
        mocks.researchRequest.mockResolvedValueOnce({
            status: 'available', consensus: { mean: 0 }, currency: ' usd ', rows: [{}, {}], fetched_at: 123,
        });
        const out = await getListingAnalystTargets('X', 'X');
        expect(out).toMatchObject({
            status: 'available', mean: null, currency: 'USD', firms: 2, fetchedAt: 123,
            source: 'Yahoo Finance (no oficial), agregado de analistas', note: null, noteCode: null,
        });
        mocks.researchRequest.mockResolvedValueOnce({});
        expect(await getListingAnalystTargets('X', 'X')).toMatchObject({
            status: 'unavailable', mean: null, currency: null, firms: 0, fetchedAt: null,
        });
        // Mean negativo o no finito: nunca se pinta.
        mocks.researchRequest.mockResolvedValueOnce({ consensus: { mean: -5 }, rows: [] });
        expect((await getListingAnalystTargets('X', 'X'))?.mean).toBeNull();
        // note_code e instrument_type viajan.
        mocks.researchRequest.mockResolvedValueOnce({ note_code: 'not_equity', instrument_type: 'ETF' });
        expect(await getListingAnalystTargets('X', 'X')).toMatchObject({
            noteCode: 'not_equity', instrumentType: 'ETF',
        });
    });
    it('fallo del motor -> null', async () => {
        mocks.researchRequest.mockRejectedValueOnce(new Error('caído'));
        expect(await getListingAnalystTargets('X', 'X')).toBeNull();
    });
    it('batch: UNA invocación por página, dedup por símbolo+listado y tope de 100', async () => {
        mocks.researchRequest.mockResolvedValue({ status: 'unavailable' });
        const items = [
            { symbol: 'san', quoteSymbol: 'SAN.MC' },
            { symbol: 'SAN', quoteSymbol: 'SAN.MC' }, // duplicado exacto: se deduplica
            { symbol: ' ' },                          // inválido: fuera
            ...Array.from({ length: 120 }, (_, i) => ({ symbol: `T${i}` })),
        ];
        const out = await getListingAnalystTargetsBatch(items);
        // El tope .slice(0, 100) se aplica ANTES de deduplicar: entran san,
        // SAN(dup), ' '(invalido) y T0..T96 -> 98 claves unicas. Pin del orden.
        expect(Object.keys(out)).toHaveLength(98);
        expect(out['SAN:SAN.MC']).toBeDefined();
        expect(out['T96:']).toBeDefined();
        expect(out['T97:']).toBeUndefined();
        expect(mocks.requireAuthenticatedUser).toHaveBeenCalled();
    });
});
