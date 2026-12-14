import { describe, expect, it } from 'vitest';

import {
    buscarEnBiblioteca,
    duplicadosBiblioteca,
    evaluarDirectivos,
    mapaDependencias,
    radarFundamentales,
} from '@/lib/diferenciadores/empresa';

describe('mapaDependencias', () => {
    it('exposición directa e indirecta y concentración de cliente', () => {
        const m = mapaDependencias({ AAA: 0.6, BBB: 0.4 }, [
            { de: 'AAA', hacia: 'CCC', tipo: 'cliente', peso: 0.5 },
            { de: 'BBB', hacia: 'CCC', tipo: 'proveedor', peso: 0.1 },
            { de: 'ZZZ', hacia: 'CCC', tipo: 'cliente', peso: 0.9 },
        ]);
        expect(m.estado).toBe('ok');
        const ccc = m.exposicion.find((e) => e.ticker === 'CCC');
        expect(ccc?.directa).toBe(0);
        expect(ccc?.indirecta).toBeCloseTo(0.6 * 0.5 + 0.4 * 0.1);
        expect(m.concentraciones).toHaveLength(1);
        expect(m.concentraciones[0].de).toBe('AAA');
    });

    it('cartera vacía: sin_datos', () => {
        expect(mapaDependencias({}, []).estado).toBe('sin_datos');
    });
});

describe('radarFundamentales', () => {
    it('empresa sólida puntúa alto y sin alertas', () => {
        const r = radarFundamentales({
            ticker: 'AAA', crecimientoIngresos: 0.15, margenOperativo: 0.3,
            roce: 0.2, deudaNetaEbitda: 0.5, conversionFcf: 1.1, dilucion: 0,
        });
        expect(r.estado).toBe('ok');
        expect(r.puntuacion as number).toBeGreaterThan(75);
        expect(r.alertas).toEqual([]);
    });

    it('alertas duras de deuda, caja y dilución', () => {
        const r = radarFundamentales({
            ticker: 'BBB', crecimientoIngresos: -0.1, margenOperativo: 0.05,
            deudaNetaEbitda: 6, conversionFcf: 0.2, dilucion: 0.08,
        });
        expect(r.alertas).toContain('deuda_alta');
        expect(r.alertas).toContain('beneficio_sin_caja');
        expect(r.alertas).toContain('dilucion_alta');
        expect(r.alertas).toContain('ingresos_en_caida');
    });

    it('menos de 3 factores: sin puntuación fingida', () => {
        const r = radarFundamentales({ ticker: 'CCC', margenOperativo: 0.2 });
        expect(r.estado).toBe('sin_datos');
        expect(r.puntuacion).toBeNull();
    });
});

describe('biblioteca', () => {
    const docs = [
        { id: '1', titulo: 'Tesis Inditex', texto: 'El margen de Inditex aguanta. Inditex crece.', ticker: 'ITX', etiquetas: ['tesis'] },
        { id: '2', titulo: 'Carta anual', texto: 'Hablamos de valoración y margen de seguridad.', etiquetas: ['carta'] },
        { id: '3', titulo: 'Tesis Inditex', texto: 'El margen de Inditex aguanta. Inditex crece.', ticker: 'ITX' },
    ];

    it('busca sin acentos, título pesa más, filtro por etiqueta', () => {
        const r = buscarEnBiblioteca(docs, 'valoracion');
        expect(r.map((x) => x.id)).toEqual(['2']);
        const porTitulo = buscarEnBiblioteca(docs, 'inditex');
        expect(porTitulo[0].relevancia).toBeGreaterThan(3);
        expect(buscarEnBiblioteca(docs, 'margen', { etiqueta: 'carta' }).map((x) => x.id)).toEqual(['2']);
        expect(buscarEnBiblioteca(docs, 'criptomonedas')).toEqual([]);
    });

    it('detecta duplicados exactos', () => {
        expect(duplicadosBiblioteca(docs)).toEqual([['1', '3']]);
    });
});

describe('evaluarDirectivos', () => {
    it('participación y compras propias: alineación alta con señales', () => {
        const r = evaluarDirectivos([
            { nombre: 'Ana', cargo: 'CEO', antiguedadAnios: 8, participacion: 0.02, comprasNetasAnio: 50000 },
        ]);
        expect(r.estado).toBe('ok');
        expect(r.alineacion as number).toBeGreaterThan(80);
        expect(r.senales.join(' ')).toContain('participación relevante');
    });

    it('ventas y retribución alta frente a beneficio: señales de alerta', () => {
        const r = evaluarDirectivos([
            {
                nombre: 'Luis', cargo: 'CEO', antiguedadAnios: 0.5,
                comprasNetasAnio: -200000, retribucion: 5_000_000, beneficioNetoEmpresa: 100_000_000,
            },
        ]);
        expect(r.senales.join(' ')).toContain('vende acciones propias');
        expect(r.senales.join(' ')).toContain('retribución alta');
    });

    it('sin datos observables: sin_datos', () => {
        expect(evaluarDirectivos([{ nombre: 'X', cargo: 'CEO' }]).estado).toBe('sin_datos');
        expect(evaluarDirectivos([]).estado).toBe('sin_datos');
    });
});
