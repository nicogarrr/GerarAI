import { describe, expect, it } from 'vitest';

import { buildTaxReportMarkdown } from '@/lib/taxes/report-markdown';

const report = {
    summary: { total_dividends_base: 100, total_withholding_base: 15, total_realized_gain_base: 200, total_blocked_loss_base: 0, incomplete_fx: true, over_sell: ['XYZ'] },
    dividends: [{ ticker: 'AAPL', dividends_base: 100, withholding_base: 15 }],
    filing: {
        available: true,
        casillas: {
            available: true,
            acciones_negociadas: { '0328_transmision_global': 1000, '0331_adquisicion_global': 800, '0339_suma_ganancias': 200, '0340_suma_perdidas': 0, rows: [{ ticker: 'AAPL', date: '2025-06-15', transmission_base: 1000, acquisition_base: 800, gain_base: 200 }] },
            etf_iic_75_3_j: { '2227_transmision_global': 500, '2229_adquisicion_global': 600, '2235_suma_ganancias': 0, '2236_suma_perdidas': 100, rows: [{ ticker: 'VWCE', date: '2025-07-01', transmission_base: 500, acquisition_base: 600, gain_base: -100 }] },
            dividendos: { '0029_ingresos_integros': 100 },
            kind_unknown_tickers: ['XYZ'],
        },
        intereses: { received: { amount_base: 3 } },
        double_taxation: { status: 'calculada', total_deduction_base: 15, spanish_withholding_base: { amount: 0 }, manual_review: [] },
    },
};

describe('informe fiscal markdown (PDF usuario/gestor)', () => {
    it('casillas por tipo de renta, disclaimer, avisos y fuentes AEAT', () => {
        const md = buildTaxReportMarkdown(report, 2025, 'es');
        expect(md).toContain('no es asesoramiento fiscal personalizado');
        expect(md).toContain('| 0328 |');
        expect(md).toContain('| 2227 (ETF) |');
        expect(md).toContain('| 0029 |');
        expect(md).toContain('| 0588 |');
        expect(md).toContain('over_sell: XYZ');
        expect(md).toContain('sede.agenciatributaria.gob.es');
        expect(md).toContain('Qué no cubre este informe');
    });

    it.each([
        ['es', 'Pérdidas diferidas por recompra', 'Un año antes o después de la venta'],
        ['en', 'Losses deferred on repurchase', 'One year before or after the sale'],
    ] as const)('el PDF %s no etiqueta como dos meses un importe diferido por un año', (locale, amount, rule) => {
        const md = buildTaxReportMarkdown({ ...report, summary: {
            ...report.summary, total_blocked_loss_base: 200, wash_sale_rule: 'es-irpf-1y',
        } }, 2025, locale);
        expect(md).toContain(amount);
        expect(md).toContain(rule);
        expect(md).not.toMatch(/es-irpf-1y|regla de los 2 meses|2-month rule/);
    });

    it('sin casillas verificadas no inventa números', () => {
        const md = buildTaxReportMarkdown({ summary: {}, filing: { available: true, casillas: { available: false, unavailable_reason: 'Sin orden verificada' } } }, 2026, 'es');
        expect(md).toContain('Sin orden verificada');
        expect(md).not.toContain('| 0328 |');
    });
});
