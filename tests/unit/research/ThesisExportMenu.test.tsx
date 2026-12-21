import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ThesisExportMenu from '@/components/research/ThesisExportMenu';
import PrintButton from '@/components/research/PrintButton';
import { LocaleProvider } from '@/lib/i18n/client';

describe('Thesis export published and draft boundaries', () => {
    it('offers no export when neither a published version nor a draft exists', () => {
        const view = render(<ThesisExportMenu ticker="TEST" hasPublished={false} />);
        expect(view.container).toBeEmptyDOMElement();
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
    });
    it('offers only the explicitly labeled draft PDF without published Markdown or reader', () => {
        render(<ThesisExportMenu ticker="A/B & C" hasPublished={false} latestDraftVersion={7} />);
        const link = screen.getByRole('link', { name: 'Descargar PDF (borrador v7)' });
        expect(link).toHaveAttribute('href', '/api/thesis/A%2FB%20%26%20C/pdf?draft=1&draft_version=7');
        expect(link).toHaveAttribute('download');
        expect(link).toHaveAttribute('title', 'PDF de la v7 en borrador, sin veredicto ni cifras.');
        expect(screen.getAllByRole('link')).toHaveLength(1);
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(screen.queryByText('Descargar Markdown')).not.toBeInTheDocument();
        expect(screen.queryByText('Descargar EPUB')).not.toBeInTheDocument();
    });
    it.each([null, 9])('keeps published downloads published even with draft version %s', async latestDraftVersion => {
        render(<ThesisExportMenu ticker="A/B & C" hasPublished latestDraftVersion={latestDraftVersion} />);
        const pdf = screen.getByRole('link', { name: 'Descargar PDF' });
        expect(pdf).toHaveAttribute('href', '/api/thesis/A%2FB%20%26%20C/pdf');
        expect(pdf).toHaveAttribute('download');
        expect(pdf).not.toHaveAttribute('title');
        const trigger = screen.getByRole('button', { name: 'Leer / Descargar' });
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
        fireEvent.keyDown(trigger, { key: 'ArrowDown' });
        const menu = await screen.findByRole('menu');
        expect(trigger).toHaveAttribute('aria-expanded', 'true');
        const read = within(menu).getByRole('menuitem', { name: 'Leer la tesis' });
        expect(read).toHaveAttribute('href', '/research/A%2FB%20%26%20C?view=tesis'); // #7304: la tesis vive en la vista tesis de la ficha unificada
        expect(read).not.toHaveAttribute('download');
        const menuPdf = within(menu).getByRole('menuitem', { name: 'Descargar PDF' });
        expect(menuPdf).toHaveAttribute('href', '/api/thesis/A%2FB%20%26%20C/pdf');
        expect(menuPdf).toHaveAttribute('download');
        const md = within(menu).getByRole('menuitem', { name: 'Descargar Markdown' });
        expect(md).toHaveAttribute('href', '/api/thesis-memo/A%2FB%20%26%20C');
        expect(md).toHaveAttribute('download');
        const epub = within(menu).getByRole('menuitem', { name: 'Descargar EPUB' });
        expect(epub).toHaveAttribute('href', '/api/thesis/A%2FB%20%26%20C/epub?published=1');
        expect(epub).toHaveAttribute('download');
        expect(within(menu).getAllByRole('menuitem')).toHaveLength(4);
        expect(screen.queryByText(/borrador/)).not.toBeInTheDocument();
        fireEvent.keyDown(menu, { key: 'Escape' });
        expect(screen.queryByRole('menu')).not.toBeInTheDocument();
        expect(trigger).toHaveAttribute('aria-expanded', 'false');
    });
    it('con publicada ajena (v9) la versión propia sin publicar no se vende como "borrador" suelto', () => {
        render(<ThesisExportMenu ticker="GOOGL" hasPublished={false} latestDraftVersion={44} sharedPublishedVersion={9} />);
        const link = screen.getByRole('link', { name: 'Descargar PDF (tu v44, sin publicar)' });
        expect(link).toHaveAttribute('href', '/api/thesis/GOOGL/pdf?draft=1&draft_version=44');
        expect(link).toHaveAttribute('title', expect.stringContaining('(v9) es de otro workspace'));
        expect(link).toHaveAttribute('title', expect.stringContaining('tu v44'));
    });
    it('no ofrece descargas cuando solo se ve una publicada ajena', () => {
        render(<ThesisExportMenu ticker="GOOGL" hasPublished={false} sharedPublishedVersion={9} />);
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Leer / Descargar' })).not.toBeInTheDocument();
    });
    it('con publicada propia ignora la ajena', () => {
        render(<ThesisExportMenu ticker="GOOGL" hasPublished latestDraftVersion={44} sharedPublishedVersion={9} />);
        expect(screen.getByRole('link', { name: 'Descargar PDF' })).not.toHaveAttribute('title');
    });
    it('en inglés ningún texto del menú sale en español', async () => {
        render(<LocaleProvider locale="en"><ThesisExportMenu ticker="AAPL" hasPublished latestDraftVersion={3} /></LocaleProvider>);
        expect(screen.getByRole('link', { name: 'Download PDF' })).toBeInTheDocument();
        const trigger = screen.getByRole('button', { name: 'Read / Download' });
        fireEvent.keyDown(trigger, { key: 'ArrowDown' });
        const menu = await screen.findByRole('menu');
        expect(within(menu).getByRole('menuitem', { name: 'Read the thesis' })).toBeInTheDocument();
        expect(within(menu).getByRole('menuitem', { name: 'Download PDF' })).toBeInTheDocument();
        expect(within(menu).getByRole('menuitem', { name: 'Download Markdown' })).toBeInTheDocument();
        expect(within(menu).getByRole('menuitem', { name: 'Download EPUB' })).toBeInTheDocument();
        expect(screen.queryByText(/Descargar|Leer/)).not.toBeInTheDocument();
    });
    it('en inglés el PDF de borrador y su título salen en inglés con la versión', () => {
        render(<LocaleProvider locale="en"><ThesisExportMenu ticker="AAPL" hasPublished={false} latestDraftVersion={7} /></LocaleProvider>);
        const link = screen.getByRole('link', { name: 'Download PDF (draft v7)' });
        expect(link).toHaveAttribute('title', 'PDF of draft v7, with no verdict or figures.');
        expect(screen.queryByText(/borrador/)).not.toBeInTheDocument();
    });
    it('el botón de imprimir sigue el idioma y llama a window.print', () => {
        const print = vi.spyOn(window, 'print').mockImplementation(() => undefined);
        const view = render(<LocaleProvider locale="en"><PrintButton /></LocaleProvider>);
        fireEvent.click(screen.getByRole('button', { name: 'Print' }));
        expect(print).toHaveBeenCalledTimes(1);
        view.unmount();
        render(<LocaleProvider locale="es"><PrintButton /></LocaleProvider>);
        expect(screen.getByRole('button', { name: 'Imprimir' })).toBeInTheDocument();
        print.mockRestore();
    });
});
