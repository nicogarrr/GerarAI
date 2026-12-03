import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BrainGuideAnswer } from '@/components/brain/BrainGuideAnswer';
import type { AssistantResponse } from '@/lib/research/assistant-contract';

const response = (overrides: Partial<AssistantResponse> = {}): AssistantResponse => ({
    mode: 'guide', status: 'answered', answer: 'Respuesta de prueba sin cifras.',
    sections: [{ key: 'facts', body: 'Hecho de prueba.', citation_ids: ['filing'] }],
    citations: [{ id: 'filing', kind: 'document_chunk', source: 'Informe de prueba', url: 'https://example.org/report', as_of: null, excerpt: null }],
    missing_data: [], suggested_next_steps: [], review_id: null, writeback: false,
    ...overrides,
});

describe('BrainGuideAnswer: supervivientes del auditor', () => {
    it('datos insuficientes: banner con role=status que lo anuncia, no solo texto cambiado', () => {
        render(<BrainGuideAnswer result={response({ status: 'insufficient_data' })} />);
        const banner = screen.getByRole('status');
        expect(banner.textContent).toContain('Datos insuficientes');
    });

    it('respuesta contestada: NO hay banner de datos insuficientes', () => {
        render(<BrainGuideAnswer result={response()} />);
        expect(screen.queryByRole('status')).toBeNull();
    });

    it('el enlace de fuente externa se abre con rel="noopener noreferrer"', () => {
        render(<BrainGuideAnswer result={response()} />);
        const link = screen.getAllByRole('link', { name: /Informe de prueba/ })
            .find((el) => el.getAttribute('target') === '_blank')!;
        expect(link.getAttribute('target')).toBe('_blank');
        expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    });

    it('respuesta de solo espacios se trata como vacía: copy de vacía, no espacios en blanco', () => {
        render(<BrainGuideAnswer result={response({ answer: '   ' })} />);
        expect(screen.getByText(/devuelto la respuesta sin texto/)).toBeTruthy();
    });
});
