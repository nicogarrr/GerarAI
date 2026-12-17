import { describe, expect, it } from 'vitest';
import { reasonDisplayText } from '@/components/proPicks/monthlyRebalance';

// Los motivos de Pro Picks (embudo y señales de mercado) se guardan en
// español con cifras es-ES; con el inglés elegido se traducen al pintarlos.
describe('Pro Picks en inglés: motivos y detalle de señales', () => {
    const cases: Array<[string, string]> = [
        ['Marco de calidad 7/9 criterios superados según fundamentales auditados',
            'Quality framework: 7/9 criteria passed on audited fundamentals'],
        ['CFROI 18,4 % vs WACC 8,1 %: spread de 10,3 puntos', 'CFROI 18.4% vs WACC 8.1%: spread of 10.3 points'],
        ['CFROI -2.5% vs WACC 8.1%: spread de -10.6 puntos', 'CFROI -2.5% vs WACC 8.1%: spread of -10.6 points'],
        ['Rentabilidad del capital en caja 18,4 % frente a coste del capital 8,1 %: diferencia de 10,3 puntos',
            'Cash return on capital 18.4% vs cost of capital 8.1%: difference of 10.3 points'],
        ['Crecimiento anualizado de ingresos: 50,2 %', 'Annualized revenue growth: 50.2%'],
        ['Crecimiento anualizado de ingresos: 8,8 % (2021-2025 (5 ejercicios))',
            'Annualized revenue growth: 8.8% (2021-2025 (5 fiscal years))'],
        ['Crecimiento anualizado de ingresos: 10,0 % (2023-2025 (3 ejercicios))',
            'Annualized revenue growth: 10.0% (2023-2025 (3 fiscal years))'],
        ['Margen FCF medio del 21,7 % (5 años)', 'Average FCF margin of 21.7% (5 years)'],
        ['Sorpresa media de beneficios +4,2 % en 4 trimestres hasta 2026-Q3 (valor 4.2)',
            'Average earnings surprise +4.2% over 4 quarters through 2026-Q3 (value 4.2)'],
        ['Sorpresa media de beneficios -1,0 % en 1 trimestre hasta 2026-Q3 (valor -1)',
            'Average earnings surprise -1.0% over 1 quarter through 2026-Q3 (value -1)'],
        ['Compra neta insider: 3 compras frente a 1 venta en 90 días hasta 2026-10-20 (valor 2)',
            'Net insider buying: 3 buys vs 1 sale in 90 days through 2026-10-20 (value 2)'],
        ['Interés en corto FINRA de 12.345.678 acciones a 2026-10-15 (valor 12345678)',
            'FINRA short interest of 12,345,678 shares as of 2026-10-15 (value 12345678)'],
        ['VIX en 31,2 el 2026-10-28 (régimen de aversión al riesgo alta) (valor 31.2)',
            'VIX at 31.2 on 2026-10-28 (high risk aversion regime) (value 31.2)'],
        ['VIX en 13,9 el 2026-10-28 (régimen de complacencia/calma) (valor 13.9)',
            'VIX at 13.9 on 2026-10-28 (complacency/calm regime) (value 13.9)'],
    ];
    it.each(cases)('«%s» sale en inglés', (es, en) => {
        expect(reasonDisplayText(es, 'en')).toBe(en);
    });
    it('en español el motivo queda tal cual', () => {
        for (const [es] of cases) expect(reasonDisplayText(es, 'es')).toBe(es);
    });
    it.each([
        ['es', 'Crecimiento anualizado de ingresos: -5,2 %'],
        ['en', 'Annualized revenue growth: -5.2%'],
    ] as const)('normaliza el motivo histórico exacto sin inventar periodo (%s)', (locale, expected) => {
        expect(reasonDisplayText('Ingresos creciendo al -5,2 % anual (5 años)', locale)).toBe(expected);
        expect(reasonDisplayText('Ingresos creciendo al -5,2 % anual (5 años) según un documento externo', locale))
            .toBe('Ingresos creciendo al -5,2 % anual (5 años) según un documento externo');
    });
    it('un motivo desconocido no se toca', () => {
        expect(reasonDisplayText('Algo nuevo del backend', 'en')).toBe('Algo nuevo del backend');
        const annotated = 'CFROI 18,4 % vs WACC 8,1 %: spread de 10,3 puntos según una estimación externa';
        expect(reasonDisplayText(annotated, 'en')).toBe(annotated);
    });
});
