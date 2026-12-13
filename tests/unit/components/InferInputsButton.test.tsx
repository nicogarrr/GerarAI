import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const inferThesisInputs = vi.hoisted(() => vi.fn());
const showErrorToast = vi.hoisted(() => vi.fn());
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn() }));
const fetchAiAvailability = vi.hoisted(() => vi.fn());

vi.mock('@/lib/actions/research.actions', () => ({ inferThesisInputs }));
vi.mock('@/lib/ai/ai-availability-fetch', () => ({ fetchAiAvailability }));
vi.mock('@/lib/toast', () => ({ showErrorToast }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));
// El componente usa lazyToast (import dinamico de sonner): mockear 'sonner'
// dejaba ese import asincrono en el camino y, con la VM cargada, el toast
// tardaba mas que el asyncUtilTimeout (5 s) -> falso rojo intermitente
// (A17: dos corridas, dos tests distintos). Mock directo de la fachada.
vi.mock('@/lib/lazy-toast', () => ({ lazyToast: toast }));

import InferInputsButton from '@/components/research/InferInputsButton';

vi.mock('@/lib/research/framework-terms', () => ({ frameworkTerm: (key: string) => `etiqueta:${key}` }));
vi.mock('@/lib/research/metric-labels', () => ({ metricLabel: (key: string) => key }));

describe('InferInputsButton', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        fetchAiAvailability.mockResolvedValue({
            feature: 'analysis', state: 'unverified', can_start: true,
            reason: 'not_probed', retry_after_seconds: null, resets_at: null,
        });
    });

    it('muestra lo inferido marcado como estimado con su base y su fuente', async () => {
        inferThesisInputs.mockResolvedValue({
            inferred: [{
                inputKey: 'monthly_arpu',
                value: 9.5,
                unit: 'usd/subscriber/month',
                base: 'Dado el comunicado Q3, inferimos 9,5.',
                sourceUrls: ['https://investors.example.com/press/2026-q3'],
            }],
            pending: [],
            requiresRegeneration: true,
        });
        render(<InferInputsButton ticker="ASTS" locale="es" />);

        await waitFor(() => expect(screen.getByRole('button', { name: /inferencia cerebro/i })).not.toBeDisabled());
        fireEvent.click(screen.getByRole('button', { name: /inferencia cerebro/i }));

        await waitFor(() => expect(toast.success).toHaveBeenCalled());
        const status = await screen.findByRole('status');
        expect(status).toHaveTextContent(/inferido por el cerebro \(estimado\)/i);
        expect(status).toHaveTextContent('etiqueta:monthly_arpu: 9.5');
        expect(status).toHaveTextContent('Dado el comunicado Q3, inferimos 9,5.');
        expect(status.querySelector('a')).toHaveAttribute('href', 'https://investors.example.com/press/2026-q3');
        expect(toast.warning).not.toHaveBeenCalled();
    });

    it('sin base suficiente no celebra: aviso y nada inferido', async () => {
        inferThesisInputs.mockResolvedValue({
            inferred: [],
            pending: [{ inputKey: 'monthly_arpu', reason: 'sin_fuentes' }],
            requiresRegeneration: false,
        });
        render(<InferInputsButton ticker="ASTS" locale="es" />);

        await waitFor(() => expect(screen.getByRole('button', { name: /inferencia cerebro/i })).not.toBeDisabled());
        fireEvent.click(screen.getByRole('button', { name: /inferencia cerebro/i }));

        await waitFor(() => expect(toast.warning).toHaveBeenCalled());
        expect(screen.getByRole('status')).toHaveTextContent(/siguen pendientes/i);
        expect(toast.success).not.toHaveBeenCalled();
    });

    it('fallo de red: el Reintentar del toast vuelve a inferir', async () => {
        inferThesisInputs.mockRejectedValueOnce(new Error('Failed to fetch'))
            .mockResolvedValue({ inferred: [], pending: [], requiresRegeneration: false });
        render(<InferInputsButton ticker="ASTS" locale="es" />);

        await waitFor(() => expect(screen.getByRole('button', { name: /inferencia cerebro/i })).not.toBeDisabled());
        fireEvent.click(screen.getByRole('button', { name: /inferencia cerebro/i }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        const retry = showErrorToast.mock.calls[0][1].onRetry as () => void;
        retry();

        await waitFor(() => expect(toast.warning).toHaveBeenCalled());
        expect(inferThesisInputs).toHaveBeenCalledTimes(2);
        expect(inferThesisInputs.mock.calls[1]).toEqual(['ASTS']);
    });

    it('el Reintentar pasa por startTransition: el botón queda ocupado durante el reintento', async () => {
        let release: (value: unknown) => void = () => {};
        inferThesisInputs.mockRejectedValueOnce(new Error('Failed to fetch'))
            .mockReturnValueOnce(new Promise((r) => { release = r as (value: unknown) => void; }));
        render(<InferInputsButton ticker="ASTS" locale="es" />);

        await waitFor(() => expect(screen.getByRole('button', { name: /inferencia cerebro/i })).not.toBeDisabled());
        fireEvent.click(screen.getByRole('button', { name: /inferencia cerebro/i }));
        await waitFor(() => expect(showErrorToast).toHaveBeenCalledTimes(1));
        const retry = showErrorToast.mock.calls[0][1].onRetry as () => void;
        retry();

        await waitFor(() => expect(screen.getByRole('button')).toHaveAttribute('aria-busy', 'true'));
        release({ inferred: [], pending: [], requiresRegeneration: false });
        await waitFor(() => expect(toast.warning).toHaveBeenCalled());
    });

    it('en pausa por cuota: aviso con fecha y botón deshabilitado, sin llamar al backend (A16)', async () => {
        fetchAiAvailability.mockResolvedValue({
            feature: 'analysis', state: 'paused', can_start: false,
            reason: 'quota', retry_after_seconds: 3600, resets_at: '2999-12-13T00:00:00Z',
        });
        render(<InferInputsButton ticker="ASTS" locale="es" />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.getByText(/La cuota se renueva el/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /inferencia cerebro/i })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: /inferencia cerebro/i }));
        expect(inferThesisInputs).not.toHaveBeenCalled();
        expect(fetchAiAvailability).toHaveBeenCalledWith('analysis');
    });
});
