import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { thesisApproveBlockReason, thesisContentState, thesisIsPublic, thesisIsWithheld, thesisUsesInferredInputs } from '@/lib/research/thesis-publication';

describe('single publication contract', () => {
    it('only the backend-published thesis is public', () => {
        expect(thesisIsPublic('published')).toBe(true);
        for (const status of ['approved', 'final', 'draft', 'review', 'changes_requested', '', null, undefined]) {
            expect(thesisIsPublic(status)).toBe(false);
        }
    });
    it('page and rating share the same predicate', () => {
        const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
        const rating = readFileSync('lib/research/coverage-state.ts', 'utf8');
        expect(page).toContain("from '@/lib/research/thesis-publication'");
        expect(page).not.toContain('function thesisIsPublic(');
        expect(rating).toContain("import { thesisIsPublic } from './thesis-publication.ts'");
    });
    it('withheld is a single predicate for memo, panel and approve', () => {
        expect(thesisIsWithheld({ valuation_withheld_reason: 'modelo no publicable' })).toBe(true);
        expect(thesisIsWithheld({ margin_of_safety_status: 'withheld' })).toBe(true);
        expect(thesisIsWithheld({ valuation_withheld_reason: null, margin_of_safety_status: 'ok' })).toBe(false);
        expect(thesisIsWithheld(null)).toBe(false);
        expect(thesisIsWithheld(undefined)).toBe(false);
    });
    it('content state requires real content, not placeholders or the archived notice', () => {
        expect(thesisContentState(null)).toBe('unknown');
        expect(thesisContentState({ executive_summary: '', thesis_markdown: '', narrative_sections: [{ titulo: 'Análisis narrativo', parrafos: ['Sin datos'] }] })).toBe('empty');
        expect(thesisContentState({ executive_summary: 'Tesis archivada v3 (2026-12-01): El modelo no es publicable; el texto archivado no es análisis actual.', thesis_markdown: 'Tesis archivada v3 (2026-12-01): El modelo no es publicable.' })).toBe('empty');
        expect(thesisContentState({ executive_summary: 'Resumen con contenido real suficiente.' })).toBe('present');
        expect(thesisContentState({ narrative_sections: [{ titulo: 'Salvedad', parrafos: ['Esto no es recomendación de inversión, contrasta las fuentes.'] }] })).toBe('empty');
        expect(thesisContentState({ narrative_sections: [{ titulo: 'Lo que sabemos', parrafos: ['Ingresos reportados con su periodo y fuente registrada.'] }] })).toBe('present');
        // Placeholder largo: supera el mínimo de caracteres pero no es contenido.
        expect(thesisContentState({ executive_summary: 'Tesis provisional: pendiente de completar el análisis con los datos del trimestre.' })).toBe('empty');
        expect(thesisContentState({ thesis_markdown: '# Tesis\n\n- Pendiente: completar el análisis de márgenes y caja.\n- Sin hipótesis comprobable todavía para esta compañía.' })).toBe('empty');
        expect(thesisContentState({ executive_summary: 'Sin evidencia suficiente para afirmar nada sobre la evolución del negocio.' })).toBe('empty');
        // El aviso de valoración retenida no es contenido publicable.
        expect(thesisContentState({ executive_summary: 'Valoración no disponible: faltan ingresos modelados con fuente. El modelo solo se podía calcular con un supuesto no verificado.' })).toBe('empty');
        // El placeholder no tapa el contenido real de otro párrafo.
        expect(thesisContentState({ thesis_markdown: 'Tesis provisional: pendiente de completar.\n\nLos ingresos reportados crecieron con margen estable y caja positiva.' })).toBe('present');
    });
    it('approve is blocked for empty, withheld and non-approvable theses', () => {
        for (const status of ['draft', 'final', 'changes_requested', 'quema_de_caja']) {
            expect(thesisApproveBlockReason({ status, contentState: 'present' })).toBeNull();
        }
        expect(thesisApproveBlockReason({ status: 'published', contentState: 'present' })).toBe('already_published');
        expect(thesisApproveBlockReason({ status: 'insufficient_data' })).toBe('insufficient_data');
        expect(thesisApproveBlockReason({ status: 'draft_failed_audit' })).toBe('draft_failed_audit');
        expect(thesisApproveBlockReason({ status: 'blocked' })).toBe('not_approvable_status');
        expect(thesisApproveBlockReason({ status: 'draft', contentState: 'empty' })).toBe('empty_content');
        expect(thesisApproveBlockReason({ status: 'draft', contentState: 'present', withheld: true })).toBe('withheld');
        // Sin contenido verificado tampoco se decide (fail-closed).
        expect(thesisApproveBlockReason({ status: 'draft', contentState: 'unknown' })).toBe('empty_content');
        expect(thesisApproveBlockReason({ status: 'draft' })).toBe('empty_content');
    });
    it('approve is blocked by inferred inputs, non-publishable valuation, missing inputs and degraded evidence', () => {
        const base = { status: 'draft', contentState: 'present' as const };
        expect(thesisApproveBlockReason({ ...base, inferredInputs: true })).toBe('inferred_inputs');
        expect(thesisApproveBlockReason({ ...base, valuationPublishable: false })).toBe('valuation_not_publishable');
        expect(thesisApproveBlockReason({ ...base, rating: 'blocked' })).toBe('valuation_not_publishable');
        expect(thesisApproveBlockReason({ ...base, rating: 'insufficient_data' })).toBe('valuation_not_publishable');
        expect(thesisApproveBlockReason({ ...base, missingInputs: 2 })).toBe('missing_inputs');
        expect(thesisApproveBlockReason({ ...base, evidenceDegraded: true })).toBe('evidence_degraded');
        expect(thesisApproveBlockReason({ ...base, valuationPublishable: true, missingInputs: 0 })).toBeNull();
        // quema_de_caja: veredicto sin valoración; no lo veta la valoración
        // no publicable ni los inputs del modelo, sí el resto de bloqueos.
        const cashBurn = { status: 'quema_de_caja', contentState: 'present' as const };
        expect(thesisApproveBlockReason({ ...cashBurn, valuationPublishable: false, missingInputs: 3 })).toBeNull();
        expect(thesisApproveBlockReason({ ...cashBurn, inferredInputs: true })).toBe('inferred_inputs');
        expect(thesisApproveBlockReason({ ...cashBurn, evidenceDegraded: true })).toBe('evidence_degraded');
    });
    it('inferred inputs mirror the backend documented-rate exception', () => {
        expect(thesisUsesInferredInputs(null)).toBe(false);
        expect(thesisUsesInferredInputs({ inferred_inputs_used: [] })).toBe(false);
        expect(thesisUsesInferredInputs({ inferred_inputs_used: [{ input_key: 'revenue', value: 10 }] })).toBe(true);
        expect(thesisUsesInferredInputs({ inferred_inputs_used: ['wacc'] })).toBe(true);
        const documented = { input_key: 'wacc', value: 0.09, base_inferencia: 'Beta sectorial con fuentes oficiales citadas.', urls_inferencia: ['https://example.com/fuente'] };
        expect(thesisUsesInferredInputs({ inferred_inputs_used: [documented] })).toBe(false);
        expect(thesisUsesInferredInputs({ inferred_inputs_used: [{ ...documented, urls_inferencia: [] }] })).toBe(true);
        expect(thesisUsesInferredInputs({ inferred_inputs_used: [documented, { input_key: 'fcf_margin', value: 0.2 }] })).toBe(true);
    });
});
