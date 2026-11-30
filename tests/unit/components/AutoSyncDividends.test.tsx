import { render, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const syncPortfolioDividends = vi.hoisted(() => vi.fn());
const refresh = vi.hoisted(() => vi.fn());

vi.mock('@/lib/actions/portfolio.actions', () => ({ syncPortfolioDividends }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh }) }));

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
