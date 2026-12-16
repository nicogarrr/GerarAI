import { describe, expect, it } from 'vitest';

import {
    analistaCritico,
    detectorExpectativas,
    resumenDiario,
    sellarRegistro,
    sha256Hex,
    verificarHistorial,
} from '@/lib/diferenciadores/tesis';

describe('resumenDiario', () => {
    it('revisiones vencidas y sesgo de confianza', () => {
        const r = resumenDiario([
            { id: '1', ticker: 'AAA', fecha: '2026-01-01', accion: 'comprar', confianza: 0.9, acierto: false, rentabilidad: -0.1 },
            { id: '2', ticker: 'BBB', fecha: '2026-01-01', accion: 'comprar', confianza: 0.8, acierto: true, rentabilidad: 0.2 },
            { id: '3', ticker: 'CCC', fecha: '2026-01-01', accion: 'mantener', confianza: 0.6, revisarEl: '2026-06-01' },
        ], '2026-12-14');
        expect(r.estado).toBe('ok');
        expect(r.revisionesVencidas).toEqual(['3']);
        expect(r.tasaAcierto).toBeCloseTo(0.5);
        expect(r.sesgoConfianza).toBeCloseTo(0.35);
        expect(r.rentabilidadMedia).toBeCloseTo(0.05);
    });

    it('diario vacío: sin_datos', () => {
        expect(resumenDiario([], '2026-12-14').estado).toBe('sin_datos');
    });
});

describe('analistaCritico', () => {
    it('caza supuestos sin fuente, sin riesgos y margen estrecho', () => {
        const c = analistaCritico({
            ticker: 'AAA',
            supuestos: [{ texto: 'crece 20 %', conFuente: false }],
            valorEstimado: 105,
            precio: 100,
            riesgos: [],
        }, '2026-12-14');
        const codigos = c.hallazgos.map((h) => h.codigo);
        expect(codigos).toContain('supuestos_sin_fuente');
        expect(codigos).toContain('sin_riesgos');
        expect(codigos).toContain('margen_estrecho');
        expect(c.completitud).toBeLessThan(60);
    });

    it('tesis completa: sin hallazgos altos y completitud alta', () => {
        const c = analistaCritico({
            ticker: 'AAA',
            supuestos: [{ texto: 'margen estable', conFuente: true }],
            valorEstimado: 150,
            precio: 100,
            pesoEnCartera: 0.05,
            riesgos: ['competencia'],
            condicionSalida: 'si el margen cae bajo el 10 %',
            ultimaRevision: '2026-12-01',
        }, '2026-12-14');
        expect(c.hallazgos).toEqual([]);
        expect(c.completitud).toBe(100);
    });

    it('tesis vacía: sin_datos, no un suspenso inventado', () => {
        expect(analistaCritico({ ticker: 'X', supuestos: [], riesgos: [] }, '2026-12-14').estado).toBe('sin_datos');
    });
});

describe('detectorExpectativas', () => {
    it('precio bajo frente a FCF: crecimiento implícito bajo u holgado', () => {
        const r = detectorExpectativas({ valorMercado: 1000, fcfActual: 100, tasaDescuento: 0.09 });
        expect(r.estado).toBe('ok');
        expect(r.crecimientoImplicito).not.toBeNull();
        expect(r.crecimientoImplicito as number).toBeLessThan(0.05);
    });

    it('precio exigente frente a histórico: veredicto exigente', () => {
        const r = detectorExpectativas({
            valorMercado: 5000, fcfActual: 100, tasaDescuento: 0.09, crecimientoHistorico: 0.05,
        });
        expect(r.veredicto).toBe('exigente');
        expect(r.crecimientoImplicito as number).toBeGreaterThan(0.1);
    });

    it('el porcentaje del detalle usa coma en ES y punto en EN', () => {
        const entrada = { valorMercado: 5000, fcfActual: 100, tasaDescuento: 0.09 };
        expect(detectorExpectativas(entrada, 'es').detalle).toMatch(/FCF del \d+,\d % anual/);
        expect(detectorExpectativas(entrada, 'en').detalle).toMatch(/FCF growth of \d+\.\d% a year/);
    });

    it('FCF negativo o ausente: sin_datos', () => {
        expect(detectorExpectativas({ valorMercado: 1000, fcfActual: -5, tasaDescuento: 0.09 }).estado).toBe('sin_datos');
        expect(detectorExpectativas({ valorMercado: 0, fcfActual: 100, tasaDescuento: 0.09 }).estado).toBe('sin_datos');
    });
});

describe('historial verificable', () => {
    it('sha256 coincide con el vector conocido de "abc"', () => {
        expect(sha256Hex('abc')).toBe(
            'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
        );
        expect(sha256Hex('')).toBe(
            'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        );
    });

    it('cadena íntegra verifica; edición antigua se detecta en su índice', () => {
        const a = sellarRegistro('tesis AAA v1', '2026-01-01', null);
        const b = sellarRegistro('compra AAA', '2026-02-01', a);
        const c = sellarRegistro('revisión AAA', '2026-03-01', b);
        expect(verificarHistorial([a, b, c])).toEqual({ valido: true, total: 3, primerFallo: null });
        const manipulado = { ...a, contenido: 'tesis AAA v1 (editada después)' };
        const v = verificarHistorial([manipulado, b, c]);
        expect(v.valido).toBe(false);
        expect(v.primerFallo).toBe(0);
    });
});
