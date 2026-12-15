import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('react-markdown', () => ({ default: ({ children }: { children: string }) => <div>{children}</div> }));
vi.mock('remark-gfm', () => ({ default: null }));
vi.mock('next/link', () => ({ default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a> }));

import { BrainLibraryAnswer } from '@/components/brain/BrainLibraryAnswer';
import type { LibraryAnswer } from '@/lib/actions/knowledge-chat.actions';

type Citation = LibraryAnswer['answers'][number]['citation'];
const cite = (patch: Partial<Citation> = {}): Citation => ({
    chunk_id: 1, document_id: 2, document_type: 'shareholder_letter', author: 'Buffett',
    title: 'Carta 1984', page_number: 3, chunk_index: 0, publication_date: null,
    quote: 'texto original', source_url: null, ...patch,
} as Citation);
const result = (citation: Citation, nombre?: string): LibraryAnswer => ({
    status: 'ok', retrieval: 'solo_texto', message: null,
    answers: [{ nombre, text: 'La deuda es peligrosa.', citation }],
} as unknown as LibraryAnswer);

describe('BrainLibraryAnswer: línea de citación y enlaces', () => {
    it('autor ausente se declara no registrado; sin página no se inventa; fecha y fragmento se muestran', () => {
        render(<BrainLibraryAnswer result={result(cite({ author: null, page_number: null, chunk_index: 7, publication_date: '2020' }))} />);
        const line = screen.getByText(/Autor no registrado · Carta 1984/);
        expect(line.textContent).toContain('Fragmento 8');
        expect(line.textContent).toContain('2020');
        expect(line.textContent).not.toContain('Página');
    });

    it('enlace original: sin ancla y con página se añade #page=N; con ancla propia se respeta', () => {
        const { unmount } = render(<BrainLibraryAnswer result={result(cite({ source_url: 'https://example.com/carta.pdf', page_number: 5 }))} />);
        expect(screen.getByText('Original').closest('a')!.getAttribute('href')).toBe('https://example.com/carta.pdf#page=5');
        unmount();
        render(<BrainLibraryAnswer result={result(cite({ source_url: 'https://example.com/carta.pdf#tabla', page_number: 5 }))} />);
        expect(screen.getByText('Original').closest('a')!.getAttribute('href')).toBe('https://example.com/carta.pdf#tabla');
    });

    it('esquema peligroso aunque contenga http:// dentro: nunca llega al href', () => {
        render(<BrainLibraryAnswer result={result(cite({ source_url: 'javascript:void(0)//https://example.com' }))} />);
        expect(screen.queryByText('Original')).toBeNull();
    });

    it('http:// sin s es válido para el enlace original', () => {
        render(<BrainLibraryAnswer result={result(cite({ source_url: 'http://example.com/carta.pdf', page_number: null }))} />);
        expect(screen.getByText('Original').closest('a')!.getAttribute('href')).toBe('http://example.com/carta.pdf');
    });

    it('con ancla propia o sin página no se añade #page=; nunca sale #page=null', () => {
        render(<BrainLibraryAnswer result={result(cite({ source_url: 'https://example.com/carta.pdf', page_number: null }))} />);
        expect(screen.getByText('Original').closest('a')!.getAttribute('href')).toBe('https://example.com/carta.pdf');
    });

    it('el enlace original abre en pestaña nueva con rel="noreferrer"', () => {
        render(<BrainLibraryAnswer result={result(cite({ source_url: 'https://example.com/carta.pdf' }))} />);
        const a = screen.getByText('Original').closest('a')!;
        expect(a.getAttribute('target')).toBe('_blank');
        expect(a.getAttribute('rel')).toBe('noreferrer');
    });

    it('autor cadena vacía o solo espacios se declara no registrado, nunca un hueco en la cita', () => {
        // Cambiado a propósito respecto a #6488, que fijaba el comportamiento viejo (hueco vacío).
        render(<BrainLibraryAnswer result={result(cite({ author: '' }))} />);
        expect(screen.getByText(/Autor no registrado · Carta 1984/)).toBeTruthy();
        render(<BrainLibraryAnswer result={result(cite({ author: '   ' }))} />);
        expect(screen.getAllByText(/Autor no registrado · Carta 1984/)).toHaveLength(2);
    });

    it('sin source_url válido no hay enlace original; el fragmento siempre enlaza al lector', () => {
        render(<BrainLibraryAnswer result={result(cite({ source_url: 'javascript:alert(1)' }))} />);
        expect(screen.queryByText('Original')).toBeNull();
        expect(screen.getByText('Ver fragmento').closest('a')!.getAttribute('href')).toBe('/knowledge?document=2&chunk=1&index=0#chunk-1');
    });

    it('carta de fondo enlaza al lector de cartas con la página derivada del fragmento', () => {
        render(<BrainLibraryAnswer result={result(cite({ document_type: 'fund_letter', document_id: 9, chunk_index: 17, chunk_id: 42 }))} />);
        expect(screen.getByText('Ver fragmento').closest('a')!.getAttribute('href')).toBe('/inversores/cartas/9?pagina=3#chunk-42');
    });

    it('análisis completo: escenarios con probabilidad y disparador, modelos y lo que no sé', () => {
        const point = { nombre: '', text: 'Punto del análisis.', citation: cite() };
        const analysis = {
            ...result(cite()),
            answers: [],
            analysis: {
                tesis: [point], error: point,
                escenarios: [{ nombre: 'Alcista', probabilidad: 60, disparador: 'lanzamiento comercial' }],
                modelos: [point], no_se: ['El ritmo real de despliegue.'],
                probabilidades: 'Las probabilidades son orientativas.', aviso: 'No es consejo financiero.',
            },
        } as unknown as LibraryAnswer;
        render(<BrainLibraryAnswer result={analysis} />);
        expect(screen.getByText('Alcista')).toBeTruthy();
        expect(screen.getByText(/60 %/)).toBeTruthy();
        expect(screen.getByText(/lanzamiento comercial/)).toBeTruthy();
        expect(screen.getByText('El ritmo real de despliegue.')).toBeTruthy();
        expect(screen.getAllByText('Punto del análisis.').length).toBeGreaterThan(0);
    });

    it('un punto del análisis con nombre lo pinta en negrita delante del texto', () => {
        const point = { nombre: 'Margen de seguridad', text: 'Punto del análisis.', citation: cite() };
        const analysis = {
            ...result(cite()),
            answers: [],
            analysis: { tesis: [point], error: point, escenarios: [], modelos: [], no_se: [], probabilidades: 'Las probabilidades son orientativas.', aviso: 'No es consejo financiero.' },
        } as unknown as LibraryAnswer;
        render(<BrainLibraryAnswer result={analysis} />);
        const strong = document.querySelector('strong');
        expect(strong?.textContent).toBe('Margen de seguridad: ');
    });

    it('autor con espacios internos se pinta intacto, sin recortar ni colapsar', () => {
        render(<BrainLibraryAnswer result={result(cite({ author: 'Warren Buffett' }))} />);
        expect(screen.getByText(/Warren Buffett · Carta 1984/)).toBeTruthy();
    });
});

it('renders the verified v2 source without inventing a library fragment link', () => {
    render(<BrainLibraryAnswer result={result(cite({
        source_kind: 'knowledge_rag_v2', source_id: 27, chunk_id: 'point-uuid',
        document_id: null, chunk_index: null, page_number: 3,
        source_url: 'https://example.com/letter.pdf#page=3',
    }))} />);
    const line = screen.getByText(/Buffett · Carta 1984/);
    expect(line.textContent).not.toContain('Fragmento');
    expect(screen.queryByText('Ver fragmento')).toBeNull();
    expect(screen.getAllByRole('link').map(link => link.getAttribute('href'))).toEqual([
        'https://example.com/letter.pdf#page=3',
    ]);
});
