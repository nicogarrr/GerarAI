import { describe, expect, it } from 'vitest';
import en from '@/lib/i18n/messages/en/researchShared.json';
import es from '@/lib/i18n/messages/es/researchShared.json';
import { metricLabel } from '@/lib/research/metric-labels';

const CASES: Array<[string, keyof typeof es.missingMetricLabels, string, string]> = [
    ['net_debt_at_target_value', 'netDebtAtTargetValue', 'deuda neta en la fecha del valor objetivo', en.missingMetricLabels.netDebtAtTargetValue],
    ['total_debt_or_complete_components', 'totalDebtOrCompleteComponents', 'deuda total o todos sus componentes', en.missingMetricLabels.totalDebtOrCompleteComponents],
    ['cost_of_debt', 'costOfDebt', 'coste de la deuda', en.missingMetricLabels.costOfDebt],
    ['tax_rate', 'taxRate', 'tipo impositivo', en.missingMetricLabels.taxRate],
    ['ebitda_margin', 'ebitdaMargin', 'Margen EBITDA', 'EBITDA margin'],
    ['price_to_book', 'priceToBook', 'Precio / valor contable (P/VC)', en.missingMetricLabels.priceToBook],
    ['dividend_yield_ttm', 'dividendYieldTtm', 'Rentabilidad por dividendo (12m)', 'Dividend yield (TTM)'],
    ['beta', 'beta', 'Beta', 'Beta'],
    ['risk_free_rate', 'riskFreeRate', 'Tasa libre de riesgo', en.missingMetricLabels.riskFreeRate],
    ['equity_risk_premium', 'equityRiskPremium', 'Prima de riesgo de renta variable', en.missingMetricLabels.equityRiskPremium],
    ['country_risk_premium', 'countryRiskPremium', 'Prima de riesgo país', en.missingMetricLabels.countryRiskPremium],
    ['momentum_12m', 'momentum12m', 'Impulso 12 meses', en.missingMetricLabels.momentum12m],
    ['momentum_6m', 'momentum6m', 'Impulso 6 meses', en.missingMetricLabels.momentum6m],
    ['momentum_12_1', 'momentum121', 'Impulso 12-1 meses', '12-1 month momentum'],
    ['standard_dcf', 'standardDcf', 'DCF estándar', 'Standard DCF'],
];

describe('metricLabel: claves con traducción i18n', () => {
    it.each(CASES)('%s se traduce en es y en desde researchShared.missingMetricLabels', (metric, key, esText, enText) => {
        expect(es.missingMetricLabels[key]).toBe(esText);
        expect(metricLabel(metric, 'es')).toBe(esText);
        expect(metricLabel(metric)).toBe(esText);
        expect(metricLabel(metric, 'en')).toBe(enText);
        expect(metricLabel(metric, 'en')).toBe(en.missingMetricLabels[key]);
    });

    it('en inglés las 15 claves no devuelven la clave cruda ni el texto en español de otra clave', () => {
        const labels = CASES.map(([metric]) => metricLabel(metric, 'en'));
        labels.forEach((l, i) => expect(l).not.toBe(CASES[i][0]));
        expect(new Set(labels).size).toBeGreaterThanOrEqual(14); // «Beta» es el único posible repetido
    });
});

describe('metricLabel: tablas y respaldo', () => {
    it('usa la tabla en español por defecto y la inglesa con locale en', () => {
        expect(metricLabel('revenue')).toBe('Ingresos');
        expect(metricLabel('revenue', 'en')).not.toBe('Ingresos');
        expect(metricLabel('REVENUE', 'es')).toBe('Ingresos');
    });

    it('fx_rate:AAA/BBB da el tipo de cambio en cada idioma', () => {
        expect(metricLabel('fx_rate:cny/usd')).toBe('tipo de cambio CNY/USD');
        expect(metricLabel('fx_rate:CNY/USD', 'en')).toBe('exchange rate CNY/USD');
    });

    it('una clave desconocida se humaniza y no resuelve claves heredadas del prototipo', () => {
        expect(metricLabel('clave_rara_x', 'en')).toBe('clave rara x');
        expect(metricLabel('constructor')).toBe('constructor');
        expect(metricLabel('toString', 'en')).toBe('toString');
    });
});
