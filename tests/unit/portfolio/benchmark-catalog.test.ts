import { benchmarkComponentLabel } from '@/lib/portfolio/benchmark-component-label';
import { describe, expect, it } from 'vitest';
import { translateMessage } from '@/lib/i18n/translate';
import {
    BENCHMARK_COMPONENTS,
    BENCHMARK_PRESETS,
    customBenchmarkSpec,
    parseBenchmarkSpec,
} from '@/lib/portfolio/benchmark-catalog';

describe('benchmark-catalog: presets', () => {
    it('cubre MSCI, europeos y renta fija', () => {
        const ids = BENCHMARK_PRESETS.map((preset) => preset.id);
        for (const id of [
            'msci_world',
            'msci_acwi',
            'msci_emerging',
            'msci_europe',
            'msci_eurozone',
            'eurostoxx50',
            'ibex35',
            'renta_fija_euro',
            'renta_fija_global_eur',
            'renta_fija_eeuu',
            'global_60_40',
        ]) {
            expect(ids).toContain(id);
        }
    });
    it('cada preset suma 100 y usa símbolos del catálogo', () => {
        const symbols = new Set(BENCHMARK_COMPONENTS.map((component) => component.symbol));
        for (const preset of BENCHMARK_PRESETS) {
            expect(preset.weights.reduce((sum, [, weight]) => sum + weight, 0)).toBeCloseTo(100);
            for (const [symbol] of preset.weights) expect(symbols.has(symbol)).toBe(true);
        }
    });
    it('los índices europeos de precios se declaran sin dividendos', () => {
        const ibex = BENCHMARK_COMPONENTS.find((component) => component.symbol === '^IBEX');
        expect(ibex?.totalReturn).toBe(false);
        expect(ibex?.currency).toBe('EUR');
    });
    it('localiza etiquetas descriptivas sin cambiar el nombre ES del catálogo ni inventar símbolos', () => {
        const es = (key: string) => translateMessage('es', key);
        const en = (key: string) => translateMessage('en', key);
        for (const { symbol, label } of BENCHMARK_COMPONENTS) {
            expect(benchmarkComponentLabel(symbol, label, es)).toBe(label);
        }
        expect(benchmarkComponentLabel('BIL', 'BIL', en)).toBe('US Treasury bills, 1–3 months (BIL)');
        expect(benchmarkComponentLabel('NEW', 'Provider label', en)).toBe('Provider label');
        expect(benchmarkComponentLabel('constructor', 'Unknown', en)).toBe('Unknown');
    });
    it('parsea presets y combinaciones', () => {
        expect(parseBenchmarkSpec('msci_world')?.kind).toBe('single');
        expect(parseBenchmarkSpec('global_60_40')?.kind).toBe('blend');
        const custom = parseBenchmarkSpec('custom:URTH:70,IEAG.AS:30');
        expect(custom?.kind).toBe('custom');
        expect(custom?.spec).toBe('custom:URTH:70,IEAG.AS:30');
        expect(custom?.components.map((component) => component.currency)).toEqual(['USD', 'EUR']);
    });
});

describe('benchmark-catalog: rechazo sin reparación silenciosa', () => {
    it.each([
        'msci_mundial',
        'custom:URTH:70,IEAG.AS:20',
        'custom:URTH:0,IEAG.AS:100',
        'custom:AAPL:100',
        'custom:URTH:50,URTH:50',
        'custom:',
        '',
        null,
        42,
    ])('rechaza %s', (raw) => {
        expect(parseBenchmarkSpec(raw)).toBeNull();
    });
    it('construye la combinación desde filas del formulario', () => {
        expect(
            customBenchmarkSpec([
                { symbol: 'URTH', weight: '70' },
                { symbol: 'IEAG.AS', weight: '30' },
                { symbol: '', weight: '' },
            ]),
        ).toBe('custom:URTH:70,IEAG.AS:30');
        expect(customBenchmarkSpec([{ symbol: 'URTH', weight: '70' }])).toBeNull();
    });
});
