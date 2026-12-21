import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BrainSources } from '@/components/brain/BrainSources';
import { LocaleProvider } from '@/lib/i18n/client';
import { isInternalSourcePath, sanitizePortfolioChatCitations, toPortfolioChatCitations, type PortfolioChatCitation } from '@/lib/chat/citations';

const base: PortfolioChatCitation = {
    chunk_id: 1,
    document: 'Carta 2021',
    page: null,
    locator: 'knowledge_chunk:1',
    source_type: 'knowledge_chunk',
    url: null,
};

const view = (citations: PortfolioChatCitation[]) =>
    render(<LocaleProvider locale="es"><BrainSources citations={citations} /></LocaleProvider>);

describe('BrainSources: la fuente lleva a su origen y declara su página', () => {
    it('fuente con URL: enlace real que abre en pestaña nueva con rel seguro', () => {
        view([{ ...base, url: 'https://example.org/carta-2021' }]);
        const link = screen.getByRole('link', { name: 'Carta 2021' });
        expect(link.getAttribute('href')).toBe('https://example.org/carta-2021');
        expect(link.getAttribute('target')).toBe('_blank');
        expect(link.getAttribute('rel')).toBe('noopener noreferrer');
    });

    it('fuente interna de la Biblioteca: misma pestaña, sin _blank', () => {
        view([{ ...base, url: '/knowledge?document=1' }]);
        const link = screen.getByRole('link', { name: /Carta 2021/ });
        expect(link.getAttribute('href')).toBe('/knowledge?document=1');
        expect(link.getAttribute('target')).toBeNull();
    });

    it('fuente sin URL: texto, nunca un enlace roto', () => {
        view([base]);
        expect(screen.queryByRole('link', { name: 'Carta 2021' })).toBeNull();
        expect(screen.getByText('Carta 2021').tagName).toBe('SPAN');
    });

    it('fuente con página registrada: la página se declara', () => {
        view([{ ...base, page: 7 }]);
        expect(screen.getByText(/7/)).toBeTruthy();
    });

    it('sin citas: no se pinta ninguna cabecera de fuentes vacía', () => {
        const { container } = view([]);
        expect(container.firstChild).toBeNull();
        expect(screen.queryByRole('heading')).toBeNull();
    });

    it('fuente sin página registrada: no se inventa una página', () => {
        view([base]);
        expect(screen.queryByText(/página/i)).toBeNull();
    });

    it('fuente en la página 0: la página 0 también se declara', () => {
        view([{ ...base, page: 0 }]);
        expect(screen.getByText(/Página 0/)).toBeTruthy();
    });

    it('la sección de fuentes es una región accesible con su nombre', () => {
        view([base]);
        expect(screen.getByRole('group', { name: 'Fuentes de esta respuesta' })).toBeTruthy();
    });

    it('la cabecera nombra la sección y cuenta las fuentes visibles', () => {
        view([base, { ...base, chunk_id: 2, document: 'Carta 2022', locator: 'knowledge_chunk:2' }]);
        expect(screen.getByText('Fuentes (2)')).toBeTruthy();
    });
});

const sql = {
    type: 'knowledge_chunk', id: 7, chunk_id: 7, chunk_index: 0, knowledge_document_id: 21,
    title: 'Notas de lectura', source_type: 'personal_note', url: '/knowledge?document=21',
};

describe('BrainSources: el índice de Biblioteca no equivale al número de página ni a un punto vectorial', () => {
    it('mantiene el índice cero y el enlace acotado sin admitir URLs de pasaje como entrada', () => {
        const [citation] = toPortfolioChatCitations([sql]);
        view([citation]);
        const exact = '/knowledge?document=21&chunk=7&index=0#chunk-7';
        expect(screen.getByRole('link')).toHaveAttribute('href', exact);
        expect(screen.getByRole('link')).toHaveTextContent('Fragmento 1');
        expect(isInternalSourcePath(exact)).toBe(false);
        expect(sanitizePortfolioChatCitations([{ ...citation, url: exact }])[0].url).toBeNull();
    });

    it.each([
        { chunk_index: undefined }, { chunk_index: -1 }, { chunk_index: 1.1 }, { chunk_index: Number.MAX_SAFE_INTEGER + 1 },
        { knowledge_document_id: null }, { chunk_id: 8 }, { chunk_id: undefined },
        { id: 'kr:7', chunk_id: null, source_type: 'knowledge_rag' }, { id: 'v2:7' },
        { source_type: 'knowledge_rag' }, { retrieval_origin: 'knowledge_rag_v2' }, { source_type: 'GraphRAG' },
        { type: 'graph_rag' }, { type: 'document_chunk' }, { type: 'rag_chunk' },
    ])('sin identidad SQL coincidente, identifica solo el documento: %o', (change) => {
        view(toPortfolioChatCitations([{ ...sql, ...change }]));
        expect(screen.getByRole('link')).toHaveAttribute('href', sql.url);
        expect(screen.getByRole('link')).toHaveTextContent('Solo documento');
    });

    it('si el identificador de documento y el enlace se contradicen no abre otro documento', () => {
        const [citation] = toPortfolioChatCitations([sql]);
        view([{ ...citation, url: '/knowledge?document=22' }, ...toPortfolioChatCitations([{ ...sql, knowledge_document_id: 20 }])]);
        expect(screen.queryByRole('link')).toBeNull();
    });

    it('no arrastra el índice al recargar otro documento ni añade datos privados a un destino externo', () => {
        const [citation] = toPortfolioChatCitations([sql]);
        const external = 'https://example.org/carta.pdf';
        render(<LocaleProvider locale="en"><BrainSources citations={[
            { ...citation, locator: 'knowledge_chunk:8' },
            { ...citation, chunk_id: 8 }, { ...citation, url: external },
            ...toPortfolioChatCitations([{ ...sql, url: external }]),
        ]} /></LocaleProvider>);
        const links = screen.getAllByRole('link');
        expect(links.map((a) => a.getAttribute('href'))).toEqual([sql.url, sql.url, external, external]);
        expect(links.filter((a) => a.textContent?.includes('Document only'))).toHaveLength(2);
        expect(screen.queryByText(/Chunk/)).toBeNull();
    });
});

it('opens the exact SQL passage cited by the Biblioteca expert', () => {
    view(toPortfolioChatCitations([{
        type: 'expert_evidence', id: 'ev-5', title: 'Biblioteca', table: 'knowledge_chunks',
        url: '/knowledge?document=21', library_document_id: '21',
        row_id: '7', library_chunk_id: '7', library_chunk_index: '0',
    }]));
    expect(screen.getByRole('link')).toHaveAttribute('href', '/knowledge?document=21&chunk=7&index=0#chunk-7');
    expect(screen.getByRole('link')).toHaveTextContent('Fragmento 1');
});
