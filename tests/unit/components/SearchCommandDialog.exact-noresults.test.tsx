import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    push: vi.fn(), prefetch: vi.fn(), search: vi.fn(), popular: vi.fn(), loadPopular: vi.fn(),
    close: vi.fn(), scrollHash: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: m.push, prefetch: m.prefetch }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({ searchStocksWithStatus: (q: string) => m.search(q) }));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({ fetchPopularStocks: (...a: unknown[]) => m.popular(...a) }));
vi.mock('@/lib/popular-stocks-loader', () => ({ loadPopularStocks: (...a: unknown[]) => m.loadPopular(...a) }));
vi.mock('@/lib/search/search-command-store', () => ({ closeSearchCommand: () => m.close() }));
vi.mock('@/lib/search/scroll-to-hash', async (orig) => ({
    ...(await orig<typeof import('@/lib/search/scroll-to-hash')>()),
    scrollToHashAnchor: (h: string) => m.scrollHash(h),
}));
import { LocaleProvider } from '@/lib/i18n/client';
import SearchCommandDialog from '@/components/SearchCommandDialog';

function mount() {
    render(<LocaleProvider locale="es"><SearchCommandDialog open={true} initialStocks={[]} getFocusTarget={() => null} /></LocaleProvider>);
}
const type = (v: string) => fireEvent.change(screen.getByRole('combobox'), { target: { value: v } });

beforeEach(() => {
    Object.values(m).forEach((fn) => fn.mockReset());
    m.search.mockResolvedValue({ status: 'ok', stocks: [] });
    m.loadPopular.mockResolvedValue([]);
});

describe('auditoría #7785: QA 21-oct', () => {
    it('con comando exacto («asts fa») y 0 acciones NO se pinta «Sin resultados»', async () => {
        mount();
        type('asts fa');
        const cmd = await screen.findByRole('option', { name: /ASTS FA/ });
        expect(cmd).toBeInTheDocument();
        await waitFor(() => expect(m.search).toHaveBeenCalled());
        expect(screen.queryByText(/Sin resultados/)).toBeNull();
    });
    it('con comando parcial («asts f») y 0 acciones tampoco se pinta', async () => {
        mount();
        type('asts f');
        await screen.findByRole('option', { name: /ASTS FA/ });
        expect(screen.queryByText(/Sin resultados/)).toBeNull();
    });
});
