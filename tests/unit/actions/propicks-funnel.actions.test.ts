import { beforeEach, describe, expect, it, vi } from 'vitest';

const { researchRequest } = vi.hoisted(() => ({ researchRequest: vi.fn() }));
vi.mock('@/lib/research/client', () => ({ researchRequest, jsonBody: JSON.stringify }));

import { getLatestFunnelPicks, generateFunnelRunNow } from '@/lib/actions/propicks-funnel.actions';
import { PROPICKS_SCORING_WEIGHTS } from '@/lib/utils/propicksValidation';

const candidate = (over: object = {}) => ({
    company_id: 1,
    ticker: 'AAPL',
    name: 'Apple',
    sector: 'Technology',
    currency: 'USD',
    passed: true,
    rank: 1,
    score: 80,
    failed_gates: [],
    metrics: {},
    coverage: {},
    current_price: 150,
    price_as_of: '2026-10-27',
    ...over,
});

const detail = (candidates: object[], over: object = {}) => ({
    id: 9, as_of: '2026-10-27', status: 'completed', universe_size: 500, passed_count: 1, top_n: 5,
    candidates, ...over,
});

beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('getLatestFunnelPicks: selección del run', () => {
    it('sin runs o sin runs completados -> null', async () => {
        researchRequest.mockResolvedValue([]);
        expect(await getLatestFunnelPicks()).toBeNull();
        researchRequest.mockResolvedValue([{ id: 3, status: 'running' }]);
        expect(await getLatestFunnelPicks()).toBeNull();
    });

    it('desempata por id si el corte coincide y pide solo passed', async () => {
        researchRequest
            .mockResolvedValueOnce([
                { id: 7, status: 'completed', as_of: '2026-10-27' },
                { id: 9, status: 'completed', as_of: '2026-10-27' },
                { id: 10, status: 'failed' },
            ])
            .mockResolvedValueOnce(detail([candidate()]));
        const result = await getLatestFunnelPicks();
        expect(researchRequest).toHaveBeenNthCalledWith(2, '/api/propicks/runs/9?only_passed=true', { fast: true });
        expect(result).toMatchObject({ runId: 9, runAsOf: '2026-10-27', universeSize: 500, passedCount: 1 });
    });

    it('no sustituye la selección actual por un reproceso antiguo con id mayor', async () => {
        researchRequest
            .mockResolvedValueOnce([
                { id: 8, status: 'running', as_of: '2026-10-29' },
                { id: 9, status: 'completed', as_of: '2026-10-27T23:15:00Z' },
                { id: 12, status: 'completed', as_of: '2026-10-28T00:00:00+02:00' },
            ])
            .mockResolvedValueOnce(detail([candidate()], { as_of: '2026-10-28T00:15:00+01:00' }));
        const result = await getLatestFunnelPicks();
        expect(researchRequest).toHaveBeenNthCalledWith(2, '/api/propicks/runs/9?only_passed=true', { fast: true });
        expect(result?.runId).toBe(9);
        expect(result?.picks[0].asOf).toBe('2026-10-28T00:15:00+01:00');
    });

    it.each(['2026-02-29', '2026-10-27T09:00:00', 'sin fecha', null])(
        'no presenta un corte completado sin fecha verificable (%s)', async (as_of) => {
            researchRequest.mockResolvedValueOnce([{ id: 9, status: 'completed', as_of }]);
            await expect(getLatestFunnelPicks()).rejects.toMatchObject({ code: 'RESEARCH_API_ERROR', statusCode: 502 });
            expect(researchRequest).toHaveBeenCalledTimes(1);
        },
    );

    it.each([{ id: 7 }, { as_of: '2026-10-25' }, { status: 'running' }, { candidates: null }])(
        'no mezcla resumen y detalle incompatibles: %j', async (over) => {
            researchRequest.mockResolvedValueOnce([{ id: 9, status: 'completed', as_of: '2026-10-27' }])
                .mockResolvedValueOnce(detail([candidate()], over));
            await expect(getLatestFunnelPicks()).rejects.toMatchObject({ code: 'RESEARCH_API_ERROR', statusCode: 502 });
            expect(researchRequest).toHaveBeenCalledTimes(2);
        },
    );

    it('descarta no-passed y sin rank, ordena por rank', async () => {
        researchRequest
            .mockResolvedValueOnce([{ id: 9, status: 'completed', as_of: '2026-10-27' }])
            .mockResolvedValueOnce(detail([
                candidate({ ticker: 'SEGUNDO', rank: 2 }),
                candidate({ ticker: 'NO_PASS', passed: false, rank: 0 }),
                candidate({ ticker: 'SIN_RANK', rank: null }),
                candidate({ ticker: 'PRIMERO', rank: 1 }),
            ]));
        const result = await getLatestFunnelPicks();
        expect(result?.picks.map((p) => p.symbol)).toEqual(['PRIMERO', 'SEGUNDO']);
    });
});

describe('funnelCandidateToProPick: escalas deterministas documentadas', () => {
    const fullMetrics = {
        quality_moat_score_v2: 6,          // 6/8 -> 75
        cfroi_approx: 0.15, wacc: 0.09,    // spread +6pp -> 50+50*tanh(0,5) = 73,1
        revenue_cagr: 0.12,                // -> 50+50*tanh(0,5) = 73,1 (sin saturar)
        fcf_margin_5y: 0.125,              // -> 50
        momentum_12m: 0.2,                 // -> 50+50*tanh(1/3) = 66,1
        net_debt_to_ebitda: 2,             // centro de la escala -> 50
        roic: 0.18, roe_5y: 0.22,
    };

    const getPick = async (metrics: object, over: object = {}) => {
        researchRequest
            .mockResolvedValueOnce([{ id: 9, status: 'completed', as_of: '2026-10-27' }])
            .mockResolvedValueOnce(detail([candidate({ metrics, ...over })]));
        const result = await getLatestFunnelPicks();
        return result!.picks[0];
    };

    it('mapea métricas reales a categorías con las fórmulas documentadas y score con pesos canónicos', async () => {
        const p = await getPick(fullMetrics);
        expect(p.categoryScores).toEqual({
            value: 73.1, growth: 73.1, profitability: 75, cashFlow: 50, momentum: 66.1, debtLiquidity: 50,
        });
        const w = PROPICKS_SCORING_WEIGHTS;
        const expected = Math.round(
            73.1 * w.value + 73.1 * w.growth + 75 * w.profitability + 50 * w.cashFlow + 66.1 * w.momentum + 50 * w.debtLiquidity,
        );
        expect(p.score).toBe(expected);
        expect(p.facts['cfroi_approx']).toBe(15);
        expect(p.facts['wacc']).toBe(9);
        expect(p.facts['revenue_cagr']).toBe(12);
        expect(p.facts['net_debt_to_ebitda']).toBe(2);
        expect(p.facts['spread_cfroi_wacc']).toBe(6);
    });

    it('métrica ausente -> categoría marcada n/d y FUERA del score, nunca 50 neutro', async () => {
        const p = await getPick({});
        // El 50 interno es placeholder de forma (la tarjeta pinta n/d); no
        // puntúa: sin ninguna categoría con datos el score es 0 y la
        // cobertura insuficiente queda declarada.
        expect(p.categoryScores).toEqual({
            value: 50, growth: 50, profitability: 50, cashFlow: 50, momentum: 50, debtLiquidity: 50,
        });
        for (const flag of ['moat_neutral_sin_datos', 'valoracion_neutral_sin_datos', 'crecimiento_neutral_sin_datos',
            'fcf_neutral_sin_datos', 'momentum_neutral_sin_datos', 'deuda_neutral_sin_datos']) {
            expect(p.facts[flag]).toBe('si');
        }
        expect(p.score).toBe(0);
        expect(p.facts['cobertura_score_pct']).toBe(0);
        expect(p.facts['cobertura_score_insuficiente']).toBe('si');
        expect(p.confidenceReasons).toEqual([]);
        expect(p.reasons).toEqual([]);
    });

    it('ausencia parcial -> pesos renormalizados sobre las categorías con datos', async () => {
        // Sin momentum (peso 0,10): el score renormaliza sobre el 90 % del
        // peso, igual que el embudo backend; con 50 neutro saldría menor.
        const sinMomentum = { ...fullMetrics, momentum_12m: null };
        const p = await getPick(sinMomentum);
        const w = PROPICKS_SCORING_WEIGHTS;
        const weighted = 73.1 * w.value + 73.1 * w.growth + 75 * w.profitability
            + 50 * w.cashFlow + 50 * w.debtLiquidity;
        expect(p.score).toBe(Math.round(weighted / 0.9));
        expect(p.facts['momentum_neutral_sin_datos']).toBe('si');
        expect(p.facts['cobertura_score_pct']).toBe(90);
        expect(p.facts['categorias_con_datos']).toBe(5);
        expect(p.facts).not.toHaveProperty('cobertura_score_insuficiente');
    });

    it('los motivos llevan el número en formato es-ES (coma decimal)', async () => {
        const p = await getPick({ cfroi_approx: 0.125, wacc: 0.085, revenue_cagr: 0.1 });
        const spread = p.confidenceReasons.find((r) => r.metric === 'spread_cfroi_wacc');
        expect(spread?.text).toContain('12,5 % frente a coste del capital 8,5 %');
        expect(spread?.text).toContain('diferencia de 4 puntos');
        const cagr = p.confidenceReasons.find((r) => r.metric === 'revenue_cagr');
        expect(cagr?.text).toBe('Crecimiento anualizado de ingresos: 10 %');
    });

    it('el spread pintado reconcilia con CFROI y WACC pintados (sin descuadre de 0,1)', async () => {
        // 12,34 -> «12,3» y 8,16 -> «8,2»: la resta visible es 4,1. Desde
        // los valores sin redondear salía 4,2 y la cifra parecía errónea.
        const p = await getPick({ cfroi_approx: 0.1234, wacc: 0.0816 });
        const spread = p.confidenceReasons.find((r) => r.metric === 'spread_cfroi_wacc');
        expect(spread?.text).toContain('12,3 % frente a coste del capital 8,2 %');
        expect(spread?.text).toContain('diferencia de 4,1 puntos');
        expect(p.facts['spread_cfroi_wacc']).toBe(4.1);
    });

    it('categorías desaturadas: extremos no llegan a 0/100 y siguen discriminando', async () => {
        const p = await getPick({ cfroi_approx: 0.3, wacc: 0.05, net_debt_to_ebitda: 9, revenue_cagr: 0.4, fcf_margin_5y: 0.5, momentum_12m: 1 });
        expect(p.categoryScores.value).toBe(98.5);
        for (const v of Object.values(p.categoryScores)) {
            expect(v).toBeGreaterThan(0);
            expect(v).toBeLessThan(100);
        }
        expect(p.categoryScores.debtLiquidity).toBe(0.4);
        const stronger = await getPick({ cfroi_approx: 0.45, wacc: 0.05, revenue_cagr: 0.8 });
        expect(stronger.categoryScores.value).toBeGreaterThan(p.categoryScores.value);
        expect(stronger.categoryScores.growth).toBeGreaterThan(p.categoryScores.growth);
    });

    it('precio ausente -> precio_pendiente declarado, sin currentPrice en facts', async () => {
        const p = await getPick({}, { current_price: null, price_as_of: null });
        expect(p.currentPrice).toBe(0);
        expect(p.facts['precio_pendiente']).toBe('si');
        expect(p.facts).not.toHaveProperty('currentPrice');
        expect(p.priceAsOf).toBeUndefined();
    });

    it('solo calcula la señal heurística con datos válidos en todas las categorías', async () => {
        const strong = await getPick({ ...fullMetrics, fcf_margin_5y: 0.3 });
        const weak = await getPick({ ...fullMetrics, fcf_margin_5y: -0.1 });
        expect(strong.confidenceReasons.length).toBeLessThanOrEqual(3);
        expect(strong.confidence).toBeGreaterThan(weak.confidence!);
        for (const partial of [{}, { ...fullMetrics, momentum_12m: null }]) {
            const p = await getPick(partial);
            expect(p.confidence).toBeNull();
            expect(p.confidenceLevel).toBeNull();
        }
    });

    it('no convierte cifras NaN, infinitas, mal tipadas o fuera de dominio en evidencia', async () => {
        const p = await getPick({ ...fullMetrics, wacc: Infinity, roic: Number.MAX_VALUE, net_debt_to_ebitda: NaN, momentum_12m: -1.01, quality_moat_score_v2: 9, revenue_cagr: '0.12' });
        for (const key of ['wacc', 'roic', 'net_debt_to_ebitda', 'momentum_12m', 'quality_moat_score_v2', 'revenue_cagr']) {
            expect(p.facts).not.toHaveProperty(key);
        }
        expect(Number.isFinite(p.score)).toBe(true);
        expect(p.confidence).toBeNull();
    });
});

describe('generateFunnelRunNow', () => {
    it('OK -> run creado', async () => {
        researchRequest.mockResolvedValue({ id: 11, status: 'running' });
        expect(await generateFunnelRunNow()).toEqual({ id: 11, status: 'running' });
        expect(researchRequest).toHaveBeenCalledWith('/api/propicks/runs', { method: 'POST' });
    });

    it('error -> { error } con el mensaje, nunca lanza', async () => {
        researchRequest.mockRejectedValue(new Error('rate limit'));
        expect(await generateFunnelRunNow()).toEqual({ error: 'rate limit' });
        researchRequest.mockRejectedValue('cosa rara');
        expect(await generateFunnelRunNow()).toEqual({ error: 'No se pudo generar la selección.' });
    });
});
