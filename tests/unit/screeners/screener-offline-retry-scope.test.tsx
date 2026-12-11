import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const router = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => router }));
import { BackendOfflineRetryScope, ScopedBackendOfflineRetry } from '@/components/system/BackendOfflineAutoRetry';

const Workspace = ({ failures }: { failures: number }) => (
    <BackendOfflineRetryScope>
        {Array.from({ length: failures }, (_, i) => <ScopedBackendOfflineRetry key={i} />)}
    </BackendOfflineRetryScope>
);

beforeEach(() => { router.refresh.mockReset(); sessionStorage.clear(); vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); sessionStorage.clear(); });

describe('Screener page retry scope', () => {
    it.each([1, 2, 3])('starts one budget at %s independent outages', async (failures) => {
        render(<Workspace failures={failures} />);
        expect(screen.getAllByRole('status')).toHaveLength(1);
        for (const [i, delay] of [5000, 10000, 20000, 40000].entries()) {
            await act(async () => { await vi.advanceTimersByTimeAsync(delay); });
            expect(router.refresh).toHaveBeenCalledTimes(i + 1);
        }
        await act(async () => { await vi.advanceTimersByTimeAsync(45000); });
        expect(router.refresh).toHaveBeenCalledTimes(4);
    });

    it('does not duplicate the timer when a second outage streams in and stops on recovery', async () => {
        const view = render(<Workspace failures={1} />);
        await act(async () => { await vi.advanceTimersByTimeAsync(4999); });
        view.rerender(<Workspace failures={2} />);
        await act(async () => { await vi.advanceTimersByTimeAsync(1); });
        expect(router.refresh).toHaveBeenCalledTimes(1);
        view.rerender(<Workspace failures={0} />);
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        await act(async () => { await vi.advanceTimersByTimeAsync(40000); });
        expect(router.refresh).toHaveBeenCalledTimes(1);
    });
});
