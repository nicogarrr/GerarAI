import { describe, expect, it } from 'vitest';
import { contextualTags, daysUntil, valuationBreakdown, type ValuationMonitorLike } from '@/lib/watchlist/list-overview';

const rated = (side: 'infravalorada' | 'sobrevalorada', source: 'tesis' | 'motor' = 'motor', label = 'INFERIDO'): ValuationMonitorLike => ({
    fair_value: 120,
    fair_value_publishable: true,
    fair_value_source: source,
    fair_value_label: label,
    valuation_side: side,
});

describe('valuationBreakdown (barra sobre/infravalorados)', () => {
    it('cuenta solo valor justo publicable con lado, y declara el resto sin valoración', () => {
        const breakdown = valuationBreakdown([
            rated('sobrevalorada', 'tesis', 'OFICIAL'),
            rated('infravalorada'),
            rated('infravalorada'),
            // No publicable: no entra en la barra aunque traiga lado.
            { fair_value: 90, fair_value_publishable: false, fair_value_source: 'motor_orientativo', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada' },
            // Sin lado o sin monitor: sin valoración, nunca repartido.
            { fair_value: 90, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: null },
            null,
            undefined,
        ]);
        expect(breakdown).toEqual({
            total: 7,
            overvalued: 1,
            undervalued: 2,
            unrated: 4,
            byThesis: 1,
            byEngine: 2,
            labels: ['OFICIAL', 'INFERIDO'],
        });
    });

    it('lista vacía: todo a cero, sin etiquetas inventadas', () => {
        expect(valuationBreakdown([])).toEqual({
            total: 0, overvalued: 0, undervalued: 0, unrated: 0, byThesis: 0, byEngine: 0, labels: [],
        });
    });

    it('valor justo no finito o no positivo no cuenta como valorado', () => {
        const breakdown = valuationBreakdown([
            { fair_value: Number.NaN, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'infravalorada' },
            { fair_value: 0, fair_value_publishable: true, fair_value_source: 'motor', fair_value_label: 'INFERIDO', valuation_side: 'sobrevalorada' },
        ]);
        expect(breakdown.unrated).toBe(2);
        expect(breakdown.overvalued + breakdown.undervalued).toBe(0);
    });
});

describe('contextualTags (etiquetas de fila)', () => {
    const base = { low52w: 100, high52w: 200, has52wHistory: true, nextEarningsDate: null, todayIso: '2026-12-12' };

    it('cerca del mínimo y del máximo de 52 semanas (umbral 2 %)', () => {
        expect(contextualTags({ ...base, price: 101 })).toEqual([{ kind: 'near-low-52w' }]);
        expect(contextualTags({ ...base, price: 197 })).toEqual([{ kind: 'near-high-52w' }]);
        expect(contextualTags({ ...base, price: 150 })).toEqual([]);
    });

    it('sin historial suficiente o sin precio no hay etiqueta de rango', () => {
        expect(contextualTags({ ...base, price: 101, has52wHistory: false })).toEqual([]);
        expect(contextualTags({ ...base, price: null })).toEqual([]);
        expect(contextualTags({ ...base, price: 101, low52w: null, high52w: null })).toEqual([]);
    });

    it('resultados en 0–7 días; fuera de ventana o en pasado, nada', () => {
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-12' }))
            .toEqual([{ kind: 'earnings-soon', days: 0 }]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-19' }))
            .toEqual([{ kind: 'earnings-soon', days: 7 }]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-20' })).toEqual([]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: '2026-12-01' })).toEqual([]);
        expect(contextualTags({ ...base, price: 150, nextEarningsDate: 'no-es-fecha' })).toEqual([]);
    });
});

describe('daysUntil', () => {
    it('días naturales entre fechas ISO', () => {
        expect(daysUntil('2026-12-19', '2026-12-12')).toBe(7);
        expect(daysUntil(null, '2026-12-12')).toBeNull();
        expect(daysUntil('2026-13-40', '2026-12-12')).toBeNull();
    });
});
