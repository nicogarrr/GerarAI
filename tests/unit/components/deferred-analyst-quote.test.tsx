import { render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';

// El panel lee su route handler GET con fetch (antes server action): aquí
// se mockea window.fetch con el contrato {data, error} de la ruta.
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('@/components/research/AnalystTargetsView', () => ({
    AnalystTargetsView: ({ data, headerQuote }: any) => <p>{data?.symbol} header={headerQuote?.price ?? 'none'}</p>,
}));
vi.mock('@/components/research/AnalystHistoryView', () => ({ AnalystHistoryView: ({ headerQuote }: any) => <p>history header={headerQuote?.price ?? 'none'}</p>, AnalystHistorySkeleton: () => <p role="status">loading</p> }));
import { DeferredAnalystTargets, DeferredAnalystHistory } from '@/components/research/DeferredAnalystPanels';

const fetchMock = vi.fn();
beforeEach(() => {
    vi.clearAllMocks();
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ data: { symbol: 'ASTS' }, error: null }) });
    vi.stubGlobal('fetch', fetchMock);
});

it('pasa la cotización de la cabecera al panel y espera a que resuelva antes de pintar', async () => {
    let resolve!: (value: any) => void;
    const quote = new Promise((r) => { resolve = r; });
    render(<DeferredAnalystTargets symbol="ASTS" quote={quote as any} />);
    await screen.findByRole('status');
    expect(screen.queryByText(/ASTS/)).not.toBeInTheDocument();
    resolve({ price: 31.29 });
    await screen.findByText('ASTS header=31.29');
});
it('sin quote (o quote nula) el panel pinta igual con header=none', async () => {
    const view = render(<DeferredAnalystTargets symbol="ASTS" />);
    await screen.findByText('ASTS header=none'); view.unmount();
    render(<DeferredAnalystTargets symbol="ASTS" quote={Promise.resolve(null)} />);
    await screen.findByText('ASTS header=none');
});

it('el historial también recibe la cotización de la cabecera y espera a que resuelva', async () => {
    let resolve!: (value: any) => void;
    const quote = new Promise((r) => { resolve = r; });
    render(<DeferredAnalystHistory symbol="ASTS" quote={quote as any} />);
    await screen.findByRole('status');
    expect(screen.queryByText(/history header=/)).not.toBeInTheDocument();
    resolve({ price: 31.29 });
    await screen.findByText('history header=31.29');
});
it('el historial sin quote pinta igual con header=none', async () => {
    render(<DeferredAnalystHistory symbol="ASTS" />);
    await screen.findByText('history header=none');
});
