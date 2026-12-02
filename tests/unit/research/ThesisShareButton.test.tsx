import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// ThesisShareButton (#6282): el token solo se ve al crearlo (en BD vive su
// hash), así que tras crear aparece la URL completa una vez; revocar quita el
// estado activo; los errores salen con role=alert, nunca un estado inventado.
const mocks = vi.hoisted(() => ({
    createThesisShareLink: vi.fn(),
    revokeThesisShareLinks: vi.fn(),
}));
vi.mock('@/lib/actions/thesis-share.actions', () => ({
    createThesisShareLink: mocks.createThesisShareLink,
    revokeThesisShareLinks: mocks.revokeThesisShareLinks,
}));
vi.mock('@/lib/i18n/client', () => ({
    useT: () => (key: string) => key,
    useLocale: () => 'es',
}));

import ThesisShareButton from '@/components/research/ThesisShareButton';

beforeEach(() => {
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
});
