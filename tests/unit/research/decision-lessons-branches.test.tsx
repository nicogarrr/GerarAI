import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/components/forms/MutationForm', () => ({ MutationForm: ({ children, className }: { children: React.ReactNode; className?: string }) => <form className={className}>{children}</form> }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
    decideDecisionLesson: vi.fn(), proposeDecisionLessons: vi.fn(), updateDecisionLessonResult: vi.fn(), getDecisionLessons: vi.fn(),
}));
import { DecisionLessonsSection, type DecisionLessons } from '@/components/research/sections/DecisionLessonsSection';

type Lesson = Record<string, unknown>;
const lesson = (over: Lesson = {}): Lesson => ({
    id: 7, status: 'proposed', taxonomy: 'thesis_drift', decision_journal_entry_id: 11, expectation_review_id: 12,
    expectation: 'EXP-TXT', outcome: 'OUT-TXT', deviation: 'DEV-TXT', cause: 'CAUSE-TXT', error: 'ERR-TXT', lesson: 'LESSON-TXT', future_application: 'FUT-TXT', ...over,
});
const render = (lessons: Lesson[], locale: 'es' | 'en' = 'en', taxonomy = ['thesis_drift', 'custom_kind']) =>
    renderToStaticMarkup(<DecisionLessonsSection data={{ lessons, taxonomy } as unknown as DecisionLessons} locale={locale} ticker="BRK.B" />);

describe('DecisionLessonsSection: estados', () => {
    it('sin lecciones: estado vacío con enlace al diario de la ficha (ticker codificado) y sin artículos', () => {
        const html = render([]);
        expect(html).not.toContain('<article');
        expect(html).toContain('href="/research/BRK.B?view=seguimiento#diario-decisiones"');
    });

    it('con lecciones no hay estado vacío', () => {
        expect(render([lesson()])).not.toContain('diario-decisiones');
    });

    it('propuesta: formulario de revisión editable, aprobar y rechazar, sin bloque de lección aprobada', () => {
        const html = render([lesson({ status: 'proposed' })]);
        expect(html).toContain('name="cause"');
        expect(html).toContain('name="future_application"');
        expect(html).toContain('>CAUSE-TXT</textarea>');
        expect(html).toMatch(/Approve/);
        expect(html).toMatch(/Reject/);
        expect(html).not.toMatch(/Approved lesson<\/div>/);
        expect(html).toContain('border-amber-900');
    });

    it('aprobada: muestra lección y aplicación futura, sin formulario ni botones de decisión', () => {
        const html = render([lesson({ status: 'approved' })]);
        expect(html).toContain('LESSON-TXT');
        expect(html).toContain('FUT-TXT');
        expect(html).not.toContain('name="cause"');
        expect(html).not.toMatch(/>Approve</);
        expect(html).toContain('border-teal-800');
    });

    it('rechazada: formulario de revisión sin botones de aprobar/rechazar, con estilo rojo', () => {
        const html = render([lesson({ status: 'rejected' })]);
        expect(html).toContain('name="cause"');
        expect(html).not.toMatch(/>Approve</);
        expect(html).toContain('border-red-900');
    });

    it('enlaces presentes: «Lesson #7 · decision #11 · review #12»', () => {
        expect(render([lesson()])).toContain('Lesson #7 · decision #11 · review #12');
    });

    it('enlaces nulos: «not linked» y N/D en lugar de ids', () => {
        const html = render([lesson({ decision_journal_entry_id: null, expectation_review_id: null })]);
        expect(html).toContain('Lesson #7 · decision #not linked · review #');
        expect(html).not.toContain('decision #11');
        expect(html).not.toContain('review #12');
    });

    it('un id de decisión 0 es un enlace válido (no «not linked»)', () => {
        const html = render([lesson({ decision_journal_entry_id: 0 })]);
        expect(html).toContain('decision #0');
        expect(html).not.toContain('not linked');
    });

    it('el ticker se codifica en el enlace al diario', () => {
        const html = renderToStaticMarkup(<DecisionLessonsSection data={{ lessons: [], taxonomy: [] } as unknown as DecisionLessons} locale="en" ticker="A/B C" />);
        expect(html).toContain('/research/A%2FB%20C?view=seguimiento#diario-decisiones');
    });

    it('estado y taxonomía desconocidos se enseñan legibles, no como clave cruda', () => {
        const html = render([lesson({ status: 'needs_more_data', taxonomy: 'custom_kind' })]);
        expect(html).toContain('needs more data');
        expect(html).toContain('>custom kind<');
    });

    it('estado vacío o nulo se muestra como raya', () => {
        expect(render([lesson({ status: null })])).toContain('>—<');
        expect(render([lesson({ status: '' })])).toContain('>—<');
    });

    it('cada lección tiene su propio artículo y el desplegable lista toda la taxonomía con la actual marcada', () => {
        const html = render([lesson({ id: 1 }), lesson({ id: 2, taxonomy: 'custom_kind' })]);
        expect(html.match(/<article/g)).toHaveLength(2);
        expect(html.match(/<option/g)).toHaveLength(4);
    });

    it('el idioma por defecto es español y cambia los textos', () => {
        const es = renderToStaticMarkup(<DecisionLessonsSection data={{ lessons: [lesson()], taxonomy: [] } as unknown as DecisionLessons} ticker="AAPL" />);
        expect(es).not.toBe(render([lesson()], 'en', []));
        expect(es).toMatch(/Aprobar/);
    });
});
