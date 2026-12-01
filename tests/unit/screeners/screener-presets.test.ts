import { describe, expect, it } from 'vitest';

import { SCREENER_PRESETS, screenerPresetHref } from '@/lib/screener-presets';
import { buildMetricOptions, fromBackendValue } from '@/lib/screener-metrics';

describe('SCREENER_PRESETS', () => {
    it('ofrece seis criterios con claves únicas y enlaces ejecutables', () => {
        expect(SCREENER_PRESETS).toHaveLength(6);
        expect(new Set(SCREENER_PRESETS.map((preset) => preset.key)).size).toBe(6);
        for (const preset of SCREENER_PRESETS) {
            const href = screenerPresetHref(preset);
            expect(href.startsWith('/screeners?')).toBe(true);
            expect(href).toContain(`left=${encodeURIComponent(preset.left)}`);
            expect(href).toContain(`operator=${encodeURIComponent(preset.operator)}`);
            expect(href).toContain(`right=${encodeURIComponent(preset.right)}`);
        }
    });

    it('usa valores decimales en las métricas de porcentaje', () => {
        const ratioKeys = new Set(['roic', 'net_margin', 'revenue_growth', 'dividend_yield_ttm', 'margen_seguridad']);
        for (const preset of SCREENER_PRESETS.filter((item) => ratioKeys.has(item.left))) {
            expect(Number(preset.right)).toBeGreaterThan(0);
            expect(Number(preset.right)).toBeLessThan(1);
        }
        expect(SCREENER_PRESETS.find((item) => item.left === 'net_debt_to_ebitda')?.right).toBe('2');
    });

    it('muestra la rentabilidad por dividendo como porcentaje en el formulario', () => {
        const options = buildMetricOptions(['dividend_yield_ttm']);
        expect(options.find((option) => option.key === 'dividend_yield_ttm')?.unit).toBe('ratio');
        expect(fromBackendValue('0.03', 'ratio')).toBe('3');
    });
});
