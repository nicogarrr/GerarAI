import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { BrainSources } from '@/components/brain/BrainSources';
import { LocaleProvider } from '@/lib/i18n/client';
import type { PortfolioChatCitation } from '@/lib/chat/citations';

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
        expect(screen.getByRole('region', { name: 'Fuentes de esta respuesta' })).toBeTruthy();
    });

    it('la cabecera nombra la sección: Fuentes', () => {
        view([base]);
        expect(screen.getByRole('heading', { name: 'Fuentes' })).toBeTruthy();
    });
});
