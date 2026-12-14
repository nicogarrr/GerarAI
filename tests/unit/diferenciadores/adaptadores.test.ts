import { describe, expect, it } from 'vitest';

import {
    criticaDesdeTesis,
    diarioDesdeJournal,
    documentosDesdeBiblioteca,
    entradaExpectativasDesdeTtm,
    escenariosGemelo,
    fundamentalesDesdeTtm,
    historialDesdeDiario,
    movimientosDesdeTransacciones,
    posicionesDesdeHoldings,
    serieDesdeBarras,
} from '@/lib/diferenciadores/adaptadores';
import { gemeloFinanciero, informeMensual } from '@/lib/diferenciadores/cartera';
import { radarFundamentales } from '@/lib/diferenciadores/empresa';
import { verificarHistorial } from '@/lib/diferenciadores/tesis';

describe('adaptadores P13', () => {
    it('posiciones: descarta sin valor y aplica objetivos válidos', () => {
        const posiciones = posicionesDesdeHoldings(
            [
                { symbol: 'msft', value: 600 },
                { symbol: 'ASTS', value: 400 },
                { symbol: 'SIN', value: null },
                { symbol: 'CERO', value: 0 },
            ],
            { MSFT: 0.5, ASTS: 2 },
        );
        expect(posiciones).toEqual([
            { ticker: 'MSFT', valor: 600, pesoObjetivo: 0.5 },
            { ticker: 'ASTS', valor: 400 },
        ]);
        const gemelo = gemeloFinanciero(posiciones, escenariosGemelo(posiciones));
        expect(gemelo.estado).toBe('ok');
        expect(gemelo.escenarios).toHaveLength(3);
        expect(gemelo.escenarios[2].nombre).toContain('MSFT');
        expect(gemelo.escenarios[2].variacion).toBeCloseTo(-180);
    });

    it('movimientos: compra/venta no son aportación', () => {
        const movimientos = movimientosDesdeTransacciones([
            { symbol: 'MSFT', type: 'buy', quantity: 2, price: 100, date: '2026-11-03' },
            { symbol: 'MSFT', type: 'sell', quantity: 1, price: 120, date: '2026-11-20' },
            { symbol: 'X', type: 'buy', quantity: 1, price: 1, date: 'sin-fecha' },
        ]);
        const informe = informeMensual('2026-11', movimientos, null, 1000);
        expect(informe.operaciones).toBe(2);
        expect(informe.aportadoNeto).toBe(0);
        expect(informe.ganancia).toBeNull();
        expect(informe.tickerMasActivo).toBe('MSFT');
    });

    it('serie: deduplica por fecha y descarta cierres inválidos', () => {
        expect(serieDesdeBarras([
            { date: '2026-01-02', close: 10 },
            { date: '2026-01-02', close: 11 },
            { date: '2026-01-03', close: 0 },
        ])).toEqual([{ fecha: '2026-01-02', precio: 11 }]);
    });

    it('radar desde TTM: cocientes reales, sin rellenar huecos', () => {
        const fundamentales = fundamentalesDesdeTtm('MSFT', [
            { metric: 'revenue', value: 1000 },
            { metric: 'operating_income', value: 400 },
            { metric: 'net_income', value: '320' },
            { metric: 'free_cash_flow', value: 288 },
            { metric: 'net_debt', value: -500 },
            { metric: 'depreciation_amortization', value: 100 },
            { metric: 'total_equity', value: 1500 },
        ]);
        expect(fundamentales.margenOperativo).toBeCloseTo(0.4);
        expect(fundamentales.conversionFcf).toBeCloseTo(0.9);
        expect(fundamentales.deudaNetaEbitda).toBeCloseTo(-1);
        expect(fundamentales.roce).toBeCloseTo(0.4);
        expect(fundamentales.crecimientoIngresos).toBeUndefined();
        expect(radarFundamentales(fundamentales).estado).toBe('ok');
        expect(radarFundamentales(fundamentalesDesdeTtm('X', [])).estado).toBe('sin_datos');
    });

    it('expectativas: sin FCF positivo o sin acciones no hay entrada', () => {
        const metricas = [
            { metric: 'shares_outstanding', value: 100 },
            { metric: 'free_cash_flow', value: 50 },
        ];
        expect(entradaExpectativasDesdeTtm(10, metricas, 0.09))
            .toEqual({ valorMercado: 1000, fcfActual: 50, tasaDescuento: 0.09 });
        expect(entradaExpectativasDesdeTtm(null, metricas, 0.09)).toBeNull();
        expect(entradaExpectativasDesdeTtm(10, [{ metric: 'free_cash_flow', value: -1 }], 0.09)).toBeNull();
    });

    it('biblioteca: metadatos buscables y ticker normalizado', () => {
        const docs = documentosDesdeBiblioteca([{
            id: 7, title: 'Carta anual', author: 'Numantia', collection_name: 'Cartas',
            ticker: 'msft', publication_date: '2026-02-01T00:00:00Z', document_type: 'carta',
        }]);
        expect(docs[0]).toMatchObject({ id: '7', ticker: 'MSFT', fecha: '2026-02-01' });
        expect(docs[0].texto).toContain('Numantia');
    });

    it('diario desde journal: veredicto y rentabilidad, mixed no puntúa', () => {
        const diario = diarioDesdeJournal('ASTS', [
            {
                id: 1, decision_date: '2026-09-01', decision: 'comprar', price: 50,
                outcome: { verdict: 'confirmed', return_since_decision_pct: 12.5 },
            },
            {
                id: 2, decision_date: '2026-10-01', decision: 'hold', price: null,
                outcome: { verdict: 'mixed', return_since_decision_pct: null },
            },
            { id: 3, decision_date: '2026-10-02', decision: '???', price: null, outcome: null },
        ]);
        expect(diario).toHaveLength(2);
        expect(diario[0]).toMatchObject({ accion: 'comprar', acierto: true, rentabilidad: 0.125 });
        expect(diario[1].acierto).toBeUndefined();
        const historial = historialDesdeDiario(diario);
        expect(verificarHistorial(historial)).toEqual({ valido: true, total: 2, primerFallo: null });
    });

    it('crítica desde tesis: fuente solo si hay evidencia', () => {
        const critica = criticaDesdeTesis({
            ticker: 'msft',
            afirmaciones: [
                { statement: 'Crece Azure', evidence: [{ id: 1 }] },
                { statement: 'Foso ancho', evidence: [] },
            ],
            riesgos: ['  ', 'Valoración exigente'],
            valorEstimado: 500,
            precio: 400,
            condicionSalida: '  Si Azure crece <10 %  ',
            ultimaRevision: '2026-12-01T10:00:00Z',
        });
        expect(critica.supuestos).toEqual([
            { texto: 'Crece Azure', conFuente: true },
            { texto: 'Foso ancho', conFuente: false },
        ]);
        expect(critica.riesgos).toEqual(['Valoración exigente']);
        expect(critica.condicionSalida).toBe('Si Azure crece <10 %');
        expect(critica.ultimaRevision).toBe('2026-12-01');
    });

});
