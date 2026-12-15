import { readFileSync } from 'node:fs';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ErrorBoundary } from '@/components/ErrorBoundary';
const reloadPage = vi.hoisted(() => vi.fn());
vi.mock('@/lib/reload-page', () => ({ reloadPage }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
import { SectionLoadError } from '@/components/research/sections/SectionLoadError';

it('contains a late render failure and leaves the independently loaded filing visible', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    function Audit({ broken }: { broken: boolean }) {
        if (broken) throw new Error('private diagnostic');
        return <p>Audit loaded</p>;
    }
    const renderSources = (broken: boolean, query: string) => <>
        <section aria-label="Documents"><a href="https://example.invalid/filing">Primary filing</a></section>
        <section aria-label="Audits">
            <ErrorBoundary key={query} fallback={<SectionLoadError locale="en" reload title="Audits" />}>
                <Audit broken={broken} />
            </ErrorBoundary>
        </section>
    </>;
    try {
        const query = 'view=fuentes&docPage=2&docTitle=annual+report';
        const { rerender } = render(renderSources(false, query));
        const filing = screen.getByRole('link', { name: 'Primary filing' });
        expect(screen.getByText('Audit loaded')).toBeVisible();
        await act(() => { rerender(renderSources(true, query)); });
        expect(screen.getByRole('link', { name: 'Primary filing' })).toBe(filing);
        expect(screen.getByText(/Couldn't load Audits/)).toBeVisible();
        window.history.replaceState(null, '', `/research/MSFT?${query}#fuentes`);
        fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
        expect(reloadPage).toHaveBeenCalledExactlyOnceWith();
        expect(window.location.search).toBe(`?${query}`);
        expect(window.location.hash).toBe('#fuentes');
        expect(screen.queryByText('private diagnostic')).toBeNull();
        rerender(renderSources(false, 'view=fuentes&docPage=3'));
        expect(screen.getByText('Audit loaded')).toBeVisible();
        expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();
    } finally {
        consoleError.mockRestore();
    }
});

it('wires a boundary around each rendered Sources section, with the documents and chat kept as separate sections', () => {
    const page = readFileSync('app/(root)/research/[ticker]/page.tsx', 'utf8');
    expect(page).toContain("id: 'documentos', title: t('research.fichaSecDocumentos')");
    expect(page).toContain("optionalSection('chat', t('research.fichaSecChat'), buildChatSection)");
    expect(page).toMatch(/sections\.map\(\(section[\s\S]*activeView === 'sources'[\s\S]*<ErrorBoundary[\s\S]*<SectionLoadError[\s\S]*\{section\.node\}[\s\S]*<\/ErrorBoundary>/);
});
