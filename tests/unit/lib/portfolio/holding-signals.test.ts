// @vitest-environment node
// NOTA: las funciones de nivel DCA (mapDcaSignals, dcaLevelText) pertenecen a la
// zona congelada DCA y no se ejercitan aquí a propósito.
import { describe, expect, it } from 'vitest';
import { fairValueCoverage, fairValueGapAbsenceReason, fairValueGapPercent, fairValueLabelText, mapFairValueAbsences, mapFairValues, type HoldingFairValue } from '@/lib/portfolio/holding-signals';

describe('mapFairValues', () => {
    it('mapea lecturas válidas a mayúsculas con su procedencia', () => {
        const out = mapFairValues({
            items: {
                san: { value: 5.2, source: 'tesis', label: 'Tesis', as_of: '2026-10-01', currency: 'EUR', publishable: true },
            },
        });
        expect(out.SAN).toEqual({ value: 5.2, source: 'tesis', label: 'Tesis', asOf: '2026-10-01', currency: 'EUR', publishable: true });
    });

    it('descarta valores no positivos, no finitos o fuentes desconocidas: nunca se inventa un valor justo', () => {
        const out = mapFairValues({
            items: {
                A: { value: 0, source: 'tesis' },
                B: { value: -3, source: 'motor' },
                C: { value: NaN, source: 'motor' },
                D: { value: Infinity, source: 'motor' },
                E: { value: 10, source: 'chatgpt' },
                F: { value: 'diez', source: 'tesis' },
                G: 'no es un objeto',
            },
        });
        expect(out).toEqual({});
    });

    it('etiqueta por defecto «Valor justo» y publishable solo si es true explícito', () => {
        const out = mapFairValues({ items: { REP: { value: 12, source: 'motor_orientativo' } } });
        expect(out.REP).toMatchObject({ label: 'Valor justo', asOf: null, currency: null, publishable: false });
    });

    it('una respuesta sin items devuelve mapa vacío', () => {
        expect(mapFairValues(null)).toEqual({});
        expect(mapFairValues({ items: 'no' })).toEqual({});
    });
});

describe('mapFairValueAbsences', () => {
    it('conserva el motivo de la ausencia para cualquier perfil sin cifra', () => {
        const out = mapFairValueAbsences({
            items: {
                // Holding canadiense/OTC sin tesis ni corrida utilizable.
                NORTE: { value: null, source: null, label: 'Sin valor justo', reason: 'No hay tesis publicada y no hay ninguna valoración del motor guardada para esta empresa.', missing_inputs: [], as_of: null },
                // Extremo no publicable en cuarentena: sin cifra, con motivo.
                EXTREMA: { value: null, source: null, label: 'Sin valor justo', reason: 'Valoración en cuarentena: cifra no publicable fuera de la banda de plausibilidad 0,2x–5x frente al precio.', quarantined: true },
                // Inputs que faltan hoy.
                HUECO: { value: null, label: 'Sin valor justo', reason: 'Faltan estados financieros recientes.', missing_inputs: ['financial_statements', 42, ''] },
            },
        });
        expect(out.NORTE.reason).toContain('No hay tesis publicada');
        expect(out.EXTREMA.quarantined).toBe(true);
        expect(out.HUECO.missingInputs).toEqual(['financial_statements']);
    });

    it('una cifra presente nunca es ausencia y sin motivo no se inventa texto', () => {
        const out = mapFairValueAbsences({
            items: {
                CONVALOR: { value: 50, source: 'motor_orientativo', label: 'Motor de valoración (orientativo)', reason: null },
                MUDA: { value: null },
                ROTA: 'no es un objeto',
            },
        });
        expect(out).toEqual({});
    });

    it('la ausencia no suma como orientativa en la cobertura', () => {
        const coverage = fairValueCoverage(
            [{ symbol: 'NORTE', quantity: 10 }, { symbol: 'CONVALOR', quantity: 5 }],
            { CONVALOR: { value: 50, source: 'motor_orientativo', label: 'Motor', asOf: null, currency: 'USD', publishable: false } },
        );
        expect(coverage).toEqual({ withFairValue: 0, withValue: 1, total: 2, missing: ['CONVALOR', 'NORTE'], indicative: ['CONVALOR'] });
    });
});

describe('fairValueLabelText', () => {
    it('traduce la tesis publicada con y sin «(antigua)»', () => {
        expect(fairValueLabelText('Tesis publicada v3 (antigua)', 'en')).toBe('Published thesis v3 (old)');
        expect(fairValueLabelText('Tesis publicada v12', 'en')).toBe('Published thesis v12');
    });

    it('la etiqueta canónica esperado/base es la misma en cartera que en ficha y memo', () => {
        expect(fairValueLabelText('Tesis publicada v3 · valor esperado', 'en')).toBe('Published thesis v3 · expected value');
        expect(fairValueLabelText('Tesis publicada v2 (antigua) · escenario base', 'en')).toBe('Published thesis v2 (old) · base scenario');
        expect(fairValueLabelText('Motor de valoración (orientativo) · escenario base', 'en')).toBe('Valuation engine (indicative) · base scenario');
        expect(fairValueLabelText('Tesis publicada v3 · valor esperado', 'es')).toBe('Tesis publicada v3 · valor esperado');
    });

    it('traduce las etiquetas reales del motor tras #6194: base + « · valor esperado»', () => {
        expect(fairValueLabelText('Motor de valoración · valor esperado', 'en')).toBe('Valuation engine · expected value');
        expect(fairValueLabelText('Motor de valoración (orientativo) · valor esperado', 'en')).toBe('Valuation engine (indicative) · expected value');
    });

    it('sufijos fijos se traducen y el método (texto libre) pasa tal cual', () => {
        expect(fairValueLabelText('Motor de valoración · valor esperado · con inputs estimados', 'en')).toBe('Valuation engine · expected value · with estimated inputs');
        expect(fairValueLabelText('Motor de valoración (orientativo) · valor esperado · con avisos del modelo', 'en')).toBe('Valuation engine (indicative) · expected value · with model warnings');
        expect(fairValueLabelText('Motor de valoración · valor esperado · DCF', 'en')).toBe('Valuation engine · expected value · DCF');
    });

    it('etiquetas viejas del motor y textos fijos siguen traduciéndose; lo desconocido pasa tal cual', () => {
        expect(fairValueLabelText('Motor de valoración', 'en')).toBe('Valuation engine');
        expect(fairValueLabelText('Motor de valoración (orientativo)', 'en')).toBe('Valuation engine (indicative)');
        expect(fairValueLabelText('Valor justo', 'en')).toBe('Fair value');
        expect(fairValueLabelText('Sin valor justo', 'en')).toBe('No fair value');
        expect(fairValueLabelText('Otra cosa', 'en')).toBe('Otra cosa');
    });

    it('en español la etiqueta pasa tal cual', () => {
        expect(fairValueLabelText('Motor de valoración · valor esperado', 'es')).toBe('Motor de valoración · valor esperado');
        expect(fairValueLabelText('Tesis publicada v3', 'es')).toBe('Tesis publicada v3');
    });
});

describe('fairValueGapPercent', () => {
    const fair: HoldingFairValue = { value: 6, source: 'tesis', label: 'Tesis', asOf: null, currency: 'EUR', publishable: true };

    it('positivo cuando el valor justo supera al precio (margen al alza)', () => {
        expect(fairValueGapPercent(5, 'EUR', fair)).toBe(20);
    });
    it('negativo cuando el precio supera al valor justo', () => {
        expect(fairValueGapPercent(7.5, 'EUR', fair)).toBe(-20);
    });
    it('la comparación de divisa no distingue mayúsculas', () => {
        expect(fairValueGapPercent(5, 'eur', fair)).toBe(20);
    });
    it('Londres en peniques se compara en libras, nunca GBp como GBP', () => {
        // Valor justo 15 £; cotización 1.200 GBp = 12 £ -> (15 - 12) / 12 = 25 %.
        const gbp: HoldingFairValue = { ...fair, value: 15, currency: 'GBP' };
        expect(fairValueGapPercent(1200, 'GBp', gbp)).toBeCloseTo(25);
        expect(fairValueGapPercent(1200, 'GBX', gbp)).toBeCloseTo(25);
        expect(fairValueGapPercent(12, 'GBP', gbp)).toBeCloseTo(25);
        expect(fairValueGapPercent(12, 'GBP', { ...gbp, currency: 'GBp' })).toBeNull();
    });
    it.each([
        ['divisas distintas (nunca se mezclan)', 5, 'USD'],
        ['divisa del precio ausente', 5, null],
        ['precio 0', 0, 'EUR'],
        ['precio negativo', -5, 'EUR'],
        ['precio NaN', NaN, 'EUR'],
    ])('devuelve null con %s', (_e, price, currency) => {
        expect(fairValueGapPercent(price, currency, fair)).toBeNull();
    });
    it('fuera de la banda 0,2x-5x no publica potencial (PRM +2.606 %, AMD a 0,11x)', () => {
        expect(fairValueGapPercent(10, 'EUR', { ...fair, value: 270.6 })).toBeNull();
        expect(fairValueGapPercent(100, 'EUR', { ...fair, value: 11 })).toBeNull();
        // Bordes incluidos: 5x = +400 %, 0,2x = -80 %.
        expect(fairValueGapPercent(10, 'EUR', { ...fair, value: 50 })).toBeCloseTo(400);
        expect(fairValueGapPercent(50, 'EUR', { ...fair, value: 10 })).toBeCloseTo(-80);
    });
    it('valor orientativo (no publicable): sin potencial, aunque la cifra exista', () => {
        expect(fairValueGapPercent(5, 'EUR', { ...fair, publishable: false })).toBeNull();
        expect(fairValueGapPercent(5, 'EUR', { ...fair, source: 'motor_orientativo', publishable: false })).toBeNull();
    });
    it('sin valor justo o sin divisa del valor justo: null', () => {
        expect(fairValueGapPercent(5, 'EUR', null)).toBeNull();
        expect(fairValueGapPercent(5, 'EUR', { ...fair, currency: null })).toBeNull();
    });
});

describe('banda de cordura del valor justo (plausibility_warning)', () => {
    it('mapea el aviso del backend con ratio y banda; sin mensaje no se inventa', () => {
        const out = mapFairValues({
            items: {
                BN: {
                    value: 16.55, source: 'motor', label: 'Motor de valoración · valor esperado · fuera de banda de plausibilidad',
                    currency: 'USD', publishable: true,
                    plausibility_warning: { code: 'fair_value_far_from_price', message_es: 'Valor justo a 0,18x el precio', ratio_to_price: 0.18, band: [0.2, 5] },
                },
                BABA: { value: 200, source: 'motor', currency: 'USD', publishable: true, plausibility_warning: { ratio_to_price: 9 } },
                ASTS: { value: 10, source: 'tesis', currency: 'USD', publishable: true, plausibility_warning: { message_es: '  fuera  ', ratio_to_price: 'x', band: [5, 0.2] } },
            },
        });
        expect(out.BN.plausibilityWarning).toEqual({ message: 'Valor justo a 0,18x el precio', ratioToPrice: 0.18, band: [0.2, 5] });
        expect(out.BABA.plausibilityWarning).toBeUndefined();
        expect(out.ASTS.plausibilityWarning).toEqual({ message: 'fuera', ratioToPrice: null, band: null });
    });

    it('fuera de banda no publica potencial aunque el precio de pantalla caiga dentro', () => {
        const fair: HoldingFairValue = {
            value: 40, source: 'motor', label: 'Motor', asOf: null, currency: 'EUR', publishable: true,
            plausibilityWarning: { message: 'fuera', ratioToPrice: 8, band: [0.2, 5] },
        };
        expect(fairValueGapPercent(20, 'EUR', fair)).toBeNull();
        expect(fairValueGapPercent(20, 'EUR', { ...fair, plausibilityWarning: undefined })).toBe(100);
    });

    it('el sufijo de banda se traduce en inglés para motor y tesis', () => {
        expect(fairValueLabelText('Motor de valoración · valor esperado · fuera de banda de plausibilidad', 'en'))
            .toBe('Valuation engine · expected value · outside plausibility band');
        expect(fairValueLabelText('Tesis publicada v3 · fuera de banda de plausibilidad', 'en'))
            .toBe('Published thesis v3 · outside plausibility band');
    });
});

describe('fairValueCoverage: solo publicables en el numerador', () => {
    const fv = (over: Partial<HoldingFairValue>): HoldingFairValue => ({
        value: 10, source: 'motor', label: 'Motor', asOf: null, currency: 'EUR', publishable: true, ...over,
    });
    it('orientativo y extremo fuera de banda no suman como publicado (1 de 7, no 3 de 7)', () => {
        const holdings = ['A', 'B', 'C', 'D', 'E', 'F', 'G'].map((symbol) => ({ symbol, quantity: 1 }));
        const out = fairValueCoverage(holdings, {
            A: fv({}),
            B: fv({ source: 'motor_orientativo', publishable: false }),
            C: fv({ plausibilityWarning: { message: 'fuera de banda', ratioToPrice: 27, band: [0.2, 5] } }),
        });
        expect(out.withFairValue).toBe(1);
        expect(out.withValue).toBe(3);
        expect(out.total).toBe(7);
        expect(out.indicative).toEqual(['B', 'C']);
        expect(out.withFairValue + out.missing.length).toBe(out.total);
    });
    it('un corto cuenta en el denominador y una fila cerrada (cantidad 0) no', () => {
        const out = fairValueCoverage(
            [{ symbol: 'A', quantity: -5 }, { symbol: 'B', quantity: 0 }, { symbol: 'A', quantity: 2 }],
            { A: fv({}) },
        );
        expect(out).toEqual({ withFairValue: 1, withValue: 1, total: 1, missing: [], indicative: [] });
    });
    it('tesis antigua (stale): sin potencial, como en la ficha', () => {
        expect(fairValueGapPercent(10, 'EUR', fv({ value: 15, stale: true }))).toBeNull();
    });
    it('tesis antigua (stale) tampoco suma en la cobertura: no es 1 de 7 vigente', () => {
        const holdings = ['A', 'B', 'C', 'D', 'E', 'F', 'G'].map((symbol) => ({ symbol, quantity: 1 }));
        const out = fairValueCoverage(holdings, { A: fv({ stale: true }) });
        expect(out.withFairValue).toBe(0);
        expect(out.withValue).toBe(1);
        expect(out.total).toBe(7);
        expect(out.indicative).toEqual(['A']);
        expect(out.withFairValue + out.missing.length).toBe(out.total);
    });
});

describe('fairValueGapAbsenceReason: la fila dice por qué no hay margen', () => {
    const fair: HoldingFairValue = { value: 6, source: 'tesis', label: 'Tesis', asOf: null, currency: 'EUR', publishable: true };

    it('con margen publicado no hay motivo; sin valor justo tampoco', () => {
        expect(fairValueGapAbsenceReason(5, 'EUR', fair)).toBeNull();
        expect(fairValueGapAbsenceReason(5, 'EUR', null)).toBeNull();
    });
    it.each([
        ['indicative', 5, 'EUR', { ...fair, publishable: false }],
        ['indicative', 5, 'EUR', { ...fair, source: 'motor_orientativo' as const }],
        ['stale', 5, 'EUR', { ...fair, stale: true }],
        ['currency', 5, 'USD', fair],
        ['currency', 5, null, fair],
        ['currency', 5, 'EUR', { ...fair, currency: null }],
        ['no-price', null, 'EUR', fair],
        ['no-price', 0, 'EUR', fair],
        ['out-of-band', 10, 'EUR', { ...fair, value: 270.6 }],
        ['out-of-band', 100, 'EUR', { ...fair, value: 11 }],
        ['out-of-band', 20, 'EUR', { ...fair, value: 40, plausibilityWarning: { message: 'fuera', ratioToPrice: 8, band: [0.2, 5] as [number, number] } }],
    ])('%s coincide con la puerta que retiene el margen', (reason, price, currency, value) => {
        expect(fairValueGapPercent(price, currency, value)).toBeNull();
        expect(fairValueGapAbsenceReason(price, currency, value)).toBe(reason);
    });
    it('peniques comparables en libras no son motivo de divisa', () => {
        const gbp: HoldingFairValue = { ...fair, value: 15, currency: 'GBP' };
        expect(fairValueGapAbsenceReason(1200, 'GBp', gbp)).toBeNull();
        expect(fairValueGapAbsenceReason(12, 'GBP', { ...gbp, currency: 'GBp' })).toBe('currency');
    });
});
