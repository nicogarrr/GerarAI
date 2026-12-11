/**
 * Lote 25 de cobertura frontend: utils/sectorMetrics (bandas del scoring),
 * audit-status-copy (bloqueo != puntuacion), actions/politicians.actions y
 * upstream/finnhub (frontera HTTP con credenciales redactadas). Baselines
 * medidos ejecutando las suites importadoras en origin/main.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
    calculateAverage, computeComparableCategoryScores, normalizeDebtScore,
    normalizeGrowthScore, normalizeProfitabilityScore, normalizeValueScore,
} from '@/lib/utils/sectorMetrics';
import {
    auditFixLabel, auditScoreText, auditStatusLabel, sortAuditsRecentFirst,
} from '@/lib/audit-status-copy';

const polMocks = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(async () => ({ id: 'u1' })),
    cachedFetch: vi.fn(),
    researchRequest: vi.fn(),
}));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: polMocks.requireAuthenticatedUser }));
vi.mock('@/lib/cache/memoryTTL', () => ({ cachedFetch: polMocks.cachedFetch }));
vi.mock('@/lib/research/client', () => ({ researchRequest: polMocks.researchRequest }));
import { getPoliticians, getPoliticianTickerTrades } from '@/lib/actions/politicians.actions';

const finMocks = vi.hoisted(() => ({ withFetchDeadline: vi.fn() }));
vi.mock('@/lib/upstream/fetch-deadline', () => ({ withFetchDeadline: finMocks.withFetchDeadline }));
import { fetchJSON } from '@/lib/upstream/finnhub';

beforeEach(() => {
    vi.clearAllMocks();
    polMocks.cachedFetch.mockImplementation((_key: string, fn: () => unknown) => fn());
    finMocks.withFetchDeadline.mockImplementation((fn: (s: AbortSignal) => unknown) => fn(AbortSignal.timeout(1000)));
});

describe('sectorMetrics: contrato en fracción y bandas del scoring', () => {
    it('calculateAverage: nulls/strings vacios fuera, «1,234.5» parsea, percent -> fraccion', () => {
        expect(calculateAverage([], ['x'])).toBeNull();
        expect(calculateAverage([{ x: null }, { x: '' }, { x: undefined }], ['x'])).toBeNull();
        expect(calculateAverage([{ a: 0.1 }, { a: 0.3 }], ['a'])).toBeCloseTo(0.2, 12);
        expect(calculateAverage([{ a: '15' }, { a: '25' }], ['a'], 'percent')).toBeCloseTo(0.2, 12);
        expect(calculateAverage([{ a: '1,234.5' }], ['a'])).toBe(1234.5);
        // Primer nombre que exista gana; no suma alias.
        expect(calculateAverage([{ a: 1, b: 2 }], ['a', 'b'])).toBe(1);
        // No finito no entra.
        expect(calculateAverage([{ a: 'nope' }, { a: 0.4 }], ['a'])).toBeCloseTo(0.4, 12);
    });
    it('normalizeGrowthScore: bandas de crecimiento', () => {
        expect(normalizeGrowthScore(0.21)).toBe(90);
        expect(normalizeGrowthScore(0.16)).toBe(80);
        expect(normalizeGrowthScore(0.11)).toBe(70);
        expect(normalizeGrowthScore(0.06)).toBe(60);
        expect(normalizeGrowthScore(0.01)).toBe(50);
        expect(normalizeGrowthScore(0)).toBe(30);
        expect(normalizeGrowthScore(-0.1)).toBe(30);
    });
    it('normalizeProfitabilityScore: margen + ROE + ROA, tope 100', () => {
        expect(normalizeProfitabilityScore(0.21, 0.21, 0.11)).toBe(100);
        expect(normalizeProfitabilityScore(0.16, 0.16, 0.06)).toBe(30 + 30 + 25);
        expect(normalizeProfitabilityScore(0.11, 0.11, 0.01)).toBe(25 + 25 + 20);
        expect(normalizeProfitabilityScore(0.06, 0.06, 0)).toBe(20 + 20);
        expect(normalizeProfitabilityScore(0.01, 0.01, -0.1)).toBe(15 + 15);
        expect(normalizeProfitabilityScore(0, 0, 0)).toBe(0);
    });
    it('normalizeValueScore: PE/PB/PS bajos puntuan mas; <=0 no cuenta', () => {
        expect(normalizeValueScore(14, 1, 2)).toBe(100);
        expect(normalizeValueScore(20, 3, 4)).toBe(30 + 30 + 25);
        expect(normalizeValueScore(30, 5, 7)).toBe(25 + 25 + 15);
        expect(normalizeValueScore(40, 7, 8)).toBe(15 + 15 + 15);
        expect(normalizeValueScore(0, 0, 0)).toBe(0);
        expect(normalizeValueScore(-5, 1, 2)).toBe(35 + 30);
    });
    it('normalizeDebtScore: |D/E| baja y liquidez alta puntuan', () => {
        expect(normalizeDebtScore(0.4, 2.5)).toBe(70);
        expect(normalizeDebtScore(-0.4, 2.5)).toBe(70); // abs
        expect(normalizeDebtScore(0.7, 1.7)).toBe(35 + 25);
        expect(normalizeDebtScore(1.5, 1.2)).toBe(30 + 20);
        expect(normalizeDebtScore(2.5, 0.5)).toBe(25 + 10);
        expect(normalizeDebtScore(5, 0.5)).toBe(15 + 10);
    });
    it('computeComparableCategoryScores: métrica ausente = null honesto, no empate; cashFlow/momentum siempre null', () => {
        const full = { pe: 10, pb: 1, ps: 1, revenueGrowth: 0.3, netMargin: 0.3, roe: 0.3, roa: 0.2, debtToEquity: 0.1, currentRatio: 3 };
        expect(computeComparableCategoryScores(full)).toEqual({
            value: 100, growth: 90, profitability: 100, cashFlow: null, momentum: null, debtLiquidity: 70,
        });
        const falta = { ...full, pe: null };
        expect(computeComparableCategoryScores(falta).value).toBeNull();
        expect(computeComparableCategoryScores({ ...full, revenueGrowth: null }).growth).toBeNull();
        expect(computeComparableCategoryScores({ ...full, roa: null }).profitability).toBeNull();
        expect(computeComparableCategoryScores({ ...full, currentRatio: null }).debtLiquidity).toBeNull();
    });
});

describe('audit-status-copy: una auditoría bloqueada puede mostrar 100/100', () => {
    it('estado: superada/bloqueada, passed/blocked en inglés', () => {
        expect(auditStatusLabel(true)).toBe('superada');
        expect(auditStatusLabel(false)).toBe('bloqueada');
        expect(auditStatusLabel(true, 'en')).toBe('passed');
        expect(auditStatusLabel(false, 'en')).toBe('blocked');
    });
    it('la puntuación mide solo citas; bloqueada lo dice explícitamente', () => {
        const fmt = (v: number) => v.toFixed(0);
        expect(auditScoreText(true, 95, fmt))
            .toBe('puntuación de respaldo de afirmaciones 95/100 (penaliza baja confianza y una conciliación SEC/FMP ausente)');
        expect(auditScoreText(false, 100, fmt))
            .toContain('100/100');
        expect(auditScoreText(false, 100, fmt)).toContain('mide solo citas, no el motivo del bloqueo');
        expect(auditScoreText(false, 100, fmt, 'en')).toContain('measures citations only, not the reason for the block');
        expect(auditScoreText(true, 90, fmt, 'en')).toContain('claim-support score 90/100');
    });
    it('required_fixes conocidos traducidos; «Faltan entradas» con claves humanizadas', () => {
        expect(auditFixLabel('No calculation trace -> no valuation.'))
            .toBe('Sin traza de cálculo no hay valoración: faltan variables de entrada; completa los datos y regenera la tesis.');
        expect(auditFixLabel('Add source_id to every material claim.')).toContain('afirmaciones materiales sin fuente');
        expect(auditFixLabel('Resolve data conflicts before saving final thesis.')).toContain('datos en conflicto');
        expect(auditFixLabel('SEC/FMP reconciliation missing for reported financial facts.'))
            .toContain('SEC y FMP');
        expect(auditFixLabel('Missing valuation inputs: market_cap, clave_nueva_xyz.'))
            .toBe('Faltan entradas de valoración: Capitalización bursátil, clave nueva xyz.');
        // snake_case suelto en texto libre: humanizado, nunca crudo.
        expect(auditFixLabel('El campo net_debt no cuadra')).toBe('El campo Deuda neta no cuadra');
        expect(auditFixLabel('token_raro_zz sin etiqueta')).toBe('token raro zz sin etiqueta');
    });
    it('lo mismo en inglés', () => {
        expect(auditFixLabel('No calculation trace -> no valuation.', 'en'))
            .toBe('No calculation trace, so no valuation: model inputs are missing; complete the data and regenerate the thesis.');
        expect(auditFixLabel('Missing valuation inputs: market_cap.', 'en'))
            .toBe('Missing valuation inputs: Market capitalization.');
        expect(auditFixLabel('Faltan entradas de valoración: net_debt.', 'en'))
            .toBe('Missing valuation inputs: Net debt.');
        expect(auditFixLabel('campo free_cash_flow mal', 'en')).toContain('Free cash flow');
    });
    it('sortAuditsRecentFirst: created_at desc y id desc de desempate', () => {
        const sorted = sortAuditsRecentFirst([
            { id: 1, created_at: '2026-01-01' }, { id: 3, created_at: '2026-01-02' },
            { id: 2, created_at: '2026-01-02' }, { id: 4, created_at: null },
        ]);
        expect(sorted.map((a) => a.id)).toEqual([3, 2, 1, 4]);
    });
});

describe('actions/politicians.actions: PTR de la Cámara con caché por usuario', () => {
    it('getPoliticians: defaults chamber=all, sort=trades, limit 60, offset 0; clave por usuario', async () => {
        polMocks.researchRequest.mockResolvedValueOnce({ items: [] });
        await expect(getPoliticians()).resolves.toEqual({ items: [] });
        expect(polMocks.researchRequest).toHaveBeenCalledWith(
            '/api/politicians?chamber=all&sort=trades&limit=60&offset=0', { fast: true });
        expect(polMocks.cachedFetch.mock.calls[0][0]).toBe(
            'politicians:user:u1:list:chamber=all&sort=trades&limit=60&offset=0');
        expect(polMocks.cachedFetch.mock.calls[0][2]).toBe(120);
    });
    it('filtros opcionales viajan a la query', async () => {
        polMocks.researchRequest.mockResolvedValueOnce({ items: [] });
        await getPoliticians({ chamber: 'senate', party: 'D', sort: 'late', q: 'pelosi', limit: 10, offset: 20 });
        expect(polMocks.researchRequest).toHaveBeenCalledWith(
            '/api/politicians?chamber=senate&sort=late&party=D&q=pelosi&limit=10&offset=20', { fast: true });
    });
    it('getPoliticianTickerTrades: ticker recortado en mayúsculas y escapado', async () => {
        polMocks.researchRequest.mockResolvedValueOnce({ trades: [] });
        await expect(getPoliticianTickerTrades('  asml ')).resolves.toEqual({ trades: [] });
        expect(polMocks.researchRequest).toHaveBeenCalledWith('/api/politicians/ticker/ASML', { fast: true });
        expect(polMocks.cachedFetch.mock.calls[0][0]).toBe('politicians:user:u1:ticker:ASML');
    });
});

describe('upstream/finnhub: la frontera lanza errores tipados y NUNCA filtra la URL con token', () => {
    const fetchMock = vi.fn();
    beforeEach(() => {
        vi.stubGlobal('fetch', fetchMock);
        fetchMock.mockReset();
    });
    it('429 -> RateLimitError con la URL redactada (sin ?token=)', async () => {
        // Pin directo del guard redactUrl: la PRIMERA llamada es la del 429 y
        // su rechazo no puede contener el token. (Version anterior afirmaba
        // sobre una segunda llamada que caia en TypeError: el pin no se
        // ejercitaba. Mutante del auditor FAV.)
        fetchMock.mockResolvedValueOnce(new Response(null, { status: 429 }));
        const err = (await fetchJSON('https://finnhub.io/api/v1/quote?token=SECRETO&symbol=AAPL')
            .catch((e: unknown) => e)) as Error;
        expect(err).toBeInstanceOf(Error);
        expect(err.name).toBe('RateLimitError');
        expect(err.message).not.toContain('SECRETO');
        expect(err.message).toContain('token=REDACTED');
        // Y en la segunda llamada (reintento) igual: redaccion en cada llamada.
        fetchMock.mockResolvedValueOnce(new Response(null, { status: 429 }));
        await expect(fetchJSON('https://finnhub.io/api/v1/quote?token=SECRETO&symbol=AAPL'))
            .rejects.toMatchObject({ name: 'RateLimitError' });
    });
    it('5xx y otros estados -> ExternalAPIError de finnhub', async () => {
        fetchMock.mockResolvedValueOnce(new Response(null, { status: 502, statusText: 'Bad Gateway' }));
        await expect(fetchJSON('https://x.io/a')).rejects.toMatchObject({ name: 'ExternalAPIError', service: 'finnhub' });
        fetchMock.mockResolvedValueOnce(new Response(null, { status: 404, statusText: 'Not Found' }));
        await expect(fetchJSON('https://x.io/a')).rejects.toMatchObject({ name: 'ExternalAPIError', statusCode: 502 });
    });
    it('HTML en vez de JSON (rate limit encubierto) -> RateLimitError; JSON en texto plano se acepta', async () => {
        fetchMock.mockResolvedValueOnce(new Response('<!DOCTYPE html><html>...</html>', {
            status: 200, headers: { 'content-type': 'text/html' } }));
        await expect(fetchJSON('https://x.io/a')).rejects.toMatchObject({ name: 'RateLimitError' });
        fetchMock.mockResolvedValueOnce(new Response('{"ok":1}', {
            status: 200, headers: { 'content-type': 'text/plain' } }));
        await expect(fetchJSON('https://x.io/a')).resolves.toEqual({ ok: 1 });
        fetchMock.mockResolvedValueOnce(new Response('no-json-ni-html', {
            status: 200, headers: { 'content-type': 'text/plain' } }));
        await expect(fetchJSON('https://x.io/a')).rejects.toMatchObject({ name: 'ExternalAPIError' });
    });
    it('timeout/abort -> ExternalAPIError «Request timeout»; error desconocido -> «Unexpected error», causa saneada', async () => {
        fetchMock.mockRejectedValueOnce(Object.assign(new Error('aborted'), { name: 'AbortError' }));
        await expect(fetchJSON('https://x.io/a?token=SECRETO')).rejects.toMatchObject({
            name: 'ExternalAPIError', message: expect.stringContaining('Request timeout'),
        });
        fetchMock.mockRejectedValueOnce(new Error('socket roto https://x.io/a?token=SECRETO'));
        await expect(fetchJSON('https://x.io/a?token=SECRETO')).rejects.toMatchObject({
            name: 'ExternalAPIError', message: expect.stringContaining('Unexpected error'),
        });
    });
    it('exige sesión antes de tocar la red y pasa la señal de deadline al fetch', async () => {
        // El rechazo de sesión ocurre ANTES del try/fetch y se propaga tal cual.
        polMocks.requireAuthenticatedUser.mockRejectedValueOnce(new Error('no auth'));
        await expect(fetchJSON('https://x.io/a')).rejects.toThrow('no auth');
        expect(fetchMock).not.toHaveBeenCalled();
        fetchMock.mockResolvedValueOnce(new Response('{"a":2}', { status: 200, headers: { 'content-type': 'application/json' } }));
        await fetchJSON('https://x.io/a');
        expect(fetchMock.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
        expect(fetchMock.mock.calls[0][1].cache).toBe('no-store');
        fetchMock.mockResolvedValueOnce(new Response('{"a":3}', { status: 200, headers: { 'content-type': 'application/json' } }));
        await fetchJSON('https://x.io/a', 60);
        expect(fetchMock.mock.calls[1][1].cache).toBe('force-cache');
    });
});
