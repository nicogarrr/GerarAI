import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest, requireAuthenticatedUser, fetchDatedChanges } = vi.hoisted(() => ({
    researchRequest: vi.fn(),
    requireAuthenticatedUser: vi.fn(),
    fetchDatedChanges: vi.fn(),
}));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: JSON.stringify }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser }));
vi.mock('@/lib/market/dated-change', () => ({ fetchDatedChanges }));

import { formatNumber } from '@/lib/format';
import { AppError } from '@/lib/types/errors';
import {
    exportScreenerResults,
    getScreenerStocksReal,
    getScreenerStocksRealWithStatus,
    getFairValueReading,
    runScreenerEngine,
    runSavedScreenerEngine,
    getSavedScreenerEngines,
    type ScreenerResult,
} from '@/lib/actions/screener.actions';

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
    requireAuthenticatedUser.mockResolvedValue({ id: 'tenant-one' });
});

describe('exportScreenerResults', () => {
    const row: ScreenerResult = {
        symbol: 'AAPL', name: 'Apple', price: 150, change: 1.5, changePercent: 1,
        marketCap: 2_500_000_000_000, pe: 25, pb: 30, roe: 150, volume: 5_000_000,
        beta: 1.2, sector: 'Technology', exchange: 'NASDAQ', type: 'Stock',
    };

    it('genera CSV con cabecera y valores formateados igual que la UI', async () => {
        const csv = await exportScreenerResults([row]);
        const lines = csv.split(/\r?\n/);
        expect(lines[0]).toBe('Symbol,Name,Price,Change,Change %,Market Cap,P/E,P/B,ROE,Volume,Beta,Sector,Exchange,Type');
        expect(lines).toHaveLength(2);
        const fmt = (v: number, d = 2) => formatNumber(v, { minimumFractionDigits: d, maximumFractionDigits: d });
        // Las cifras formateadas en es-ES llevan coma decimal: van entre
        // comillas RFC 4180 para no romper las columnas del CSV.
        const cell = (v: string) => (v.includes(',') ? `"${v}"` : v);
        expect(lines[1]).toBe([
            'AAPL', 'Apple', fmt(150), fmt(1.5), fmt(1),
            formatNumber(2_500_000_000_000, { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
            fmt(25), fmt(30), fmt(150),
            formatNumber(5_000_000, { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
            fmt(1.2), 'Technology', 'NASDAQ', 'Stock',
        ].map(cell).join(','));
    });

    it('neutraliza formula-injection y comas en nombre/sector de proveedor', async () => {
        const csv = await exportScreenerResults([
            { ...row, name: '=HYPERLINK("https://atacante.example","x")', sector: 'Tech, Inc.' },
        ]);
        expect(csv).toContain(`"'=HYPERLINK(""https://atacante.example"",""x"")"`);
        expect(csv).toContain('"Tech, Inc."');
    });

    it('exige sesión', async () => {
        requireAuthenticatedUser.mockRejectedValue(new Error('No autenticado'));
        await expect(exportScreenerResults([row])).rejects.toThrow('No autenticado');
    });
});

describe('getScreenerStocksRealWithStatus', () => {
    const baseRow = {
        symbol: 'AAPL', name: 'Apple', price: 999, change: 0, changePercent: 0,
        marketCap: 1, volume: 1, prevClose: 998, sector: 'Technology', exchange: 'NASDAQ',
        type: 'Stock', pe: null, pb: null, roe: null, beta: null,
    };

    it('construye la query (limit 25 por defecto) y sobrescribe precio con cierres datados', async () => {
        researchRequest.mockResolvedValue({ screener: [baseRow], universe_size: 1200 });
        fetchDatedChanges.mockResolvedValue({
            AAPL: { price: 151.2, currency: 'USD', change: 1.2, changePercent: 0.8, previousClose: 150, date: '2026-10-27' },
        });
        const result = await getScreenerStocksRealWithStatus({ marketCapMoreThan: 1e9, sector: 'Technology' });
        expect(researchRequest).toHaveBeenCalledWith('/api/screeners/real?marketCapMoreThan=1000000000&sector=Technology&limit=25', { cache: 'no-store', timeoutMs: 8_000, retryOnTimeout: false });
        expect(result.rows[0]).toMatchObject({ price: 151.2, currency: 'USD', changePercent: 0.8, priceDate: '2026-10-27' });
        expect(result.refreshing).toBe(false);
        expect(result.unavailable).toBe(false);
        expect(result.universeSize).toBe(1200);
    });

    it.each([
        ['2026-11-20', 'GBP'], ['2026-12-14', 'GBp'], ['2026-12-14', 'USD'], [null, 'GBP'],
    ])('no sustituye la fila por una sesión anterior, sin fecha o de otra unidad (%s, %s)', async (date, currency) => {
        const row = { ...baseRow, symbol: 'CGEO.L', price: 3.25, currency: 'GBP', priceDate: '2026-12-14', changePercent: -2 };
        researchRequest.mockResolvedValue({ screener: [row] });
        fetchDatedChanges.mockResolvedValue({ 'CGEO.L': { price: 334, currency, date, changePercent: 2 } });
        expect((await getScreenerStocksReal())[0]).toEqual(row);
    });

    it('respeta la sesión viva y al cerrar no mezcla el instante del proveedor con el oficial', async () => {
        vi.useFakeTimers();
        try {
            const priceAsOf = Date.parse('2026-12-14T16:00:00Z') / 1000;
            const row = { ...baseRow, symbol: 'MSFT', currency: 'USD', priceAsOf, priceTimestampKind: 'quote', priceDate: null };
            const close = { price: 428.19, change: -11.72, changePercent: -2.66, previousClose: 439.91, currency: 'USD', date: '2026-12-14' };
            researchRequest.mockResolvedValue({ screener: [row] });
            fetchDatedChanges.mockResolvedValue({ MSFT: close });
            vi.setSystemTime(new Date('2026-12-14T16:04:00Z'));
            expect((await getScreenerStocksReal())[0]).toEqual(row);
            vi.setSystemTime(new Date('2026-12-14T22:00:00Z'));
            expect((await getScreenerStocksReal())[0]).toMatchObject({ price: 428.19, priceDate: close.date,
                changePercent: -2.66, prevClose: 439.91, priceAsOf: null });
            fetchDatedChanges.mockResolvedValue({ MSFT: { ...close, date: '2026-12-11' } });
            expect((await getScreenerStocksReal())[0]).toEqual(row);
        } finally {
            vi.useRealTimers();
        }
    });

    it('sin cierre datado conserva la fila original', async () => {
        researchRequest.mockResolvedValue({ screener: [baseRow] });
        fetchDatedChanges.mockResolvedValue({});
        const result = await getScreenerStocksReal();
        expect(result[0].price).toBe(999);
        expect(result[0].priceDate).toBeUndefined();
    });

    it('vacío + unavailable + sin refresh -> unavailable (proveedor sin datos, no filtro sin resultados)', async () => {
        researchRequest.mockResolvedValue({ screener: [], unavailable: true });
        fetchDatedChanges.mockResolvedValue({});
        // Otra consulta: no reutiliza la fila de la prueba de cierre anterior.
        const result = await getScreenerStocksRealWithStatus({ limit: 17 });
        expect(result).toEqual({ rows: [], refreshing: false, unavailable: true, universeSize: null, staleAsOf: null });
    });

    it('una consulta con lectura previa conserva la fecha de esa lectura al fallar la siguiente', async () => {
        fetchDatedChanges.mockResolvedValue({});
        researchRequest.mockResolvedValueOnce({ screener: [baseRow] }).mockResolvedValueOnce({ screener: [], unavailable: true });
        const filters = { limit: 18 };
        await getScreenerStocksRealWithStatus(filters);
        const cached = await getScreenerStocksRealWithStatus(filters);
        expect(cached.rows).toEqual([baseRow]);
        expect(cached.staleAsOf).toEqual(expect.any(String));
    });

    it('el 429 no pierde la espera al servir la última lectura buena', async () => {
        const filters = { limit: 19 };
        fetchDatedChanges.mockResolvedValue({});
        researchRequest.mockResolvedValueOnce({ screener: [baseRow] }).mockRejectedValueOnce(
            new AppError('Rate limited', 'RESEARCH_API_ERROR', 429, { retryAfter: '7', retryAfterSeconds: 60 }),
        );
        await getScreenerStocksRealWithStatus(filters);
        const result = await getScreenerStocksRealWithStatus(filters, { rateLimitMode: 'surface' });
        expect(result).toMatchObject({ rows: [baseRow], staleAsOf: expect.any(String), rateLimitSeconds: 7 });
        expect(researchRequest).toHaveBeenLastCalledWith('/api/screeners/real?limit=19', expect.objectContaining({ retryOnRateLimit: false, retryOnBusy503: true }));
        expect(researchRequest).toHaveBeenCalledTimes(2);
    });

    it('vacío con refresh en vuelo -> refreshing, no unavailable', async () => {
        researchRequest.mockResolvedValue({ screener: [], unavailable: true, refreshing: true });
        fetchDatedChanges.mockResolvedValue({});
        const result = await getScreenerStocksRealWithStatus();
        expect(result.refreshing).toBe(true);
        expect(result.unavailable).toBe(false);
    });
});

describe('getFairValueReading: la misma cifra en todas las páginas', () => {
    it('un aviso de banda del motor prevalece aunque otro precio local parezca normal', async () => {
        researchRequest.mockResolvedValue({
            value: 180, source: 'tesis', publishable: true, currency: 'USD',
            plausibility_warning: { ratio_to_price: 9, message_es: 'Fuera de banda' },
        });
        expect(await getFairValueReading('OLD')).toMatchObject({ value: 180, publishable: false });
    });

    it('la fuente orientativa no se vuelve publicable por una bandera contradictoria', async () => {
        researchRequest.mockResolvedValue({ value: 140, source: 'motor_orientativo', publishable: true });
        expect(await getFairValueReading('IND')).toMatchObject({ value: 140, publishable: false });
    });

    it.each([Number.POSITIVE_INFINITY, '180'])('rechaza un valor no numérico o no finito (%s)', async (value) => {
        researchRequest.mockResolvedValue({ value, source: 'motor', publishable: true });
        expect(await getFairValueReading('BAD')).toBeNull();
    });
    it('valor válido con fuente conocida -> lectura con precedencia declarada', async () => {
        researchRequest.mockResolvedValue({ value: 185.5, source: 'tesis', label: 'Tesis publicada v3', publishable: true, as_of: '2026-10-20' });
        expect(await getFairValueReading('AAPL')).toEqual({
            value: 185.5, publishable: true, source: 'tesis', label: 'Tesis publicada v3', asOf: '2026-10-20',
            // Contrato canónico (#6307): divisa, frescura y método siempre presentes.
            currency: null, stale: false, method: null,
        });
        expect(researchRequest).toHaveBeenCalledWith('/api/valuation/AAPL/fair-value', { cache: 'no-store' });
    });

    it('preserva los avisos de la lectura sin cambiar la cifra', async () => {
        researchRequest.mockResolvedValue({ value: 42, source: 'motor', warnings: ['Model cap applied', null, 'Model cap applied'] });
        expect(await getFairValueReading('AAPL')).toMatchObject({ value: 42, source: 'motor', warnings: ['Model cap applied'] });
    });

    it('sin valor, valor <= 0 o fuente desconocida -> null (nunca un número inventado)', async () => {
        researchRequest.mockResolvedValue({ value: null, source: 'tesis' });
        expect(await getFairValueReading('AAPL')).toBeNull();
        researchRequest.mockResolvedValue({ value: -3, source: 'motor' });
        expect(await getFairValueReading('AAPL')).toBeNull();
        researchRequest.mockResolvedValue({ value: 100, source: 'gpt-lo-dijo' });
        expect(await getFairValueReading('AAPL')).toBeNull();
    });

    it('cuarentena: extremo no publicable con aviso de banda -> null, sin cifra', async () => {
        researchRequest.mockResolvedValue({
            value: 322.04, source: 'motor_orientativo', publishable: false,
            plausibility_warning: { ratio_to_price: 26.84, band: [0.2, 5], message_es: 'fuera de banda' },
        });
        expect(await getFairValueReading('PRM')).toBeNull();
        // Orientativo dentro de banda sigue visible declarado.
        researchRequest.mockResolvedValue({ value: 42, source: 'motor_orientativo', publishable: false });
        expect(await getFairValueReading('DEMO')).toMatchObject({ value: 42, publishable: false });
    });

    it('motor orientativo no publicable se declara publishable=false con etiqueta por defecto', async () => {
        researchRequest.mockResolvedValue({ value: 42, source: 'motor_orientativo' });
        expect(await getFairValueReading('AAPL')).toEqual({
            value: 42, publishable: false, source: 'motor_orientativo', label: 'Valor justo', asOf: null,
            currency: null, stale: false, method: null,
        });
    });

    it('conserva divisa, método y frescura del contrato canónico (#6307)', async () => {
        researchRequest.mockResolvedValue({ value: 200, source: 'motor', currency: ' USD ', stale: true, method_label: 'DCF (3 etapas)', method: 'dcf' });
        expect(await getFairValueReading('AAPL')).toMatchObject({ currency: 'USD', stale: true, method: 'DCF (3 etapas)' });
        // Sin method_label se usa method; sin ninguno, null.
        researchRequest.mockResolvedValue({ value: 200, source: 'motor', method: 'multiples' });
        expect(await getFairValueReading('AAPL')).toMatchObject({ method: 'multiples', stale: false, currency: null });
    });

    it('fallo de red -> null', async () => {
        researchRequest.mockRejectedValue(new Error('boom'));
        expect(await getFairValueReading('AAPL')).toBeNull();
    });
});

describe('motor de screener', () => {
    const criteria = [{ left: 'pe', operator: '<' as const, right: '15' }];

    it('sin criterios -> error antes de llamar al backend', async () => {
        await expect(runScreenerEngine([])).rejects.toThrow('Define al menos un criterio');
        expect(researchRequest).not.toHaveBeenCalled();
    });

    it('POST con fórmula y dirección por defecto desc', async () => {
        researchRequest.mockResolvedValue({ results: [] });
        await runScreenerEngine(criteria);
        expect(researchRequest).toHaveBeenCalledWith('/api/screeners/run', {
            method: 'POST',
            body: JSON.stringify({ criteria, ranking_formula: null, ranking_direction: 'desc', universe: 'all' }),
        });
    });

    it('filtro guardado: id no entero o <= 0 -> error sin llamada', async () => {
        await expect(runSavedScreenerEngine(0)).rejects.toThrow('Filtro no válido');
        await expect(runSavedScreenerEngine(1.5)).rejects.toThrow('Filtro no válido');
        expect(researchRequest).not.toHaveBeenCalled();
        researchRequest.mockResolvedValue({ results: [] });
        await runSavedScreenerEngine(3);
        expect(researchRequest).toHaveBeenCalledWith('/api/screeners/screens/3/run', { method: 'POST' });
    });

    it('lista de filtros guardados sin caché', async () => {
        researchRequest.mockResolvedValue([{ id: 1, name: 'Marco Nico' }]);
        expect(await getSavedScreenerEngines()).toEqual([{ id: 1, name: 'Marco Nico' }]);
        expect(researchRequest).toHaveBeenCalledWith('/api/screeners/screens', { cache: 'no-store', timeoutMs: 8_000, retryOnTimeout: false });
    });
});
