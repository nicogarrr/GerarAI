import { describe, expect, it } from 'vitest';

import { isDiferenciadoresP13Enabled } from '@/lib/config/diferenciadores';
import {
    gemeloFinanciero,
    indicePersonal,
    informeMensual,
    simuladorPasado,
} from '@/lib/diferenciadores/cartera';

describe('flag P13', () => {
    it('encendido por defecto; solo se apaga explícitamente (kill-switch)', () => {
        expect(isDiferenciadoresP13Enabled({})).toBe(true);
        expect(isDiferenciadoresP13Enabled({ DIFERENCIADORES_P13_ENABLED: '1' })).toBe(true);
        expect(isDiferenciadoresP13Enabled({ DIFERENCIADORES_P13_ENABLED: ' 0 ' })).toBe(false);
        expect(isDiferenciadoresP13Enabled({ DIFERENCIADORES_P13_ENABLED: 'off' })).toBe(false);
    });
});

describe('gemeloFinanciero', () => {
    const posiciones = [
        { ticker: 'AAA', valor: 600, sector: 'tech', pesoObjetivo: 0.5 },
        { ticker: 'BBB', valor: 400, sector: 'salud', pesoObjetivo: 0.5 },
    ];

    it('pesos, desviaciones y rebalanceo sin dinero nuevo', () => {
        const g = gemeloFinanciero(posiciones);
        expect(g.estado).toBe('ok');
        expect(g.valorTotal).toBe(1000);
        expect(g.pesos.AAA).toBeCloseTo(0.6);
        expect(g.desviaciones[0].ticker).toBe('AAA');
        const suma = g.rebalanceo.reduce((s, r) => s + r.importe, 0);
        expect(suma).toBeCloseTo(0);
        expect(g.rebalanceo.find((r) => r.ticker === 'AAA')?.importe).toBeCloseTo(-100);
    });

    it('escenario por sector y general: contribución ordenada por caída', () => {
        const g = gemeloFinanciero(posiciones, [
            { nombre: 'crisis tech', choquesPorSector: { tech: -0.5 }, choqueGeneral: -0.1 },
        ]);
        const esc = g.escenarios[0];
        expect(esc.valorDespues).toBeCloseTo(1000 - 300 - 40);
        expect(esc.contribuciones[0].ticker).toBe('AAA');
    });

    it('sin posiciones válidas: sin_datos, no cifras inventadas', () => {
        expect(gemeloFinanciero([]).estado).toBe('sin_datos');
        expect(gemeloFinanciero([{ ticker: 'X', valor: 0 }]).estado).toBe('sin_datos');
    });

    it('objetivos que no suman 1: no se inventa rebalanceo', () => {
        const g = gemeloFinanciero([
            { ticker: 'AAA', valor: 600, pesoObjetivo: 0.5 },
            { ticker: 'BBB', valor: 400 },
        ]);
        expect(g.rebalanceo).toEqual([]);
        expect(g.desviaciones).toHaveLength(1);
    });
});

describe('simuladorPasado', () => {
    const serie = [
        { fecha: '2024-01-01', precio: 100 },
        { fecha: '2024-07-01', precio: 50 },
        { fecha: '2025-01-01', precio: 100 },
    ];

    it('aportación única: compra y aguanta', () => {
        const r = simuladorPasado(serie, 1000, 0);
        expect(r.estado).toBe('ok');
        expect(r.compras).toBe(1);
        expect(r.valorFinal).toBeCloseTo(1000);
        expect(r.maxCaida).toBeCloseTo(0.5);
    });

    it('DCA compra más barato en la caída', () => {
        const r = simuladorPasado(serie, 100, 180);
        expect(r.compras).toBe(3);
        expect(r.aportado).toBe(300);
        // 1 + 2 + 1 participaciones a 100 = 400
        expect(r.valorFinal).toBeCloseTo(400);
        expect(r.rentabilidadTotal).toBeCloseTo(1 / 3);
    });

    it('serie insuficiente: sin_datos', () => {
        expect(simuladorPasado([{ fecha: '2024-01-01', precio: 10 }], 100, 30).estado).toBe('sin_datos');
        expect(simuladorPasado(serie, 0, 30).estado).toBe('sin_datos');
    });
});

describe('indicePersonal', () => {
    it('base 100 con pesos renormalizados y fechas comunes', () => {
        const r = indicePersonal([
            { ticker: 'AAA', peso: 3, serie: [{ fecha: '2024-01-01', precio: 10 }, { fecha: '2024-06-01', precio: 20 }] },
            { ticker: 'BBB', peso: 1, serie: [{ fecha: '2024-01-01', precio: 10 }, { fecha: '2024-06-01', precio: 10 }] },
            { ticker: 'CCC', peso: 1, serie: [{ fecha: '2024-01-01', precio: 10 }] },
        ]);
        expect(r.estado).toBe('ok');
        expect(r.serie[0].valor).toBeCloseTo(100);
        expect(r.serie[1].valor).toBeCloseTo(175);
        expect(r.excluidos).toEqual(['CCC']);
    });

    it('sin fechas comunes: sin_datos', () => {
        const r = indicePersonal([
            { ticker: 'AAA', peso: 1, serie: [{ fecha: '2024-01-01', precio: 10 }, { fecha: '2024-02-01', precio: 11 }] },
            { ticker: 'BBB', peso: 1, serie: [{ fecha: '2024-03-01', precio: 10 }, { fecha: '2024-04-01', precio: 11 }] },
        ]);
        expect(r.estado).toBe('sin_datos');
    });
});

describe('informeMensual', () => {
    it('ganancia descontando aportaciones, dividendos aparte', () => {
        const r = informeMensual('2026-11', [
            { fecha: '2026-11-03', tipo: 'aportacion', importe: 500 },
            { fecha: '2026-11-10', tipo: 'dividendo', ticker: 'AAA', importe: 20 },
            { fecha: '2026-11-12', tipo: 'compra', ticker: 'AAA', importe: 480 },
            { fecha: '2026-10-12', tipo: 'compra', ticker: 'BBB', importe: 999 },
        ], 10000, 10700);
        expect(r.estado).toBe('ok');
        expect(r.aportadoNeto).toBe(500);
        expect(r.dividendos).toBe(20);
        expect(r.ganancia).toBe(200);
        expect(r.operaciones).toBe(1);
        expect(r.tickerMasActivo).toBe('AAA');
    });

    it('sin valores reales no estima rentabilidad', () => {
        const r = informeMensual('2026-11', [], null, null);
        expect(r.estado).toBe('sin_datos');
        expect(r.rentabilidad).toBeNull();
        expect(informeMensual('noviembre', [], 1, 2).estado).toBe('sin_datos');
    });
});
