/**
 * Lectura común de Mercados/Hoy/Resúmenes/Macro/Cripto: as-of único o
 * mixto declarado, conversión FX en las dos direcciones, conteos que
 * suman y densidad del resumen por nivel.
 * Ejecución: node --experimental-strip-types --test scripts/mercado-lectura.test.ts
 */
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
// @ts-expect-error TS5097: la extensión explícita la exige node --experimental-strip-types.
import { coverageCounts, fxConversionExample, resumenNivel, summarizeAsOf } from '../lib/market/mercado-lectura.ts';

describe('as-of único o mixto declarado', () => {
    it('sin fechas no se inventa ninguna', () => {
        assert.deepEqual(summarizeAsOf([]), { kind: 'none', dates: [] });
        assert.deepEqual(summarizeAsOf([null, undefined, '']), { kind: 'none', dates: [] });
    });

    it('una sola fecha repetida es as-of único', () => {
        assert.deepEqual(summarizeAsOf(['2026-12-15', '2026-12-15']), {
            kind: 'single', dates: ['2026-12-15'], date: '2026-12-15',
        });
    });

    it('fechas distintas se declaran mixtas con su rango, ordenadas', () => {
        const mixed = summarizeAsOf(['2026-12-15', '2026-12-11', '2026-12-14', null]);
        assert.equal(mixed.kind, 'mixed');
        if (mixed.kind === 'mixed') {
            assert.equal(mixed.earliest, '2026-12-11');
            assert.equal(mixed.latest, '2026-12-15');
            assert.deepEqual(mixed.dates, ['2026-12-11', '2026-12-14', '2026-12-15']);
        }
    });
});

describe('conversión FX en las dos direcciones', () => {
    it('EUR/USD 1,25: 100 EUR son 125 USD y 100 USD son 80 EUR', () => {
        assert.deepEqual(fxConversionExample(1.25), { base100InQuote: 125, quote100InBase: 80 });
    });

    it('sin tipo válido no hay ejemplo', () => {
        for (const bad of [null, undefined, 0, -1.1, Number.NaN, Number.POSITIVE_INFINITY]) {
            assert.equal(fxConversionExample(bad), null);
        }
    });
});

describe('conteos que suman', () => {
    it('con dato + sin dato = total', () => {
        const counts = coverageCounts([{ ok: true }, { ok: false }, { ok: true }], (i) => i.ok);
        assert.deepEqual(counts, { total: 3, withData: 2, withoutData: 1 });
        assert.equal(counts.withData + counts.withoutData, counts.total);
    });
});

describe('resumen diario por nivel', () => {
    it('Simple: llano primero y detalle plegado, sin conteos densos', () => {
        assert.deepEqual(resumenNivel('principiante'), {
            plain: true, counts: false, detailOpen: false, fullAsOf: false,
        });
    });

    it('Intermedio: conteos y detalle a la vista, sin llano repetido', () => {
        assert.deepEqual(resumenNivel('intermedio'), {
            plain: false, counts: true, detailOpen: true, fullAsOf: false,
        });
    });

    it('Experto: conteos, detalle y as-of completo', () => {
        assert.deepEqual(resumenNivel('avanzado'), {
            plain: false, counts: true, detailOpen: true, fullAsOf: true,
        });
    });
});
