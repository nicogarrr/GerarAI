import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { StrategyAuditRunButton } from '@/components/strategyLab/StrategyAuditRunButton';

const run = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/strategy-lab.actions', () => ({ runStrategyAudit: run }));

it('announces insufficient data rather than a server error for a short sample', async () => {
    run.mockResolvedValueOnce({ estado: 'historia_insuficiente' });
    render(<StrategyAuditRunButton />);
    fireEvent.click(screen.getByTestId('strategy-audit-run'));
    expect(await screen.findByRole('status')).toHaveTextContent(/datos insuficientes/i);
    expect(run).toHaveBeenCalledTimes(1);
});
