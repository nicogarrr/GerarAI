/**
 * Nivel DCA + valor justo único en Cartera e Inicio: mapeo puro y degradación «sin nivel».
 * Ejecución: node --experimental-strip-types --test scripts/holding-signals.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import {
    dcaLevelText,
    fairValueLabelText,
    fairValueGapPercent,
    mapDcaSignals,
    mapFairValues,
    NO_DCA_LEVEL,
    // @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
} from '../lib/portfolio/holding-signals.ts';

describe('valor justo único por posición', () => {
    it('mapea solo lecturas válidas, con su etiqueta de procedencia', () => {
        const out = mapFairValues({
            precedence: '…',
            items: {
                pool: { value: 400, source: 'tesis', label: 'Tesis publicada v3', as_of: '2026-10-01', currency: 'USD', publishable: true },
                UBER: { value: 90, source: 'motor_orientativo', label: 'Motor de valoración (orientativo) · valor esperado', as_of: null, currency: 'USD', publishable: false },
                NADA: { value: null, source: null, label: 'Sin valor justo' },
                RARO: { value: 10, source: 'inventado', label: 'x' },
                NEG: { value: -5, source: 'motor', label: 'Motor de valoración · valor esperado' },
            },
        });
        assert.deepEqual(Object.keys(out).sort(), ['POOL', 'UBER']);
        assert.equal(out.POOL.label, 'Tesis publicada v3');
        assert.equal(out.UBER.publishable, false);
    });

    it('respuesta rota o vacía no rompe: mapa vacío', () => {
        assert.deepEqual(mapFairValues(null), {});
        assert.deepEqual(mapFairValues({ items: [] }), {});
    });

    it('margen frente al precio solo con la MISMA divisa', () => {
        const fair = { value: 120, source: 'motor', label: 'Motor de valoración · valor esperado', asOf: null, currency: 'USD', publishable: true } as const;
        assert.equal(fairValueGapPercent(100, 'USD', fair), 20);
        assert.equal(fairValueGapPercent(100, 'usd', fair), 20);
        assert.equal(fairValueGapPercent(100, 'GBX', fair), null, 'peniques frente a dólares: no se mezcla');
        assert.equal(fairValueGapPercent(null, 'USD', fair), null);
        assert.equal(fairValueGapPercent(0, 'USD', fair), null);
        assert.equal(fairValueGapPercent(100, 'USD', null), null);
        assert.equal(fairValueGapPercent(100, 'USD', { ...fair, publishable: false }), null, 'orientativo: cifra etiquetada, sin potencial');
    });
});

describe('nivel DCA por posición', () => {
    it('mapea el estado del motor por ticker y marca el mes en formación', () => {
        const out = mapDcaSignals({
            items: [
                { symbol: 'pool', state: { level: 4, label: '4X DCA', status: 'forming', signal_date: '2026-10-26', color: '#B400FF', fg: '#FFFFFF' } },
                { symbol: 'AAPL', state: { level: 1, label: '1X DCA', status: 'confirmed', signal_date: '2026-09-30' } },
                { symbol: 'HIMS', state: null },
            ],
        });
        assert.ok(out);
        assert.deepEqual(Object.keys(out).sort(), ['AAPL', 'POOL']);
        assert.equal(dcaLevelText(out.POOL), '4X DCA (provisional)');
        assert.equal(dcaLevelText(out.AAPL), '1X DCA');
        assert.equal(dcaLevelText(out.HIMS), NO_DCA_LEVEL);
    });

    it('sin motor DCA (endpoint ausente o respuesta inválida) degrada a «Sin nivel»', () => {
        assert.equal(mapDcaSignals(null), null);
        assert.equal(mapDcaSignals({ detail: 'Not Found' }), null);
        assert.equal(dcaLevelText(null), 'Sin nivel');
    });
});

describe('cableado en Cartera e Inicio', () => {
    const action = readFileSync('lib/actions/holding-signals.actions.ts', 'utf8');
    const holdings = readFileSync('components/portfolio/PortfolioHoldings.tsx', 'utf8');
    const home = readFileSync('components/PersonalizedOverview.tsx', 'utf8');

    it('una petición por lote para el valor justo y el endpoint del motor DCA, cada una degrada sola', () => {
        assert.match(action, /\/api\/valuation\/fair-value\?tickers=/);
        assert.match(action, /\/api\/watchlist\/dca-signals/);
        assert.match(action, /Promise\.allSettled/);
    });

    it('la tabla de posiciones y el inicio pintan nivel DCA y valor justo', () => {
        // i18n: la cabecera vive en messages/<locale>/portfolio.json.
        assert.match(holdings, /portfolio\.holdings\.colDcaFair/);
        const portfolioEs = JSON.parse(readFileSync('lib/i18n/messages/es/portfolio.json', 'utf8'));
        assert.equal(portfolioEs.holdings.colDcaFair, 'DCA · Valor justo');
        assert.match(holdings, /<DcaLevelChip symbol=\{holding\.symbol\}/);
        assert.match(holdings, /<FairValueLine symbol=\{holding\.symbol\}/);
        assert.match(home, /<DcaLevelChip symbol=\{h\.symbol\}/);
        assert.match(home, /<HomeFairValueHint holding=\{h\}/);
    });
});

describe('señales de la posición en inglés', () => {
    it('nivel DCA: «No level» y recortes en inglés; el español no cambia', () => {
        const trim = { level: -1, label: 'RECORTE LIGERO', forming: true, signalDate: null, color: null, fg: null };
        const buy = { level: 3, label: '3X DCA', forming: false, signalDate: null, color: null, fg: null };
        assert.equal(dcaLevelText(null, 'en'), 'No level');
        assert.equal(dcaLevelText(trim, 'en'), 'LIGHT TRIM (provisional)');
        assert.equal(dcaLevelText(buy, 'en'), '3X DCA');
        assert.equal(dcaLevelText(trim), 'RECORTE LIGERO (provisional)');
        assert.equal(dcaLevelText(null, 'es'), 'Sin nivel');
    });

    it('fuente del valor justo en inglés; el español no cambia', () => {
        assert.equal(fairValueLabelText('Tesis publicada v3 (antigua)', 'en'), 'Published thesis v3 (old)');
        assert.equal(fairValueLabelText('Tesis publicada v12', 'en'), 'Published thesis v12');
        // Etiquetas reales del backend tras #6194: base + « · valor esperado» + sufijos.
        assert.equal(fairValueLabelText('Motor de valoración · valor esperado', 'en'), 'Valuation engine · expected value');
        assert.equal(fairValueLabelText('Motor de valoración (orientativo) · valor esperado', 'en'), 'Valuation engine (indicative) · expected value');
        assert.equal(fairValueLabelText('Motor de valoración · valor esperado · con inputs estimados', 'en'), 'Valuation engine · expected value · with estimated inputs');
        assert.equal(fairValueLabelText('Motor de valoración (orientativo) · valor esperado · con avisos del modelo', 'en'), 'Valuation engine (indicative) · expected value · with model warnings');
        assert.equal(fairValueLabelText('Motor de valoración · valor esperado · DCF', 'en'), 'Valuation engine · expected value · DCF');
        // En español la etiqueta pasa tal cual.
        assert.equal(fairValueLabelText('Motor de valoración · valor esperado', 'es'), 'Motor de valoración · valor esperado');
        // Etiquetas viejas del motor (anteriores a #6194) siguen traduciéndose.
        assert.equal(fairValueLabelText('Motor de valoración (orientativo)', 'en'), 'Valuation engine (indicative)');
        assert.equal(fairValueLabelText('Motor de valoración', 'en'), 'Valuation engine');
        assert.equal(fairValueLabelText('Valor justo', 'en'), 'Fair value');
        assert.equal(fairValueLabelText('Otra cosa', 'en'), 'Otra cosa');
        assert.equal(fairValueLabelText('Tesis publicada v3 (antigua)'), 'Tesis publicada v3 (antigua)');
    });
});
