import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import ThesisMemo from '@/components/research/ThesisMemo';
import { canShowThesisFigures, canShowThesisText } from '@/components/research/ThesisSummary';
import type { ResearchThesis } from '@/lib/actions/research.actions';

const thesis = (over: Record<string, unknown>): ResearchThesis => ({
    id: 1,
    version: 36,
    rating: 'insufficient_data',
    status: 'insufficient_data',
    created_at: '2026-10-20T10:00:00Z',
    stale: false,
    thesis_markdown: 'Contenido de la tesis.',
    ...over,
} as unknown as ResearchThesis);

describe('ThesisMemo badges de cabecera', () => {
    it('estado y rating «datos insuficientes» se pintan una sola vez y en español', () => {
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis({})} />);
        const matches = screen.getAllByText('datos insuficientes');
        expect(matches).toHaveLength(1);
        expect(screen.queryByText('insufficient data')).not.toBeInTheDocument();
    });
    it('un enum desconocido se humaniza (sin guiones bajos), nunca en crudo', () => {
        // Sin clave conocida cae al fallback humanizado; un id tipo
        // 'constructor' no debe resolver al prototipo de Object.
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ status: 'nuevo_estado' })} />);
        expect(screen.getByText('nuevo estado')).toBeInTheDocument();
        expect(screen.queryByText('nuevo_estado')).not.toBeInTheDocument();
    });
    it('un rating desconocido se humaniza como el status (sin guiones bajos)', () => {
        // Pin simetrico al del status: keyedLabel devuelve null y el rating
        // desconocido debe pintarse humanizado, nunca vacio ni en crudo.
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ rating: 'nuevo_tipo' })} />);
        expect(screen.getByText('nuevo tipo')).toBeInTheDocument();
        expect(screen.queryByText('nuevo_tipo')).not.toBeInTheDocument();
    });
    it('un id que resuelve al prototipo (constructor) cae al fallback sin romper el render', () => {
        // Sin Object.hasOwn en keyedLabel, 'constructor' resuelve al prototipo
        // de Object y rompe t(): ambos badges deben caer al fallback.
        const first = render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ status: 'constructor' })} />);
        expect(first.getByText('constructor')).toBeInTheDocument();
        first.unmount();
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ status: 'published', rating: 'constructor' })} />);
        expect(screen.getByText('constructor')).toBeInTheDocument();
    });
    it('una franja de catalizador conocida se traduce y una desconocida no se pinta en crudo', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ status: 'final', catalysts: [{ name: 'Resultados', date: '2026-12-31', time: 'time-pre-market' }] })} />);
        expect(screen.getByText(/antes de la apertura/)).toBeInTheDocument();
        expect(screen.queryByText(/time-pre-market/)).not.toBeInTheDocument();
    });
    it('estado y rating distintos muestran ambos badges', () => {
        // Con el modelo no publicable el rating se fija a «datos insuficientes»:
        // el estado publicada es distinto y debe seguir saliendo.
        render(<ThesisMemo model={{ publishable: false }} thesis={thesis({ status: 'published' })} />);
        expect(screen.getByText('datos insuficientes')).toBeInTheDocument();
        expect(screen.getByText('publicada')).toBeInTheDocument();
    });
    it('final is generated but not approved, without claiming it was unaudited', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ status: 'final', rating: 'expensive' })} />);
        expect(screen.getByText('generada · pendiente de aprobación')).toBeInTheDocument();
        expect(screen.getByText(/Generación completada, pendiente de aprobación/)).toBeInTheDocument();
        expect(screen.queryByText('Borrador en revisión: texto sin auditar')).not.toBeInTheDocument();
        // La final auditada ya se puede leer con marca de agua. El borrador
        // vigente también se lee (útil, con aviso llano), pero sus cifras
        // nunca: texto y cifras son puertas distintas.
        expect(canShowThesisText(thesis({ status: 'final' }), { publishable: true })).toBe(true);
        expect(canShowThesisFigures(thesis({ status: 'final' }), { publishable: false })).toBe(false);
        expect(canShowThesisText(thesis({ status: 'draft' }), { publishable: true })).toBe(true);
        expect(canShowThesisText(thesis({ status: 'draft' }), { publishable: false })).toBe(true);
        expect(canShowThesisFigures(thesis({ status: 'draft' }), { publishable: true })).toBe(false);
    });
    it('a draft still carries the review warning', () => {
        render(<ThesisMemo model={{ publishable: true }} thesis={thesis({ status: 'draft' })} />);
        expect(screen.getByText('Borrador en revisión: texto sin auditar')).toBeInTheDocument();
    });
    it('una tesis publicada compartida se lee aunque el tenant no tenga modelo', () => {
        expect(canShowThesisText(thesis({ status: 'published', shared: true }), null)).toBe(true);
        expect(canShowThesisText(thesis({ status: 'published', shared: false }), null)).toBe(false);
        expect(canShowThesisText(thesis({ status: 'published', shared: true }), { publishable: false })).toBe(false);
        expect(canShowThesisFigures(thesis({ status: 'draft' }), null)).toBe(false);
    });
});


describe('ThesisMemo: evidencia parcial', () => {
    it.each([['es', 'Evidencia parcial'], ['en', 'Partial evidence']] as const)('explica el fallo en %s', (locale, title) => {
        const { rerender } = render(<ThesisMemo locale={locale} thesis={thesis({
            status: 'published', valuation_basis: { evidence_degraded: true },
        })} />);
        expect(screen.getByText(new RegExp(title))).toHaveAttribute('role', 'status');
        rerender(<ThesisMemo locale={locale} thesis={thesis({ status: 'published' })} />);
        expect(screen.queryByText(new RegExp(title))).not.toBeInTheDocument();
    });
});

describe('ThesisMemo: borrador legible sin cifras (FICHA-02)', () => {
    it('narrativa, hipótesis, catalizadores, invalidación y memo se leen en borrador; los escenarios no', () => {
        render(<ThesisMemo model={{ publishable: false }} currency="USD" thesis={thesis({
            status: 'draft',
            executive_summary: 'Resumen ejecutivo del borrador.',
            hypothesis: 'Hipótesis única del borrador legible.',
            narrative_sections: [{ titulo: 'Negocio', parrafos: ['Párrafo narrativo del borrador.'] }],
            catalysts: [{ name: 'Resultados', date: '2027-01-15' }],
            invalidation_criteria: ['Criterio de invalidación del borrador.'],
            thesis_markdown: 'Memo completo del borrador.',
            bear_value: 987.65, base_value: 987.65, bull_value: 987.65, expected_value: 987.65,
        })} />);
        expect(screen.getByText('Párrafo narrativo del borrador.')).toBeInTheDocument();
        expect(screen.getByText('Hipótesis única del borrador legible.')).toBeInTheDocument();
        expect(screen.getByText('Criterio de invalidación del borrador.')).toBeInTheDocument();
        expect(screen.getByText(/Memo completo del borrador/)).toBeInTheDocument();
        // Las cifras siguen tras la puerta publicable: ni escenarios ni valor.
        expect(screen.queryByText(/987/)).not.toBeInTheDocument();
    });
});
