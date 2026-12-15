import { describe, expect, it } from 'vitest';
import { modelIsPublishable, NOT_VALUABLE, modelConditionState, researchValuability, researchValuabilityReason, valuationIsPublishable, visiblePublishedThesisRating, visibleThesisRating } from '@/lib/research/coverage-state';

const good = { latest_thesis: { status: 'published' }, model_summary: { status: 'ok', publishable: true }, valuation_summary: { status: 'ok' } };

describe('researchValuability', () => {
    it('todo en orden: revisar', () => {
        expect(researchValuability(good)).toBe('Revisar tesis y supuestos');
    });
    it('falta tesis o modelo, o modelo no publicable: no valorable', () => {
        expect(researchValuability({ ...good, latest_thesis: null })).toBe(NOT_VALUABLE);
        expect(researchValuability({ ...good, model_summary: null })).toBe(NOT_VALUABLE);
        expect(researchValuability({ ...good, model_summary: { status: 'ok', publishable: false } })).toBe(NOT_VALUABLE);
    });
    it.each(['insufficient_data', 'blocked', 'preview_only'])('estado %s en cualquiera de las tres capas bloquea', (s) => {
        expect(researchValuability({ ...good, latest_thesis: { status: s } })).toBe(NOT_VALUABLE);
        expect(researchValuability({ ...good, model_summary: { status: s, publishable: true } })).toBe(NOT_VALUABLE);
        expect(researchValuability({ ...good, valuation_summary: { status: s } })).toBe(NOT_VALUABLE);
    });
});

describe('valuationIsPublishable (regla única MSFT)', () => {
    it('partial publicable no se degrada; el flag false y los estados bloqueados mandan', () => {
        expect(valuationIsPublishable('partial', true)).toBe(true);
        expect(valuationIsPublishable('partial', undefined)).toBe(true);
        expect(valuationIsPublishable('ok', true)).toBe(true);
        expect(valuationIsPublishable('partial', false)).toBe(false);
        expect(valuationIsPublishable('blocked', true)).toBe(false);
        expect(valuationIsPublishable('insufficient_data', true)).toBe(false);
        expect(valuationIsPublishable('preview_only', true)).toBe(false);
        expect(valuationIsPublishable('not_generated', true)).toBe(false);
    });
    it('flag true publica con estado no duro: cabecera y valoración no se contradicen (5ab72dc7)', () => {
        // Antes: cabecera «Modelo publicable» (solo flag) y valoración
        // «no publicable» (flag + ok/partial) para la misma empresa.
        expect(valuationIsPublishable(null, true)).toBe(true);
        expect(valuationIsPublishable('stale', true)).toBe(true);
        expect(valuationIsPublishable('degraded', true)).toBe(true);
        expect(valuationIsPublishable('stale', undefined)).toBe(false);
        expect(valuationIsPublishable(null, undefined)).toBe(false);
        expect(modelIsPublishable({ status: 'partial', publishable: true })).toBe(true);
        expect(modelIsPublishable({ status: 'blocked', publishable: true })).toBe(false);
        expect(modelIsPublishable(null)).toBe(false);
        expect(researchValuabilityReason({ ...good, model_summary: { status: 'stale', publishable: true } })).toBe('valuable');
    });
    it('final es la valoración publicable persistida; draft no (backend persist_output)', () => {
        // valuation_summary.status no es ok/partial: es final/draft. Sin
        // 'final' el índice retenía el margen de empresas publicables.
        expect(valuationIsPublishable('final', undefined)).toBe(true);
        expect(valuationIsPublishable('final', false)).toBe(false);
        expect(valuationIsPublishable('draft', undefined)).toBe(false);
        expect(researchValuabilityReason({ ...good, valuation_summary: { status: 'final' } })).toBe('valuable');
        expect(researchValuabilityReason({ ...good, valuation_summary: { status: 'draft' } })).toBe('valuation_not_publishable');
    });
    it('cobertura y vista de valoración leen la misma regla para partial', () => {
        expect(researchValuabilityReason({ ...good, valuation_summary: { status: 'partial' } })).toBe('valuable');
    });
});

describe('modelConditionState', () => {
    const item = (over = {}) => ({ id: 'x', value: 1, comparison: 1, status: 'ok', ...over });
    it('fuera de rango manda sobre todo', () => {
        expect(modelConditionState(item({ status: 'out_of_bounds', value: null }), true)).toBe('Fuera de rango');
    });
    it('ROIC vs WACC sin fuente o sin comparación: pendiente por WACC', () => {
        expect(modelConditionState(item({ id: 'roic_above_wacc' }), false)).toBe('Pendiente: WACC sin datos');
        expect(modelConditionState(item({ id: 'roic_above_wacc', comparison: null }), true)).toBe('Pendiente: WACC sin datos');
        expect(modelConditionState(item({ id: 'roic_above_wacc', comparison: NaN }), true)).toBe('Pendiente: WACC sin datos');
        expect(modelConditionState(item({ id: 'roic_above_wacc' }), true)).toBe('Pendiente de contrastar');
    });
    it('margen FCF por debajo de -100 % no se acepta', () => {
        expect(modelConditionState(item({ id: 'fcf_margin', value: -1.5 }), true)).toBe('No cumplida: margen FCF fuera de rango');
        expect(modelConditionState(item({ id: 'fcf_margin', value: -1 }), true)).toBe('Pendiente de contrastar');
    });
    it('valor ausente, no finito o bloqueado: falta evidencia', () => {
        expect(modelConditionState(item({ value: null }), true)).toBe('Pendiente: falta evidencia');
        expect(modelConditionState(item({ value: Infinity }), true)).toBe('Pendiente: falta evidencia');
        expect(modelConditionState(item({ status: 'blocked_no_data' }), true)).toBe('Pendiente: falta evidencia');
    });
});

describe('visibleThesisRating', () => {
    it('sin rating -> null', () => {
        expect(visibleThesisRating(null, good)).toBeNull();
        expect(visibleThesisRating('', good)).toBeNull();
    });
    it('un veredicto de valoración se oculta si no es valorable (no vender "barata" sin evidencia)', () => {
        const blocked = { ...good, latest_thesis: null };
        expect(visibleThesisRating('cheap', blocked)).toBeNull();
        expect(visibleThesisRating('attractive', good)).toBe('attractive');
    });
    it('un rating solo se mantiene en tesis publicada', () => {
        expect(visibleThesisRating('hold', good)).toBe('hold');
        expect(visibleThesisRating('hold', { ...good, latest_thesis: { status: 'published' } })).toBe('hold');
        for (const status of ['approved', 'final', 'ok', 'draft', 'preview_only', 'blocked']) {
            expect(visibleThesisRating('hold', { ...good, latest_thesis: { status } })).toBeNull();
            expect(visibleThesisRating('attractive', { ...good, latest_thesis: { status } })).toBeNull();
        }
        expect(visibleThesisRating('hold', { ...good, latest_thesis: null })).toBeNull();
    });
});

describe('visiblePublishedThesisRating', () => {
    it('oculta el veredicto de valoración aunque el documento esté publicado', () => {
        const blocked = { ...good, model_summary: { status: 'ok', publishable: false } };
        expect(visiblePublishedThesisRating('expensive', blocked)).toBeNull();
        expect(visiblePublishedThesisRating('cheap', blocked)).toBeNull();
        expect(visiblePublishedThesisRating('hold', blocked)).toBe('hold');
        expect(visiblePublishedThesisRating('expensive', good)).toBe('expensive');
    });
});
