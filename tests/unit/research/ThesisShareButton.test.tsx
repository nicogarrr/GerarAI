import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// ThesisShareButton (#6282): el token solo se ve al crearlo (en BD vive su
// hash), así que tras crear aparece la URL completa una vez; revocar quita el
// estado activo; los errores salen con role=alert, nunca un estado inventado.
const mocks = vi.hoisted(() => ({
    getThesisShareState: vi.fn(),
    createThesisShareLink: vi.fn(),
    revokeThesisShareLinks: vi.fn(),
}));
vi.mock('@/lib/actions/thesis-share.actions', () => ({
    getThesisShareState: mocks.getThesisShareState,
    createThesisShareLink: mocks.createThesisShareLink,
    revokeThesisShareLinks: mocks.revokeThesisShareLinks,
}));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => (key: string) => key,
    useLocale: () => 'es',
}));

import ThesisShareButton from '@/components/research/ThesisShareButton';

beforeEach(() => {
    mocks.getThesisShareState.mockReset();
    mocks.createThesisShareLink.mockReset();
    mocks.revokeThesisShareLinks.mockReset();
});

describe('ThesisShareButton', () => {
    it('sin enlace activo: solo crear; con enlace activo y sin URL: regenerar, revocar y aviso', () => {
        const { unmount } = render(<ThesisShareButton ticker="ASTS" initialActive={false} />);
        expect(screen.getByText('research.thesisDoc.shareCreate')).toBeTruthy();
        expect(screen.queryByText('research.thesisDoc.shareRevoke')).toBeNull();
        unmount();

        render(<ThesisShareButton ticker="ASTS" initialActive={true} />);
        expect(screen.getByText('research.thesisDoc.shareRegenerate')).toBeTruthy();
        expect(screen.getByText('research.thesisDoc.shareRevoke')).toBeTruthy();
        expect(screen.getByText('research.thesisDoc.shareActiveHint')).toBeTruthy();
    });

    it('crear: la URL completa aparece una sola vez y se copia al portapapeles', async () => {
        mocks.createThesisShareLink.mockResolvedValue({ ok: true, path: '/t/gts_nuevo' });
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });

        render(<ThesisShareButton ticker="ASTS" initialActive={false} />);
        fireEvent.click(screen.getByText('research.thesisDoc.shareCreate'));

        const input = await screen.findByLabelText('research.thesisDoc.shareUrlLabel');
        expect(mocks.createThesisShareLink).toHaveBeenCalledWith('ASTS');
        expect((input as HTMLInputElement).value).toBe(`${window.location.origin}/t/gts_nuevo`);

        fireEvent.click(screen.getByText('research.thesisDoc.shareCopy'));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/t/gts_nuevo`));
        expect(await screen.findByText('research.thesisDoc.shareCopied')).toBeTruthy();
    });

    it('crear falla: role=alert con el mensaje, sin cambiar el estado', async () => {
        mocks.createThesisShareLink.mockResolvedValue({ ok: false, message: 'La tesis no está publicada' });
        render(<ThesisShareButton ticker="ASTS" initialActive={false} />);
        fireEvent.click(screen.getByText('research.thesisDoc.shareCreate'));

        const alert = await screen.findByRole('alert');
        expect(alert.textContent).toBe('La tesis no está publicada');
        expect(screen.queryByLabelText('research.thesisDoc.shareUrlLabel')).toBeNull();
        expect(screen.queryByText('research.thesisDoc.shareRevoke')).toBeNull();
    });

    it('revocar: vuelve al estado sin enlace', async () => {
        mocks.revokeThesisShareLinks.mockResolvedValue({ ok: true, path: '' });
        render(<ThesisShareButton ticker="ASTS" initialActive={true} />);
        fireEvent.click(screen.getByText('research.thesisDoc.shareRevoke'));

        await screen.findByText('research.thesisDoc.shareCreate');
        expect(mocks.revokeThesisShareLinks).toHaveBeenCalledWith('ASTS');
        expect(screen.queryByText('research.thesisDoc.shareActiveHint')).toBeNull();
    });
    it('unknown status cannot create, replace or revoke a link; unsuccessful checks stay read-only', async () => {
        mocks.getThesisShareState.mockResolvedValueOnce(null).mockRejectedValueOnce(new Error('offline'));
        render(<ThesisShareButton ticker="TEST" initialActive={null} />);
        expect(screen.getByRole('status')).toHaveTextContent('ui.dataState.errorHint');
        const check = screen.getByRole('button', { name: 'common.actions.retry' });
        check.focus();
        for (let count = 1; count <= 2; count++) {
            fireEvent.click(check);
            await waitFor(() => expect(check).toHaveAttribute('aria-disabled', 'false'));
            expect(check).toHaveFocus();
            expect(mocks.getThesisShareState).toHaveBeenCalledTimes(count);
            expect(screen.getAllByRole('button')).toEqual([check]);
        }
        expect(mocks.getThesisShareState).toHaveBeenLastCalledWith('TEST');
        expect(mocks.createThesisShareLink).not.toHaveBeenCalled();
        expect(mocks.revokeThesisShareLinks).not.toHaveBeenCalled();
    });

    it.each([
        [true, 'research.thesisDoc.shareRegenerate'],
        [false, 'research.thesisDoc.shareCreate'],
    ])('only a confirmed status (%s) displays the correct action', async (active, action) => {
        mocks.getThesisShareState.mockResolvedValue({ active, created_at: null, last_used_at: null });
        render(<ThesisShareButton ticker="TEST" initialActive={null} />);
        fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
        await screen.findByRole('button', { name: action });
        expect(Boolean(screen.queryByRole('button', { name: 'research.thesisDoc.shareRevoke' }))).toBe(active);
        expect(screen.queryByLabelText('research.thesisDoc.shareUrlLabel')).not.toBeInTheDocument();
        expect(mocks.createThesisShareLink).not.toHaveBeenCalled();
        expect(mocks.revokeThesisShareLinks).not.toHaveBeenCalled();
    });

    it('single-flights checks and restores focus without clicking a write action', async () => {
        let settle!: (value: { active: boolean }) => void;
        mocks.getThesisShareState.mockReturnValue(new Promise(resolve => { settle = resolve; }));
        render(<ThesisShareButton ticker="TEST" initialActive={null} />);
        const check = screen.getByRole('button', { name: 'common.actions.retry' });
        check.focus();
        fireEvent.click(check);
        fireEvent.click(check);
        expect(check).toHaveAttribute('aria-disabled', 'true');
        expect(mocks.getThesisShareState).toHaveBeenCalledExactlyOnceWith('TEST');
        await act(async () => settle({ active: true }));
        const revoke = screen.getByRole('button', { name: 'research.thesisDoc.shareRevoke' });
        expect(revoke.parentElement).toHaveFocus();
        expect(mocks.createThesisShareLink).not.toHaveBeenCalled();
        expect(mocks.revokeThesisShareLinks).not.toHaveBeenCalled();
    });

    it('a refreshed unknown status removes write actions for the same ticker', () => {
        const view = render(<ThesisShareButton ticker="TEST" initialActive={false} />);
        expect(screen.getByRole('button', { name: 'research.thesisDoc.shareCreate' })).toBeEnabled();
        view.rerender(<ThesisShareButton ticker="TEST" initialActive={null} />);
        expect(screen.getAllByRole('button')).toEqual([screen.getByRole('button', { name: 'common.actions.retry' })]);
    });

    it('ignores a check that returns after an updated server snapshot arrives', async () => {
        let settle!: (value: { active: boolean }) => void;
        mocks.getThesisShareState.mockReturnValue(new Promise(resolve => { settle = resolve; }));
        const view = render(<ThesisShareButton ticker="TEST" initialActive={null} />);
        fireEvent.click(screen.getByRole('button', { name: 'common.actions.retry' }));
        view.rerender(<ThesisShareButton ticker="TEST" initialActive={true} />);
        await act(async () => settle({ active: false }));
        expect(screen.getByRole('button', { name: 'research.thesisDoc.shareRegenerate' })).toBeEnabled();
        expect(screen.queryByRole('button', { name: 'research.thesisDoc.shareCreate' })).not.toBeInTheDocument();
    });

});

describe('Acciones de compartir interrumpidas', () => {
    it.each([
        { active: false, key: 'research.thesisDoc.shareCreate', write: mocks.createThesisShareLink },
        { active: true, key: 'research.thesisDoc.shareRevoke', write: mocks.revokeThesisShareLinks },
    ])('si se interrumpe $key comprueba el estado antes de escribir de nuevo', async ({ active, key, write }) => {
        write.mockRejectedValueOnce(new Error('detalle interno'));
        mocks.getThesisShareState.mockResolvedValueOnce({ active: !active });
        render(<ThesisShareButton ticker="TEST" initialActive={active} />);
        fireEvent.click(screen.getByText(key));
        expect(await screen.findByRole('alert')).not.toHaveTextContent('detalle interno');
        const retry = screen.getByRole('button', { name: 'common.actions.retry' });
        expect(screen.getAllByRole('button')).toEqual([retry]);
        expect(mocks.getThesisShareState).not.toHaveBeenCalled();
        fireEvent.click(retry);
        await screen.findByText(active ? 'research.thesisDoc.shareCreate' : 'research.thesisDoc.shareRegenerate');
        expect(screen.queryByRole('alert')).toBeNull();
        expect(mocks.getThesisShareState).toHaveBeenCalledExactlyOnceWith('TEST');
        expect(write).toHaveBeenCalledTimes(1);
    });

    it('no vuelve a enseñar el enlace anterior si se pierde la respuesta al regenerarlo', async () => {
        mocks.createThesisShareLink.mockResolvedValueOnce({ ok: true, path: '/t/gts_original' })
            .mockRejectedValueOnce(new Error('offline'));
        render(<ThesisShareButton ticker="TEST" initialActive={false} />);
        fireEvent.click(screen.getByText('research.thesisDoc.shareCreate'));
        await screen.findByLabelText('research.thesisDoc.shareUrlLabel');
        fireEvent.click(screen.getByText('research.thesisDoc.shareRegenerate'));
        await screen.findByRole('alert');
        expect(screen.queryByRole('textbox')).toBeNull();
        expect(screen.queryByText('research.thesisDoc.shareCopy')).toBeNull();
        expect(screen.getByRole('button', { name: 'common.actions.retry' })).toBeEnabled();
    });

    it('conserva la URL de un solo uso si la revalidación confirma primero el mismo cambio', async () => {
        let resolve!: (value: { ok: true; path: string }) => void;
        mocks.createThesisShareLink.mockReturnValueOnce(new Promise(done => { resolve = done; }));
        const page = render(<ThesisShareButton ticker="TEST" initialActive={false} />);
        fireEvent.click(screen.getByText('research.thesisDoc.shareCreate'));
        page.rerender(<ThesisShareButton ticker="TEST" initialActive={true} />);
        await act(async () => resolve({ ok: true, path: '/t/gts_actual' }));
        expect(screen.getByRole('textbox')).toHaveValue(window.location.origin + '/t/gts_actual');
    });

    it('una escritura tardía no habilita compartir si el servidor ya pasó a estado desconocido', async () => {
        let resolve!: (value: { ok: true; path: string }) => void;
        mocks.createThesisShareLink.mockReturnValueOnce(new Promise(done => { resolve = done; }));
        const page = render(<ThesisShareButton ticker="TEST" initialActive={false} />);
        fireEvent.click(screen.getByText('research.thesisDoc.shareCreate'));
        page.rerender(<ThesisShareButton ticker="TEST" initialActive={null} />);
        await act(async () => resolve({ ok: true, path: '/t/gts_no_vigente' }));
        expect(screen.queryByRole('textbox')).toBeNull();
        expect(screen.getByRole('button', { name: 'common.actions.retry' })).toBeEnabled();
    });
});

it('un fallo del motor con escritura incierta también exige consultar antes de repetir', async () => {
    mocks.revokeThesisShareLinks.mockResolvedValueOnce({ ok: false, uncertain: true, message: 'Estado sin confirmar' });
    render(<ThesisShareButton ticker="TEST" initialActive={true} />);
    fireEvent.click(screen.getByText('research.thesisDoc.shareRevoke'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Estado sin confirmar');
    expect(screen.getAllByRole('button')).toEqual([screen.getByRole('button', { name: 'common.actions.retry' })]);
    expect(mocks.revokeThesisShareLinks).toHaveBeenCalledTimes(1);
});
