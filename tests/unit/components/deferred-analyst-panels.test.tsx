import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

// Los paneles leen sus route handlers GET con fetch (antes server actions
// EN SERIE, medido en prod 8-dic-2026): aquí se mockea window.fetch y se
// asienten las URLs pedidas, incluida la codificación del símbolo.
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('@/components/research/AnalystTargetsView', () => ({ AnalystTargetsView: ({ data, currency }: any) => <p>{data?.symbol ?? 'targets unavailable'} {currency}</p> }));
vi.mock('@/components/research/AnalystHistoryView', () => ({ AnalystHistoryView: ({ data }: any) => <p>{data?.symbol ?? 'history unavailable'}</p>, AnalystHistorySkeleton: () => <p>history loading</p> }));
import { DeferredAnalystTargets, DeferredAnalystHistory } from '@/components/research/DeferredAnalystPanels';
import MobileCollapse from '@/components/ui/mobile-collapse';

const fetchMock = vi.fn();
const ok = (data: unknown) => ({ ok: true, json: async () => ({ data, error: null }) });
const calls = (path: string) => fetchMock.mock.calls.filter(([url]) => String(url).includes(path));

let desktop = false;
let changed: () => void;
beforeEach(() => {
    vi.clearAllMocks(); desktop = false;
    fetchMock.mockImplementation((url: unknown) => Promise.resolve(
        String(url).includes('/analyst-targets') ? ok({ symbol: 'AAPL targets' }) : ok({ symbol: 'AAPL history' }),
    ));
    vi.stubGlobal('fetch', fetchMock);
    vi.stubGlobal('matchMedia', vi.fn(() => ({ matches: desktop, addEventListener: (_: string, cb: () => void) => { changed = cb; }, removeEventListener: vi.fn() })));
});
it('mobile hidden panel does no read; open loads once and close/reopen retains it', async () => {
    render(<MobileCollapse deferMount title="Analistas"><DeferredAnalystTargets symbol="AAPL" currency="USD" /></MobileCollapse>);
    expect(calls('/analyst-targets')).toHaveLength(0);
    const button = screen.getByRole('button', { name: 'Analistas' }); fireEvent.click(button);
    await screen.findByText('AAPL targets USD'); expect(calls('/analyst-targets')).toHaveLength(1);
    fireEvent.click(button); fireEvent.click(button); expect(calls('/analyst-targets')).toHaveLength(1);
});
it('desktop loads immediately and viewport transition activates hidden mobile content', async () => {
    desktop = true;
    const view = render(<MobileCollapse deferMount title="History"><DeferredAnalystHistory symbol="AAPL" /></MobileCollapse>);
    await screen.findByText('AAPL history'); expect(calls('/analyst-history')).toHaveLength(1); view.unmount();
    desktop = false;
    render(<MobileCollapse deferMount title="History"><DeferredAnalystHistory symbol="MSFT" /></MobileCollapse>);
    expect(calls('/analyst-history')).toHaveLength(1);
    await act(async () => { desktop = true; changed(); });
    await waitFor(() => expect(calls('/analyst-history')).toHaveLength(2));
});
it('asks its own GET route per panel with the symbol URL-encoded', async () => {
    render(<DeferredAnalystTargets symbol="A^B" />);
    await screen.findByText('AAPL targets');
    expect(calls('/analyst-targets')[0]?.[0]).toBe('/api/companies/A%5EB/analyst-targets');
});
it('reuses initial targets promise instead of a duplicate fetch; failed reads show unavailable', async () => {
    const view = render(<DeferredAnalystTargets symbol="AAPL" initial={Promise.resolve({ symbol: 'shared' } as any)} />);
    await screen.findByText('shared'); expect(fetchMock).not.toHaveBeenCalled(); view.unmount();
    fetchMock.mockRejectedValue(new Error('offline'));
    render(<DeferredAnalystHistory symbol="AAPL" />); await screen.findByText('history unavailable');
});
it('symbol change/unmount ignores old result, retaining no stale company data', async () => {
    let resolve!: (value: any) => void;
    fetchMock.mockImplementationOnce(() => new Promise(r => { resolve = r; }));
    const view = render(<DeferredAnalystTargets symbol="AAPL" />);
    expect(screen.getByRole('status')).toBeInTheDocument();
    view.rerender(<DeferredAnalystTargets symbol="MSFT" />);
    await screen.findByText('AAPL targets');
    await act(async () => resolve(ok({ symbol: 'obsolete AAPL' })));
    expect(screen.queryByText('obsolete AAPL')).not.toBeInTheDocument();
    view.unmount();
});
