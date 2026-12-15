import { describe, expect, it } from 'vitest';
import {
    researchValuability,
    researchValuabilityReason,
    researchValuabilityReasonLabel,
    type ResearchValuabilitySnapshot,
} from '@/lib/research/coverage-state';
import { researchIndexCoverage, researchIndexMargin, researchIndexMarginWithheld, researchIndexRating, type ResearchIndexSnapshot } from '@/lib/research/index-metrics';
import { createTranslator } from '@/lib/i18n/translate';

const good: ResearchValuabilitySnapshot = {
    latest_thesis: { status: 'published', rating: 'attractive' },
    model_summary: { status: 'ok', publishable: true },
    valuation_summary: { status: 'ok' },
};

const withMargin = (over: Partial<ResearchIndexSnapshot> = {}): ResearchIndexSnapshot => ({
    latest_thesis: {
        status: 'published',
        rating: 'attractive',
        margin_of_safety: '0.18',
        margin_of_safety_status: 'verified',
    },
    model_summary: { status: 'ok', publishable: true },
    valuation_summary: { status: 'ok' },
    research_health: { score: 80 },
    ...over,
} as ResearchIndexSnapshot);

describe('researchValuabilityReason: motivo exacto del índice', () => {
    it('todo publicado y valoración ok: valorable', () => {
        expect(researchValuabilityReason(good)).toBe('valuable');
    });

    it('sin tesis publicada: tesis ausente o no publicada', () => {
        expect(researchValuabilityReason({ ...good, latest_thesis: null })).toBe('no_thesis');
        // Borrador revisable con modelo y valoración publicables: listo
        // para revisar y publicar, ese es el siguiente paso.
        for (const status of ['draft', 'approved', 'final']) {
            expect(researchValuabilityReason({ ...good, latest_thesis: { status } })).toBe('thesis_not_published');
        }
        // Estados que aprobar no arregla: hay que regenerar/completar.
        for (const status of ['insufficient_data', 'blocked', 'preview_only', 'draft_failed_audit', 'archived']) {
            expect(researchValuabilityReason({ ...good, latest_thesis: { status } })).toBe('thesis_not_publishable');
        }
    });

    it('el bloqueo real manda sobre «sin publicar» (14 de 20)', () => {
        // Borrador + modelo no publicable: aprobarla no daría valor justo
        // publicable, el motivo es el modelo, no la falta de publicación.
        expect(researchValuabilityReason({
            ...good,
            latest_thesis: { status: 'draft' },
            model_summary: { status: 'ok', publishable: false },
        })).toBe('model_not_publishable');
        expect(researchValuabilityReason({
            ...good,
            latest_thesis: { status: 'draft' },
            model_summary: null,
        })).toBe('no_model');
        expect(researchValuabilityReason({
            ...good,
            latest_thesis: { status: 'draft' },
            valuation_summary: { status: 'draft' },
        })).toBe('valuation_not_publishable');
    });

    it('modelo ausente o no publicable', () => {
        expect(researchValuabilityReason({ ...good, model_summary: null })).toBe('no_model');
        expect(researchValuabilityReason({ ...good, model_summary: { status: 'ok', publishable: false } })).toBe('model_not_publishable');
        for (const status of ['insufficient_data', 'blocked', 'preview_only']) {
            expect(researchValuabilityReason({ ...good, model_summary: { status, publishable: true } })).toBe('model_not_publishable');
        }
    });

    it('sin valoración o valoración no publicable', () => {
        for (const status of ['', 'missing', 'empty', 'not_generated']) {
            expect(researchValuabilityReason({ ...good, valuation_summary: { status } })).toBe('no_valuation');
        }
        for (const status of ['draft', 'insufficient_data', 'blocked', 'preview_only', 'stale']) {
            expect(researchValuabilityReason({ ...good, valuation_summary: { status } })).toBe('valuation_not_publishable');
        }
        expect(researchValuabilityReason({ ...good, valuation_summary: { status: 'partial' } })).toBe('valuable');
        // Estado real del snapshot backend: final = publicable persistida.
        expect(researchValuabilityReason({ ...good, valuation_summary: { status: 'final' } })).toBe('valuable');
    });

    it('no cambia la semántica existente de researchValuability (ficha)', () => {
        expect(researchValuability(good)).toBe('Revisar tesis y supuestos');
        expect(researchValuability({ ...good, latest_thesis: { status: 'draft' } })).toBe('Revisar tesis y supuestos');
    });

    it('etiquetas es/en exactas y sin clave cruda', () => {
        const es = createTranslator('es');
        const en = createTranslator('en');
        expect(researchValuabilityReasonLabel('no_thesis', es)).toBe('Sin tesis publicada');
        expect(researchValuabilityReasonLabel('thesis_not_published', es)).toBe('Borrador listo: revísalo para publicar');
        expect(researchValuabilityReasonLabel('thesis_not_publishable', es)).toBe('Borrador no publicable: hay que regenerarla');
        expect(researchValuabilityReasonLabel('no_model', es)).toBe('Sin modelo');
        expect(researchValuabilityReasonLabel('model_not_publishable', es)).toBe('Modelo no publicable');
        expect(researchValuabilityReasonLabel('no_valuation', es)).toBe('Sin valoración');
        expect(researchValuabilityReasonLabel('valuation_not_publishable', es)).toBe('Valoración no publicable');
        expect(researchValuabilityReasonLabel('no_thesis', en)).toBe('No published thesis');
        expect(researchValuabilityReasonLabel('model_not_publishable', en)).toBe('Model not publishable');
        expect(researchValuabilityReasonLabel('no_valuation', en)).toBe('No valuation');
    });
});

describe('researchIndexMargin: valor justo vs precio sin inventar', () => {
    it('usa el margen verificado del snapshot', () => {
        expect(researchIndexMargin(withMargin())).toEqual({ value: 0.18, displayValue: 0.18, capped: false, indicative: false });
    });
    it('declara indicativo el margen de una tesis no final', () => {
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'draft', margin_of_safety: 0.1, margin_of_safety_status: 'indicative' },
        }))).toEqual({ value: 0.1, indicative: true });
    });
    it('ignora convención desconocida, margen retenido o ausente', () => {
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: 0.2, margin_of_safety_status: 'unknown_convention' },
            valuation_summary: { status: 'ok' },
        }))).toBeNull();
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: 0.2, margin_of_safety_status: 'withheld' },
            valuation_summary: { status: 'ok' },
        }))).toBeNull();
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: null, margin_of_safety_status: 'missing' },
            valuation_summary: { status: 'ok' },
        }))).toBeNull();
    });
    it('fuera de banda 0,2x-5x no se publica y declara el motivo (AMD/CRWV -776 %)', () => {
        for (const extreme of [-7.766, -7.76, 0.96]) {
            const snap = withMargin({
                latest_thesis: { status: 'published', margin_of_safety: extreme, margin_of_safety_status: 'verified' },
                valuation_summary: { status: 'ok' },
            });
            expect(researchIndexMargin(snap)).toBeNull();
            expect(researchIndexMarginWithheld(snap)).toBe('out_of_band');
        }
        // Dentro de banda pero bajo -100 %: se publica acotado a «≤ -100 %».
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: -1.28, margin_of_safety_status: 'verified' },
        }))).toEqual({ value: -1.28, displayValue: -1, capped: true, indicative: false });
        // Un extremo en la tesis no invalida un resumen plausible.
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: -7.766, margin_of_safety_status: 'verified' },
            valuation_summary: { status: 'ok', margin_of_safety: '0.25', margin_of_safety_status: 'verified' },
        }))?.value).toBe(0.25);
    });
    it('distingue convención desconocida de margen ausente', () => {
        expect(researchIndexMarginWithheld(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: 0.2, margin_of_safety_status: 'unknown_convention' },
            valuation_summary: { status: 'ok' },
        }))).toBe('unknown_convention');
        expect(researchIndexMarginWithheld(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: null, margin_of_safety_status: 'missing' },
            valuation_summary: { status: 'ok' },
        }))).toBe('missing');
        expect(researchIndexMarginWithheld(withMargin())).toBeNull();
    });
    it('cae a valuation_summary si la tesis no trae margen utilizable', () => {
        expect(researchIndexMargin(withMargin({
            latest_thesis: { status: 'published', margin_of_safety: null, margin_of_safety_status: 'missing' },
            valuation_summary: { status: 'ok', margin_of_safety: '0.25', margin_of_safety_status: 'verified' },
        }))).toEqual({ value: 0.25, indicative: false });
    });
});

describe('cobertura y rating visibles', () => {
    it('cobertura null si no hay score legible', () => {
        expect(researchIndexCoverage(withMargin())).toBe(80);
        expect(researchIndexCoverage(withMargin({ research_health: null }))).toBeNull();
        expect(researchIndexCoverage(withMargin({ research_health: { score: Number.NaN } }))).toBeNull();
    });
    it('rating solo si la tesis está publicada y la valoración es publicable', () => {
        expect(researchIndexRating(withMargin())).toBe('attractive');
        expect(researchIndexRating(withMargin({ latest_thesis: { status: 'draft', rating: 'attractive' } }))).toBeNull();
        expect(researchIndexRating(withMargin({ model_summary: { status: 'ok', publishable: false } }))).toBeNull();
        expect(researchIndexRating(withMargin({ latest_thesis: null }))).toBeNull();
    });
});
