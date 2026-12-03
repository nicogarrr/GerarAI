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
    afterEach(() => { cleanup(); vi.useRealTimers(); startSotpAgentsJob.mockReset(); getLatestSotpAgentsJob.mockReset(); refresh.mockReset(); });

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
        // Aunque el sondeo en vuelo termine con ÉXITO tras desmontar, no
        // puede refrescar la ruta ni reprogramar: el componente ya no está.
        await act(async () => { suelta({ status: 'succeeded', result: null }); });
        await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        expect(refresh).not.toHaveBeenCalled();
    });

    it('desmontar con el timer PENDIENTE (sin sondeo en vuelo): el poll no salta tras la limpieza', async () => {
        startSotpAgentsJob.mockResolvedValue({ status: 'running', result: null });
        const { unmount } = render(<SotpAgentsButton ticker="ACME" hasProposal={false} />);
        await act(async () => { fireEvent.click(screen.getByRole('button')); });
        await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
        unmount();
        await act(async () => { await vi.advanceTimersByTimeAsync(12000); });
        expect(getLatestSotpAgentsJob).not.toHaveBeenCalled();
    });

    it('un sondeo en marcha NO refresca la ruta: el refresco es solo para el trabajo terminado', async () => {
        await lanzarEnMarcha();
        getLatestSotpAgentsJob.mockResolvedValueOnce({ status: 'running', result: null });
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        expect(refresh).not.toHaveBeenCalled();
    });

    it('sin trabajo en marcha no hay vigilancia: el botón en reposo no sondea', async () => {
        render(<SotpAgentsButton hasProposal={false} ticker="AAPL" />);
        await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
        expect(getLatestSotpAgentsJob).not.toHaveBeenCalled();
        expect(refresh).not.toHaveBeenCalled();
    });

    it('backoff solo tras fallos SEGUIDOS: el primer reintento sale a los 4 s, el tercer intento espera 8, y un sondeo bueno reinicia', async () => {
        await lanzarEnMarcha();
        getLatestSotpAgentsJob.mockRejectedValueOnce(new Error('caído'));
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        // Un bache solo reintenta a los 4 s, como siempre.
        getLatestSotpAgentsJob.mockRejectedValueOnce(new Error('sigue caído'));
        // La recuperación ya está servida para cuando llegue el tercer intento.
        getLatestSotpAgentsJob.mockResolvedValue({ status: 'running', result: null });
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(2);
        // Dos fallos seguidos: el siguiente espera 8 s, no 4.
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(2);
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(3);
        // Recupera: los siguientes ticks vuelven a los 4 s normales (4 en 16 s).
        await act(async () => { await vi.advanceTimersByTimeAsync(16000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(7);
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(8);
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
