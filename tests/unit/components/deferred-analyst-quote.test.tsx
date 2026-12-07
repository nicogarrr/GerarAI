import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
const m = vi.hoisted(() => ({ targets: vi.fn() }));
vi.mock('@/lib/actions/analyst-panels.actions', () => ({ readAnalystTargets: m.targets, readAnalystHistory: vi.fn() }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));
vi.mock('@/components/research/AnalystTargetsView', () => ({
    AnalystTargetsView: ({ data, headerQuote }: any) => <p>{data?.symbol} header={headerQuote?.price ?? 'none'}</p>,
}));
vi.mock('@/components/research/AnalystHistoryView', () => ({ AnalystHistoryView: () => null, AnalystHistorySkeleton: () => null }));
import { DeferredAnalystTargets } from '@/components/research/DeferredAnalystPanels';

it('pasa la cotización de la cabecera al panel y espera a que resuelva antes de pintar', async () => {
    m.targets.mockResolvedValue({ symbol: 'ASTS' });
    let resolve!: (value: any) => void;
    const quote = new Promise((r) => { resolve = r; });
    render(<DeferredAnalystTargets symbol="ASTS" quote={quote as any} />);
    await screen.findByRole('status');
    expect(screen.queryByText(/ASTS/)).not.toBeInTheDocument();
    resolve({ price: 31.29 });
    await screen.findByText('ASTS header=31.29');
});
it('sin quote (o quote nula) el panel pinta igual con header=none', async () => {
    m.targets.mockResolvedValue({ symbol: 'ASTS' });
    const view = render(<DeferredAnalystTargets symbol="ASTS" />);
    await screen.findByText('ASTS header=none'); view.unmount();
    render(<DeferredAnalystTargets symbol="ASTS" quote={Promise.resolve(null)} />);
    await screen.findByText('ASTS header=none');
});
