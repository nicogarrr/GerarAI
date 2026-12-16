import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('react-markdown', () => ({ default: ({ children }: { children: string }) => <div>{children}</div> }));
vi.mock('remark-gfm', () => ({ default: null }));
vi.mock('next/link', () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }));

import { BrainLibraryAnswer } from '@/components/brain/BrainLibraryAnswer';
import type { LibraryAnswer } from '@/lib/actions/knowledge-chat.actions';

const emptyResult: LibraryAnswer = { status: 'sin_datos', retrieval: 'solo_texto', message: null, answers: [] } as unknown as LibraryAnswer;

const withQuote: LibraryAnswer = {
    status: 'ok', retrieval: 'solo_texto', message: null,
    answers: [{
        text: 'La deuda es peligrosa.',
        citation: { chunk_id: 1, document_id: 2, document_type: 'shareholder_letter', author: 'Buffett', title: 'Carta 1984', page_number: 3, chunk_index: 0, publication_date: null, quote: 'texto original', source_url: null },
    }],
} as unknown as LibraryAnswer;

describe('BrainLibraryAnswer: estado vacío', () => {
    it('sin mensaje, análisis ni fragmentos declara que la biblioteca no tiene datos', () => {
        render(<BrainLibraryAnswer result={emptyResult} />);
        expect(screen.getByRole('status')).toHaveTextContent('La biblioteca no tiene datos sobre eso.');
    });

    it('con fragmentos no pinta el aviso de vacío', () => {
        render(<BrainLibraryAnswer result={withQuote} />);
        expect(screen.queryByRole('status')).toBeNull();
        expect(screen.getByText('La deuda es peligrosa.')).toBeInTheDocument();
    });

    it('con análisis (aunque no haya mensaje ni fragmentos) no pinta el aviso de vacío junto al análisis', () => {
        const cite = withQuote.answers[0].citation;
        const point = { nombre: '', text: 'Punto del análisis.', citation: cite };
        const result = {
            ...emptyResult,
            analysis: {
                tesis: [point], error: point, escenarios: [], modelos: [], no_se: [],
                probabilidades: 'Las probabilidades son orientativas.', aviso: 'No es consejo financiero.',
            },
        } as unknown as LibraryAnswer;
        render(<BrainLibraryAnswer result={result} />);
        expect(screen.queryByRole('status')).toBeNull();
        expect(screen.getAllByText('Punto del análisis.').length).toBeGreaterThan(0);
    });

    it('con índice parcial declara que puede faltar un fragmento', () => {
        render(<BrainLibraryAnswer result={{ ...withQuote, degraded: ['knowledge_rag_v2_sparse_unavailable'] } as LibraryAnswer} />);
        expect(screen.getByRole('status')).toHaveTextContent('parte del índice verificado no respondió');
    });

    it('con mensaje de la acción no pinta el aviso de vacío', () => {
        render(<BrainLibraryAnswer result={{ ...emptyResult, message: 'demo_limit' } as LibraryAnswer} />);
        expect(screen.queryByRole('status')).toBeNull();
    });
});
