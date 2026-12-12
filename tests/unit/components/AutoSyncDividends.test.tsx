import { act, render, screen, waitFor } from '@testing-library/react';
import { StrictMode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const syncPortfolioDividends = vi.hoisted(() => vi.fn());
const refresh = vi.hoisted(() => vi.fn());

vi.mock('@/lib/actions/portfolio.actions', () => ({ syncPortfolioDividends }));
vi.mock('next/navigation', () => { const router = { refresh }; return { useRouter: () => router }; });

import AutoSyncDividends from '@/components/portfolio/AutoSyncDividends';

beforeEach(() => {
    sessionStorage.clear();
    syncPortfolioDividends.mockReset().mockResolvedValue(undefined);
    refresh.mockReset();
});

describe('AutoSyncDividends', () => {
    it('sincroniza una vez por sesión y refresca la cartera', async () => {
        render(<AutoSyncDividends userId="u-1" />);

        await waitFor(() => expect(syncPortfolioDividends).toHaveBeenCalledWith('u-1'));
        expect(refresh).toHaveBeenCalled();
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:u-1')).toBe('done');
    });

    it('no repite la sincronización en un segundo montaje de la misma sesión', async () => {
        sessionStorage.setItem('gerarai:dividends-auto-sync:u-1', 'done');
        render(<AutoSyncDividends userId="u-1" />);

        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(syncPortfolioDividends).not.toHaveBeenCalled();
    });
});

describe('AutoSyncDividends: estados y concurrencia', () => {
    it('working conserva el aviso y la marca running hasta resolver; luego done oculta el aviso', async () => {
        let resolve!: () => void;
        syncPortfolioDividends.mockImplementation(() => new Promise<void>((r) => { resolve = r; }));
        const view = render(<AutoSyncDividends userId="u-1" />);
        expect(screen.getByRole('status')).toBeInTheDocument();
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:u-1')).toBe('running');
        expect(refresh).not.toHaveBeenCalled();
        await act(async () => { resolve(); });
        expect(view.container).toBeEmptyDOMElement();
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:u-1')).toBe('done');
        expect(refresh).toHaveBeenCalledTimes(1);
    });

    it('fallo muestra autoSyncFailed, retira la marca y no refresca', async () => {
        syncPortfolioDividends.mockImplementation(() => Promise.reject(new Error('down')));
        render(<AutoSyncDividends userId="u-1" />);
        await waitFor(() => expect(screen.getByRole('status')).toHaveClass('text-amber-300'));
        expect(screen.getByRole('status')).toHaveTextContent('No se pudo sincronizar automáticamente; usa «Sincronizar dividendos».');
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:u-1')).toBeNull();
        expect(refresh).not.toHaveBeenCalled();
    });

    it('un segundo montaje espera running y refresca cuando finaliza la ingesta compartida', async () => {
        let resolve!: () => void;
        syncPortfolioDividends.mockImplementation(() => new Promise<void>((r) => { resolve = r; }));
        const first = render(<AutoSyncDividends userId="u-shared" />);
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:u-shared')).toBe('running');
        first.unmount();
        render(<AutoSyncDividends userId="u-shared" />);
        expect(syncPortfolioDividends).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('status')).toHaveTextContent('Sincronizando dividendos por primera vez');
        await act(async () => { resolve(); });
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(screen.queryByRole('status')).toBeNull();
    });

    it('StrictMode no duplica la sincronización en sus dos efectos', async () => {
        let resolve!: () => void;
        syncPortfolioDividends.mockImplementation(() => new Promise<void>((r) => { resolve = r; }));
        render(<StrictMode><AutoSyncDividends userId="strict" /></StrictMode>);
        expect(syncPortfolioDividends).toHaveBeenCalledTimes(1);
        await act(async () => { resolve(); });
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:strict')).toBe('done');
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(screen.queryByRole('status')).toBeNull();
    });

    it.each([false, true])('sin sessionStorage intenta igualmente (fallo=%s)', async (fails) => {
        vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('denied'); });
        vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied'); });
        vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => { throw new Error('denied'); });
        syncPortfolioDividends.mockImplementation(() => fails ? Promise.reject(new Error('down')) : Promise.resolve());
        const view = render(<AutoSyncDividends userId="private" />);
        await waitFor(() => expect(syncPortfolioDividends).toHaveBeenCalledWith('private'));
        if (fails) {
            await waitFor(() => expect(screen.getByRole('status')).toHaveClass('text-amber-300'));
            expect(refresh).not.toHaveBeenCalled();
        } else {
            await waitFor(() => expect(view.container).toBeEmptyDOMElement());
            expect(refresh).toHaveBeenCalledTimes(1);
        }
    });
});

it('una marca running huérfana de otra página no deja la proyección bloqueada', async () => {
    sessionStorage.setItem('gerarai:dividends-auto-sync:orphan', 'running');
    const view = render(<AutoSyncDividends userId="orphan" />);
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(syncPortfolioDividends).toHaveBeenCalledTimes(1);
    expect(view.container).toBeEmptyDOMElement();
});

describe('AutoSyncDividends: cobertura cero no es «hecho» (A15)', () => {
    it('200 con 0 empresas sincronizadas muestra fallo y no marca done', async () => {
        syncPortfolioDividends.mockResolvedValue({ companies: 3, synced: 0, unavailable: 3 });
        render(<AutoSyncDividends userId="u-zero" />);
        await waitFor(() => expect(screen.getByRole('status')).toHaveClass('text-amber-300'));
        expect(sessionStorage.getItem('gerarai:dividends-auto-sync:u-zero')).toBeNull();
        expect(refresh).not.toHaveBeenCalled();
    });
});
