import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ locale: 'en', document: vi.fn(), chunks: vi.fn(), letters: vi.fn() }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: mocks.locale }) }), headers: async () => new Headers() }));
vi.mock('next/navigation', () => ({ notFound: () => { throw Error('NOT_FOUND'); }, usePathname: () => '/inversores/cartas' }));
vi.mock('next/link', () => ({ default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => <a {...props}>{children}</a> }));
vi.mock('@/lib/actions/research-tools.actions', () => ({
    getKnowledgeDocument: mocks.document,
    getKnowledgeDocumentChunkPage: mocks.chunks,
    getKnowledgeLetters: mocks.letters,
    ingestLettersCorpusNow: vi.fn().mockResolvedValue({ success: false }),
}));
vi.mock('@/app/(root)/inversores/_components/LibraryChat', () => ({ LibraryChat: ({ label }: { label: string }) => <span>{label}</span> }));
vi.mock('@/app/(root)/inversores/_components/Pagination', () => ({ Pagination: () => null, paginate: <T,>(items: T[]) => ({ items, page: 1, total: 1 }) }));
vi.mock('@/components/system/BackendOffline', () => ({ default: () => null }));

import LettersPage from '@/app/(root)/inversores/cartas/page';
import LetterReaderPage from '@/app/(root)/inversores/cartas/[id]/page';
import { IngestLettersButton } from '@/app/(root)/inversores/_components/IngestLettersButton';
import { InvestorLetters } from '@/app/(root)/inversores/_components/InvestorLetters';
import { LocaleProvider } from '@/lib/i18n/client';

const letter = (id: number, title: string, author: string | null, extra: Record<string, unknown> = {}) => ({
    id, title, author, document_type: 'fund_letter', status: 'ready', publication_date: null, source_url: null, chunk_count: 0, ...extra,
});

describe('RM-22: fechas de cartas del inversor localizadas', () => {
    it('publication_date y fecha de fuente pública se formatean, nunca ISO crudo', async () => {
        mocks.locale = 'es';
        render(await InvestorLetters({
            slug: 'buffett',
            documents: [letter(9, 'Carta 2024', 'Warren Buffett', { publication_date: '2024-02-24', source_url: null })],
            publicLetters: [{ title: 'Carta anual', date: '2024-02-24', url: 'https://x.test/carta' }],
        }));
        expect(screen.getAllByText(/24 feb 2024/).length).toBeGreaterThanOrEqual(2);
        expect(screen.queryByText(/2024-02-24/)).toBeNull();
    });
});

describe('Cartas de inversores en inglés', () => {
    it('conserva las cartas pero no enlaza un origen sin HTTP(S) absoluto', async () => {
        mocks.locale = 'en';
        mocks.letters.mockResolvedValue([letter(1, 'Letter 1977', null, { source_url: '/misplaced.pdf' })]);
        const { unmount } = render(await LettersPage({ searchParams: Promise.resolve({}) }));
        expect(screen.getByRole('link', { name: 'Letter 1977' })).toHaveAttribute('href', '/inversores/cartas/1');
        expect(document.querySelector('a[href="/misplaced.pdf"]')).toBeNull();
        unmount();
        mocks.document.mockResolvedValue(letter(1, 'Letter 1977', null, { source_url: 'mailto:source@example.test' }));
        mocks.chunks.mockResolvedValue({ items: [], total: 0 });
        render(await LetterReaderPage({ params: Promise.resolve({ id: '1' }), searchParams: Promise.resolve({}) }));
        expect(screen.getByRole('heading', { name: 'Letter 1977' })).toBeTruthy();
        expect(document.querySelector('a[href^="mailto:"]')).toBeNull();
    });

    it('en la ficha conserva enlaces HTTPS públicos y trata el resto como no enlazable', async () => {
        mocks.locale = 'en';
        render(await InvestorLetters({
            slug: 'buffett',
            documents: [letter(9, 'Indexed letter', 'Warren Buffett', { source_url: '/old.pdf' })],
            publicLetters: [
                { title: 'Verified source', date: '', url: 'https://x.test/carta' },
                { title: 'Unlinked source', date: '', url: '//x.test/carta' },
            ],
        }));
        expect(screen.getByRole('link', { name: 'Indexed letter' })).toBeTruthy();
        expect(screen.getByRole('link', { name: /Verified source/ })).toHaveAttribute('href', 'https://x.test/carta');
        expect(screen.queryByRole('link', { name: /Unlinked source/ })).toBeNull();
        expect(document.querySelector('a[href="/old.pdf"]')).toBeNull();
    });

    it('la lista de cartas sale en inglés, también el grupo sin autor', async () => {
        mocks.locale = 'en';
        mocks.letters.mockResolvedValue([letter(1, 'Carta 1977', null), letter(2, 'Otra 2001', null, { source_url: 'https://x.test/a.pdf' })]);
        render(await LettersPage({ searchParams: Promise.resolve({}) }));
        expect(screen.getByRole('heading', { level: 1, name: 'Letters' })).toBeTruthy();
        expect(screen.getByText('Back to investors')).toBeTruthy();
        expect(screen.getByText('No author · 2 letters')).toBeTruthy();
        // Un solo enlace por carta: el título abre el lector, sin «Read» duplicado.
        expect(screen.queryByText('Read')).toBeNull();
        expect(screen.getByRole('link', { name: 'Carta 1977' })).toHaveAttribute('href', '/inversores/cartas/1');
        expect(screen.getByRole('link', { name: 'Otra 2001' })).toHaveAttribute('href', '/inversores/cartas/2');
        expect(screen.getByText('Original PDF')).toBeTruthy();
        expect(screen.getByText('No original PDF')).toBeTruthy();
        expect(screen.getByText(/Publication date not recorded · the title says 1977/)).toBeTruthy();
        expect(screen.getByText(/^Source: GerarAI library\./)).toBeTruthy();
    });

    it('la biblioteca vacía sale en inglés y en español no cambia', async () => {
        mocks.letters.mockResolvedValue([]);
        mocks.locale = 'en';
        const en = render(<LocaleProvider locale="en">{await LettersPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>);
        expect(screen.getByText('There are no letters in the library yet.')).toBeTruthy();
        expect(screen.getByRole('button', { name: /Download free letters/ })).toBeTruthy();
        en.unmount();
        mocks.locale = 'es';
        render(<LocaleProvider locale="es">{await LettersPage({ searchParams: Promise.resolve({}) })}</LocaleProvider>);
        expect(screen.getByText('Todavía no hay cartas en la biblioteca.')).toBeTruthy();
        expect(screen.getByRole('button', { name: /Descargar cartas gratuitas/ })).toBeTruthy();
    });

    it('el lector de una carta sale en inglés', async () => {
        mocks.locale = 'en';
        mocks.letters.mockResolvedValue([]);
        mocks.document.mockResolvedValue(letter(987, 'Letter 2031', 'Warren Buffett', { chunk_count: 1, publication_date: '2031-02-27' }));
        mocks.chunks.mockResolvedValue([{ id: 5, chunk_index: 0, page_number: 3, content: 'Texto' }]);
        render(await LetterReaderPage({ params: Promise.resolve({ id: '987' }), searchParams: Promise.resolve({}) }));
        expect(screen.getByText("Back to Warren Buffett's letters")).toBeTruthy();
        // RM-22: la fecha de publicación sigue el idioma elegido, nunca ISO crudo.
        expect(screen.getByText(/Published Feb 27, 2031/)).toBeTruthy();
        expect(screen.getByText('Ask about this letter')).toBeTruthy();
        expect(screen.getByRole('region', { name: 'Letter text' })).toBeTruthy();
        expect(screen.getByText(/Excerpt 1/).textContent).toBe('Excerpt 1 · page 3');
    });

    it('el botón de descarga muestra su error en inglés', async () => {
        render(<LocaleProvider locale="en"><IngestLettersButton /></LocaleProvider>);
        screen.getByRole('button', { name: /Download free letters/ }).click();
        expect(await screen.findByText("Couldn't queue the download. Try again.")).toBeTruthy();
    });

    it('las cartas de la ficha del inversor salen en inglés', async () => {
        mocks.locale = 'en';
        render(await InvestorLetters({ slug: 'buffett', documents: [], publicLetters: [{ title: 'Shareholder letters', date: '', url: 'https://x.test' }] }));
        expect(screen.getByRole('heading', { name: 'Letters' })).toBeTruthy();
        expect(screen.getByText('N/A · No indexed letters from this investor')).toBeTruthy();
        expect(screen.getByText('Sources about the investor')).toBeTruthy();
        expect(screen.getByText('Shareholder letters · Original source')).toBeTruthy();
    });
});
