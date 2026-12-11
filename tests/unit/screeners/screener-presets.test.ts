import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

import en from '@/lib/i18n/messages/en/screener.json';
import es from '@/lib/i18n/messages/es/screener.json';
import { SCREENER_PRESETS, screenerPresetHref } from '@/lib/screener-presets';
import { buildMetricOptions, fromBackendValue, metricUnit } from '@/lib/screener-metrics';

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

// La página es un RSC no montable en vitest: que el preset se EJECUTE y el
// formulario lo REFLEJE queda guardado por inspección estructural del código.
describe('el preset de un clic ejecuta y se refleja en el formulario (auditoría 7)', () => {
    it('el límite de resultados lleva la clave del filtro ejecutado', () => {
        const page = readFileSync('app/(root)/screeners/page.tsx', 'utf8');
        expect(page).toMatch(/const filterKey = \[query\.left \?\? '', operator, query\.right \?\? '', query\.ranking \?\? '', query\.direction \?\? ''\]\.join\('\|'\)/);
        expect(page).toMatch(/<Suspense fallback=\{<ResultsSectionSkeleton \/>\} key=\{filterKey\}>/);
    });

    it('el formulario ad hoc remonta con la clave del filtro (sin estado obsoleto)', () => {
        const page = readFileSync('app/(root)/screeners/page.tsx', 'utf8');
        expect(page).toMatch(/<CriterionFields[^>]*key=\{\[query\.left \?\? '', operator, query\.right \?\? ''\]\.join\('\|'\)\}/);
    });

    it('cada preset se muestra en el formulario con el mismo valor que ejecuta', () => {
        for (const preset of SCREENER_PRESETS) {
            const shown = fromBackendValue(preset.right, metricUnit(preset.left));
            const label: string = es.screens.presets[preset.key as keyof typeof es.screens.presets];
            const numbers = label.match(/\d+(?:[.,]\d+)?/g) ?? [];
            expect(numbers, `«${label}» debe tener una única cifra`).toHaveLength(1);
            expect(Number(numbers[0].replace(',', '.')), preset.key).toBeCloseTo(Number(shown.replace(',', '.')), 10);
        }
    });
});

// Símbolo visible de cada operador: si el código cambia el operador o el
// valor y la etiqueta no, esta prueba lo caza (el texto miente al usuario).
const OPERATOR_SYMBOLS: Record<string, string> = {
    '>': '>',
    '>=': '≥',
    '<': '<',
    '<=': '≤',
    '==': '=',
    '!=': '≠',
};

describe('veracidad de las etiquetas de presets', () => {
    it('cada etiqueta muestra el operador y el valor que el enlace ejecuta', () => {
        for (const preset of SCREENER_PRESETS) {
            const key = preset.labelKey.split('.').at(-1) ?? '';
            for (const [locale, messages] of [['es', es], ['en', en]] as const) {
                const label: string = messages.screens.presets[key as keyof typeof es.screens.presets];
                expect(label, `${preset.labelKey} (${locale}) debe mostrar ${OPERATOR_SYMBOLS[preset.operator]}`)
                    .toContain(OPERATOR_SYMBOLS[preset.operator]);
                const numbers = label.match(/\d+(?:[.,]\d+)?/g) ?? [];
                expect(numbers, `«${label}» (${locale}) debe tener una única cifra`).toHaveLength(1);
                const expected = Number(preset.right) < 1 ? Number(preset.right) * 100 : Number(preset.right);
                const shown = numbers[0] ?? '';
                expect(Number(shown.replace(',', '.')), `${preset.labelKey} (${locale})`).toBeCloseTo(expected, 10);
            }
        }
    });

    it('el subtítulo no fija una cifra de empresas que la página no conoce', () => {
        expect(es.screens.presets.subtitle).not.toMatch(/\d/);
        expect(en.screens.presets.subtitle).not.toMatch(/\d/);
    });
});

// La página es un RSC no montable en vitest: el objetivo táctil de los
// enlaces de preset queda guardado por inspección estructural del código.
describe('objetivo táctil de los enlaces de preset', () => {
    it('cada enlace conserva inline-flex y min-h-11 (44 px)', () => {
        const page = readFileSync('app/(root)/screeners/page.tsx', 'utf8');
        const start = page.indexOf('SCREENER_PRESETS.map');
        const block = page.slice(start, page.indexOf('</ul>', start));
        const className = block.match(/<Link\s+className="([^"]+)"/)?.[1];
        expect(className).toBeDefined();
        const tokens = className?.split(/\s+/) ?? [];
        expect(tokens).toContain('inline-flex');
        expect(tokens).toContain('min-h-11');
    });
});
