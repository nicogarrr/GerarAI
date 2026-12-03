import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

const { startSotpAgentsJob, getLatestSotpAgentsJob, refresh } = vi.hoisted(() => ({
    startSotpAgentsJob: vi.fn(),
    getLatestSotpAgentsJob: vi.fn(),
    refresh: vi.fn(),
}));
vi.mock('@/lib/actions/sotp.actions', () => ({ startSotpAgentsJob, getLatestSotpAgentsJob }));
const router = { refresh: (...args: unknown[]) => refresh(...args) };
vi.mock('next/navigation', () => ({ useRouter: () => router }));

import SotpAgentsButton from '@/components/research/SotpAgentsButton';

const lanzarEnMarcha = async () => {
    startSotpAgentsJob.mockResolvedValue({ status: 'running', result: null });
    render(<SotpAgentsButton ticker="ACME" hasProposal={false} />);
    await act(async () => { fireEvent.click(screen.getByRole('button')); });
    await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
};

describe('SotpAgentsButton: vigilancia del trabajo', () => {
    beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
    afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); });

    it('un sondeo fallido no mata la vigilancia: reintenta, limpia el aviso y refresca al terminar', async () => {
        await lanzarEnMarcha();
        getLatestSotpAgentsJob.mockRejectedValueOnce(new Error('bache de red'));
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(screen.getByRole('alert')).toBeInTheDocument();
        // El trabajo sigue activo: hay un segundo sondeo a los 4 s.
        getLatestSotpAgentsJob.mockResolvedValueOnce({ status: 'succeeded', result: null });
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(2);
        expect(screen.queryByRole('alert')).toBeNull();
        expect(refresh).toHaveBeenCalledTimes(1);
    });

    it('desmontar con un sondeo en vuelo: no se reprograma ni se pisa estado tras la limpieza', async () => {
        startSotpAgentsJob.mockResolvedValue({ status: 'running', result: null });
        const { unmount } = render(<SotpAgentsButton ticker="ACME" hasProposal={false} />);
        await act(async () => { fireEvent.click(screen.getByRole('button')); });
        await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
        let suelta!: (v: { status: string; result: null }) => void;
        getLatestSotpAgentsJob.mockReturnValueOnce(new Promise((resolve) => { suelta = resolve; }));
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        unmount();
        await act(async () => { suelta({ status: 'running', result: null }); });
        await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        expect(refresh).not.toHaveBeenCalled();
    });

    it('el aviso de error de un bache no se queda pegado tras un sondeo bueno aunque el trabajo siga activo', async () => {
        await lanzarEnMarcha();
        getLatestSotpAgentsJob.mockRejectedValueOnce(new Error('bache de red'));
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(screen.getByRole('alert')).toBeInTheDocument();
        getLatestSotpAgentsJob.mockResolvedValueOnce({ status: 'running', result: null });
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByRole('status')).toBeInTheDocument();
    });
});
