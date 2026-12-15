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
import { LocaleProvider } from '@/lib/i18n/client';

const lanzarEnMarcha = async () => {
    startSotpAgentsJob.mockResolvedValue({ status: 'running', result: null });
    render(<SotpAgentsButton ticker="ACME" hasProposal={false} />);
    await act(async () => { fireEvent.click(screen.getByRole('button')); });
    await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
};

describe('SotpAgentsButton: vigilancia del trabajo', () => {
    beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); });
    afterEach(() => { cleanup(); vi.useRealTimers(); startSotpAgentsJob.mockReset(); getLatestSotpAgentsJob.mockReset(); refresh.mockReset(); });

    it.each([
        ['es', 'En cola', 'Los agentes están trabajando', 'Listo: ya tienes'],
        ['en', 'Queued', 'The agents are working', 'Done: the new proposal'],
    ] as const)('distingue cola, ejecución y éxito (%s) sin cambiar el sondeo', async (locale, queued, running, done) => {
        startSotpAgentsJob.mockResolvedValue({ status: 'queued', result: null });
        getLatestSotpAgentsJob
            .mockResolvedValueOnce({ status: 'running', result: null })
            .mockResolvedValueOnce({ status: 'succeeded', result: { status: 'stored' } });
        render(<LocaleProvider locale={locale}><SotpAgentsButton ticker="ACME" hasProposal={false} /></LocaleProvider>);
        await act(async () => { fireEvent.click(screen.getByRole('button')); });
        expect(screen.getByRole('status')).toHaveTextContent(queued);
        expect(screen.getByRole('status')).not.toHaveTextContent(running);
        expect(screen.getByRole('button')).toBeDisabled();
        expect(refresh).not.toHaveBeenCalled();

        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(screen.getByRole('status')).toHaveTextContent(running);
        expect(refresh).not.toHaveBeenCalled();

        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(screen.getByRole('status')).toHaveTextContent(done);
        expect(screen.getByRole('button')).toBeEnabled();
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(startSotpAgentsJob).toHaveBeenCalledTimes(1);
    });

    it('un fallo terminal no se presenta como cola, ejecución o éxito', async () => {
        startSotpAgentsJob.mockResolvedValue({ status: 'queued', result: null });
        getLatestSotpAgentsJob.mockResolvedValueOnce({ status: 'failed', result: null });
        render(<LocaleProvider locale="es"><SotpAgentsButton ticker="ACME" hasProposal={false} /></LocaleProvider>);
        await act(async () => { fireEvent.click(screen.getByRole('button')); });
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(screen.getByRole('status')).toHaveTextContent('Los agentes no dejaron propuesta.');
        expect(screen.getByRole('button')).toBeEnabled();
        expect(refresh).not.toHaveBeenCalled();
    });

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

    it('desmontar con un sondeo en vuelo RECHAZADO: no se reprograma ningún reintento', async () => {
        startSotpAgentsJob.mockResolvedValue({ status: 'running', result: null });
        const { unmount } = render(<SotpAgentsButton ticker="ACME" hasProposal={false} />);
        await act(async () => { fireEvent.click(screen.getByRole('button')); });
        await waitFor(() => expect(screen.getByRole('status')).toBeInTheDocument());
        let falla!: (e: Error) => void;
        getLatestSotpAgentsJob.mockReturnValueOnce(new Promise((_, reject) => { falla = reject; }));
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        unmount();
        // El rechazo llega tras desmontar: la reprogramación también está vedada.
        await act(async () => { falla(new Error('red caída')); });
        await act(async () => { await vi.advanceTimersByTimeAsync(40000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
    });

    it('el backoff tiene tope de 30 s: el quinto intento sale a los 30 s clavados, ni antes ni más tarde', async () => {
        await lanzarEnMarcha();
        getLatestSotpAgentsJob.mockRejectedValue(new Error('backend caído'));
        // Fallos seguidos: reintentos a 4, 8 y 16 s (sondeos en 4, 12 y 28 s).
        await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(1);
        await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(2);
        await act(async () => { await vi.advanceTimersByTimeAsync(16000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(3);
        // El cuarto fallo (sondeo en t=32 s) pediría 32 s: el tope lo deja en 30.
        await act(async () => { await vi.advanceTimersByTimeAsync(16000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(4);
        // 17 s después aún no hay sondeo (un tope de 29 s lo habría soltado ya)...
        await act(async () => { await vi.advanceTimersByTimeAsync(17000); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(4);
        // ...y al cumplir los 30 s clavados, sí (sin tope saldría a los 32; a los 62,5 s no puede haber salido).
        await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
        expect(getLatestSotpAgentsJob).toHaveBeenCalledTimes(5);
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
