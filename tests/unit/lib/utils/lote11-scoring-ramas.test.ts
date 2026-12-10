// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ sector: vi.fn() }));
vi.mock('@/lib/actions/sectorData.actions', () => ({ getSectorAverages: mocks.sector }));

import { calculateAdvancedStockScore } from '@/lib/utils/advancedStockScoring';

const run = (metric: Record<string, unknown>, extra: {
    quote?: Record<string, unknown>; indexComparison?: unknown; profile?: Record<string, unknown>;
    series?: { prices: number[]; dates: number[] }; asOf?: string;
} = {}) =>
    calculateAdvancedStockScore(
        { metrics: { metric }, profile: extra.profile ?? { finnhubIndustry: 'Technology' }, quote: extra.quote ?? {}, indexComparison: extra.indexComparison },
        extra.series, extra.asOf,
    );

beforeEach(() => mocks.sector.mockReset().mockResolvedValue(null));

describe('lote 11: getNumeric/getMetric', () => {
    it('cadena vacia es null: no entra en facts ni puntua', async () => {
        const r = await run({ peTTM: '' });
        expect(r.facts.pe).toBeUndefined();
        expect(r.categoryScores.value).toBe(0);
    });
    it('claves alternativas: lee pe y priceToEarnings si falta peTTM', async () => {
        expect((await run({ pe: 10 })).facts.pe).toBe(10);
        expect((await run({ priceToEarnings: 10 })).facts.pe).toBe(10);
    });
});

describe('lote 11: bandas de P/E (benchmark generico 25)', () => {
    it.each([[19, 30], [22, 25], [27, 20], [35, 15]])('pe %i da %i puntos', async (pe, puntos) => {
        expect((await run({ peTTM: pe })).categoryScores.value).toBe(puntos);
    });
    it('textos genericos: PER bajo < 17,5 y PER alto > 37,5', async () => {
        expect((await run({ peTTM: 15 })).reasons.strengths).toContain('PER bajo (15,0)');
        expect((await run({ peTTM: 40 })).reasons.weaknesses).toContain('PER alto (40,0)');
    });
    it('media real 0 o negativa se trata como ausente (textos genericos)', async () => {
        mocks.sector.mockResolvedValue({ averages: null, metrics: { avgPE: 0 } });
        const r = await run({ peTTM: 15 });
        expect(r.reasons.strengths).toContain('PER bajo (15,0)');
    });
});

describe('lote 11: P/E contra media real del sector', () => {
    const sectorPE = { averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgPE: 20 } };
    it('pe muy por debajo de la media: fortaleza «vs sector»', async () => {
        mocks.sector.mockResolvedValue(sectorPE);
        expect((await run({ peTTM: 10 })).reasons.strengths.join(' ')).toContain('PER bajo vs sector');
    });
    it('pe muy por encima de la media: debilidad «vs sector»', async () => {
        mocks.sector.mockResolvedValue(sectorPE);
        expect((await run({ peTTM: 35 })).reasons.weaknesses.join(' ')).toContain('PER alto vs sector');
    });
});

describe('lote 11: bandas de P/B', () => {
    it('con sector avgPB=3: 25/20/15/10 segun banda y fortaleza < 0,7x', async () => {
        mocks.sector.mockResolvedValue({ averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgPB: 3 } });
        expect((await run({ pbTTM: 2 })).categoryScores.value).toBe(25);
        expect((await run({ pbTTM: 1.5 })).reasons.strengths.join(' ')).toContain('P/B bajo vs sector');
        expect((await run({ pbTTM: 2.7 })).categoryScores.value).toBe(20);
        expect((await run({ pbTTM: 3.3 })).categoryScores.value).toBe(15);
        expect((await run({ pbTTM: 5 })).categoryScores.value).toBe(10);
    });
    it.each([[1, 25], [3, 20], [5, 15], [8, 10]])('sin sector: pb %i da %i puntos', async (pb, puntos) => {
        expect((await run({ pbTTM: pb })).categoryScores.value).toBe(puntos);
    });
});

describe('lote 11: bandas de P/S y EV/EBITDA', () => {
    it.each([[2, 20], [4, 15], [8, 10], [12, 5]])('ps %i da %i puntos', async (ps, puntos) => {
        expect((await run({ psTTM: ps })).categoryScores.value).toBe(puntos);
    });
    it.each([[10, 25], [15, 20], [20, 15], [30, 10]])('evEbitda %i da %i puntos', async (ev, puntos) => {
        expect((await run({ evEbitdaTTM: ev })).categoryScores.value).toBe(puntos);
    });
});

describe('lote 11: crecimiento y margen vs sector', () => {
    it('crecimiento que supera al sector positivo: fortaleza con comparacion', async () => {
        mocks.sector.mockResolvedValue({ averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgRevenueGrowth: 0.1 } });
        expect((await run({ revenueGrowthTTMYoy: 20 })).reasons.strengths.join(' ')).toContain('Crecimiento superior al sector');
    });
    it('sector en contraccion: comparacion directa sin multiplicador', async () => {
        mocks.sector.mockResolvedValue({ averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgRevenueGrowth: -0.1 } });
        expect((await run({ revenueGrowthTTMYoy: -5 })).reasons.strengths.join(' ')).toContain('Crecimiento superior al sector');
    });
    it('margen neto superior al sector: fortaleza', async () => {
        mocks.sector.mockResolvedValue({ averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgNetMargin: 0.1 } });
        expect((await run({ netProfitMarginTTM: 25 })).reasons.strengths.join(' ')).toContain('Margen neto superior al sector');
    });
});

describe('lote 11: cash flow', () => {
    it.each([[10, 40], [25, 35], [50, 25]])('pfcf %i (yield implicito) da %i puntos', async (pfcf, puntos) => {
        expect((await run({ pfcfShareTTM: pfcf })).categoryScores.cashFlow).toBe(puntos);
    });
    it('yield alto (>5%) es fortaleza', async () => {
        expect((await run({ pfcfShareTTM: 10 })).reasons.strengths.join(' ')).toContain('FCF yield alto');
    });
    it('cashFlowPerShare positivo suma 30 y fortalece; negativo es debilidad', async () => {
        expect((await run({ cashFlowPerShareTTM: 5 })).categoryScores.cashFlow).toBe(30);
        expect((await run({ cashFlowPerShareTTM: 5 })).reasons.strengths.join(' ')).toContain('Flujo de caja por acción positivo');
        expect((await run({ cashFlowPerShareTTM: -1 })).reasons.weaknesses).toContain('Flujo de caja por acción negativo');
    });
});

function velas(n: number, ultimo: number, relleno = 100) {
    const base = Date.UTC(2025, 0, 1) / 1000;
    const prices = Array.from({ length: n }, () => relleno);
    prices[n - 1] = ultimo;
    return { prices, dates: Array.from({ length: n }, (_, i) => base + i * 86_400) };
}

describe('lote 11: momentum con velas', () => {
    it('retornos 3M/6M/12M positivos altos y proximidad 52W', async () => {
        const r = await run({}, { series: velas(260, 125) });
        // 3M 25% (20) + 6M 25% (20) + 12M 25% (15) + proximidad 100% (20)
        expect(r.categoryScores.momentum).toBe(75);
        expect(r.reasons.opportunities).toContain('Cerca del máximo de 52 semanas');
        expect(r.facts).toMatchObject({ return3M: 25, return6M: 25, return12M: 25, proximity52W: 100 });
    });
    it('retornos negativos puntuan el minimo y la proximidad baja', async () => {
        const r = await run({}, { series: velas(260, 95) });
        expect(r.categoryScores.momentum).toBe(30); // 5+5+5+15
    });
    it('70 velas solo dan retorno 3M', async () => {
        const r = await run({}, { series: velas(70, 106) });
        expect(r.categoryScores.momentum).toBe(15); // 6% > 5%
        expect(r.facts.return6M).toBeUndefined();
    });
});

describe('lote 11: cambio diario y comparacion con el S&P 500', () => {
    it('quote.dp entra en momentum sin corte explicito', async () => {
        const sin = await run({}, { quote: { dp: 3 } });
        const con = await run({});
        expect(sin.categoryScores.momentum).toBeGreaterThan(con.categoryScores.momentum);
    });
    it('superar al S&P 500 es fortaleza; quedarse muy atras es debilidad', async () => {
        const fuerte = await run({}, { indexComparison: { vsSP500: { change: 7 } } });
        expect(fuerte.categoryScores.momentum).toBe(20);
        expect(fuerte.reasons.strengths.join(' ')).toContain('Supera al S&P 500');
        const debil = await run({}, { indexComparison: { vsSP500: { change: -12 } } });
        expect(debil.categoryScores.momentum).toBe(5);
        expect(debil.reasons.weaknesses.join(' ')).toContain('Bajo desempeño vs S&P 500');
    });
});

describe('lote 11: deuda y liquidez', () => {
    it('benchmark generico por nombre de sector: Financial 8, Energy 3, Technology 0,5, resto 1,5', async () => {
        const fin = await run({ 'totalDebt/totalEquityQuarterly': 5 }, { profile: { finnhubIndustry: 'Financial Services' } });
        expect(fin.categoryScores.debtLiquidity).toBe(35);
        const ene = await run({ 'totalDebt/totalEquityQuarterly': 2 }, { profile: { finnhubIndustry: 'Energy' } });
        expect(ene.categoryScores.debtLiquidity).toBe(35);
        const tec = await run({ 'totalDebt/totalEquityQuarterly': 0.3 });
        expect(tec.categoryScores.debtLiquidity).toBe(35);
        const otr = await run({ 'totalDebt/totalEquityQuarterly': 1 }, { profile: { finnhubIndustry: 'Utilities' } });
        expect(otr.categoryScores.debtLiquidity).toBe(35);
    });
    it('bandas D/E: 2 da 20 puntos; 3 da 10 y debilidad', async () => {
        expect((await run({ 'totalDebt/totalEquityQuarterly': 2 }, { profile: { finnhubIndustry: 'Utilities' } })).categoryScores.debtLiquidity).toBe(20);
        const alto = await run({ 'totalDebt/totalEquityQuarterly': 3 }, { profile: { finnhubIndustry: 'Utilities' } });
        expect(alto.categoryScores.debtLiquidity).toBe(10);
        expect(alto.reasons.weaknesses).toContain('Alta deuda (D/E: 3,00)');
    });
    it('D/E vs media real del sector: textos «vs sector»', async () => {
        mocks.sector.mockResolvedValue({ averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgDebtToEquity: 1 } });
        expect((await run({ 'totalDebt/totalEquityQuarterly': 0.3 })).reasons.strengths.join(' ')).toContain('Baja deuda vs sector');
        expect((await run({ 'totalDebt/totalEquityQuarterly': 3 })).reasons.weaknesses.join(' ')).toContain('Alta deuda vs sector');
    });
    it.each([[2.5, 25], [1.7, 20], [1.2, 15], [0.8, 10]])('currentRatio %f da %i puntos', async (cr, puntos) => {
        expect((await run({ currentRatioQuarterly: cr })).categoryScores.debtLiquidity).toBe(puntos);
    });
    it('currentRatio > 2 fortalece; < 1 es amenaza', async () => {
        expect((await run({ currentRatioQuarterly: 2.5 })).reasons.strengths.join(' ')).toContain('Excelente liquidez');
        expect((await run({ currentRatioQuarterly: 0.8 })).reasons.threats).toContain('Problemas de liquidez');
    });
    it.each([[1.6, 20], [1.2, 15], [0.7, 10], [0.3, 5]])('quickRatio %f da %i puntos', async (qr, puntos) => {
        expect((await run({ quickRatioQuarterly: qr })).categoryScores.debtLiquidity).toBe(puntos);
    });
    it.each([[6, 20], [4, 15], [2, 10], [0.5, 5]])('cobertura de intereses %f da %i puntos', async (ic, puntos) => {
        expect((await run({ netInterestCoverageTTM: ic })).categoryScores.debtLiquidity).toBe(puntos);
    });
    it('cobertura < 1,5 es amenaza', async () => {
        expect((await run({ netInterestCoverageTTM: 0.5 })).reasons.threats).toContain('Cobertura de intereses baja');
    });
});

describe('lote 11: vsSector y facts', () => {
    it('con sector pero empresa sin metricas: vsSector null en cada categoria', async () => {
        mocks.sector.mockResolvedValue({ averages: { value: 40, growth: 30, profitability: 50, cashFlow: 60, momentum: 50, debtLiquidity: 60 }, metrics: { avgPE: 20 } });
        const r = await run({});
        expect(r.sectorComparison?.vsSector).toEqual({ value: null, growth: null, profitability: null, cashFlow: null, momentum: null, debtLiquidity: null });
    });
    it('sin corte explicito el precio en facts sale de quote.c', async () => {
        const r = await run({}, { quote: { c: 123.45 } });
        expect(r.facts.price).toBe(123.45);
    });
    it('con corte explicito el precio es el de la ultima vela filtrada', async () => {
        const r = await run({}, { series: velas(70, 106), quote: { c: 999 }, asOf: '2025-03-12T00:00:00Z' });
        expect(r.facts.price).toBe(106);
    });
});
