import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    // Objeto estable: el botón usa `router.refresh()` en el enlace a la tesis.
    router: { refresh: vi.fn(), push: vi.fn() },
    searchParams: { get: vi.fn(() => null) },
    start: vi.fn(),
    latest: vi.fn(),
    status: vi.fn(),
    availabilityRefresh: vi.fn(),
    availability: null as null | Record<string, unknown>,
}));

vi.mock('next/navigation', () => ({
    useRouter: () => m.router,
    useSearchParams: () => m.searchParams,
}));
// La puerta de disponibilidad de IA (main) deshabilita el botón si no se
// puede generar: sin este mock el click no llega nunca a startThesisJob.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => m.availability ?? ({
        status: { feature: 'thesis', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null },
        failed: false,
        checking: false,
        canStart: true,
        refresh: m.availabilityRefresh,
        refreshStatus: async () => ({ kind: 'known', status: { feature: 'thesis', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null } }),
    }),
    AiAvailabilityNotice: ({ failFastQuota }: { failFastQuota?: boolean }) => failFastQuota ? <div data-testid="ai-notice" /> : null,
}));
vi.mock('@/lib/actions/thesis-jobs.actions', () => ({
    startThesisJob: m.start,
    getThesisJobStatus: m.status,
}));
vi.mock('@/lib/research/thesis-jobs-fetch', () => ({ fetchLatestThesisJob: m.latest }));

import ThesisGenerateButton from '@/components/research/ThesisGenerateButton';
import { LocaleProvider } from '@/lib/i18n/client';
import type { ThesisJobStatus } from '@/lib/actions/thesis-jobs.actions';

const realCrypto = globalThis.crypto;

function runningJob(): ThesisJobStatus {
    return {
        id: 42,
        ticker: 'TEST',
        status: 'running',
        attempt: 1,
        created_at: null,
        current_phase: null,
        error_class: null,
        error_message: null,
        finished_at: null,
        force: true,
        phases: [],
        result: null,
        started_at: null,
        total_phases: 0,
        workflow_name: 'thesis',
    };
}

beforeEach(() => {
    vi.resetAllMocks();
    m.availability = null;
    m.availabilityRefresh.mockResolvedValue(true);
    m.latest.mockResolvedValue(null);
    m.start.mockResolvedValue(runningJob());
    m.status.mockResolvedValue(runningJob());
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('ThesisGenerateButton: feedback honesto', () => {
    it('envía con un request_id de fallback si crypto.randomUUID no existe', async () => {
        // Contexto no seguro: crypto existe pero no expone randomUUID. Antes el
        // TypeError se caía al catch y se decía "envío no confirmado" sin enviar.
        vi.stubGlobal('crypto', {
            getRandomValues: realCrypto.getRandomValues.bind(realCrypto),
        });

        render(<ThesisGenerateButton ticker="TEST" />);
        fireEvent.click(await screen.findByRole('button', { name: 'Generar tesis' }));

        await waitFor(() => expect(m.start).toHaveBeenCalledOnce());
        const requestId: unknown = m.start.mock.calls[0][2];
        expect(typeof requestId).toBe('string');
        expect(requestId).toMatch(/^thesis-/);
        expect(screen.queryByText(/No se pudo confirmar el envío/)).not.toBeInTheDocument();
    }, 20000);

    it('avisa del fallo de red en el polling y permite consultar de nuevo', async () => {
        m.latest.mockResolvedValue(runningJob());
        m.status.mockRejectedValueOnce(new Error('offline'));

        render(<ThesisGenerateButton ticker="TEST" />);

        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo consultar el estado');
        expect(screen.queryByText(/Estado desconocido/)).not.toBeInTheDocument();
        expect(m.router.refresh).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole('button', { name: 'Consultar ahora' }));

        await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
        expect(m.status).toHaveBeenCalledTimes(2);
        expect(m.status).toHaveBeenCalledWith(42);
        expect(m.router.refresh).not.toHaveBeenCalled();
    }, 20000);

    it('anuncia la generación con evidencia parcial sin tratarla como un fallo del trabajo', async () => {
        m.start.mockResolvedValue({
            ...runningJob(), status: 'succeeded', result: { version: 9, evidence_degraded: true },
        });
        render(<ThesisGenerateButton ticker="TEST" />);
        fireEvent.click(await screen.findByRole('button', { name: 'Generar tesis' }));
        const receipt = await screen.findByRole('status');
        expect(receipt).toHaveTextContent('Evidencia parcial');
        expect(receipt).toHaveTextContent('Tesis v9 generada');
        expect(screen.getByRole('link', { name: 'Tesis actual' })).toHaveAttribute('href', '/research/TEST?view=thesis');
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('muestra el fallo de un trabajo conocido en lenguaje claro, sin la clase cruda', async () => {
        m.latest.mockResolvedValue({ ...runningJob(), status: 'failed', error_class: 'FreeLLMUnavailable' });
        render(<ThesisGenerateButton ticker="TEST" />);
        expect(await screen.findByRole('alert')).toHaveTextContent('La generación falló. La vía de IA configurada no está disponible.');
        expect(screen.queryByText(/FreeLLMUnavailable|cuota agotada/)).not.toBeInTheDocument();
        expect(m.start).not.toHaveBeenCalled();
    });

    it('cuota en pausa sin ruta activa: bloquea otro intento y no repite el fallo viejo', async () => {
        const status = { feature: 'thesis', state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: null, resets_at: '2999-12-25T00:00:00Z' };
        m.availability = {
            status, failed: false, checking: false, canStart: false,
            refresh: m.availabilityRefresh,
            refreshStatus: async () => ({ kind: 'known', status }),
        };
        m.latest.mockResolvedValue({ ...runningJob(), status: 'failed', error_class: 'InternalError' });
        render(<ThesisGenerateButton ticker="NVDA" />);
        const button = await screen.findByRole('button', { name: 'Generar tesis' });
        await waitFor(() => expect(button).toBeDisabled());
        expect(screen.getByTestId('ai-notice')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.queryByText(/error interno|La generación falló/)).not.toBeInTheDocument();
        fireEvent.click(button);
        expect(m.start).not.toHaveBeenCalled();
    });

    it('mantiene habilitado el envío si el backend confirma Gemini disponible pese al reset anterior', async () => {
        const status = { feature: 'thesis', state: 'degraded', can_start: true, reason: 'fallback', provider: 'gemini', retry_after_seconds: null, resets_at: '2999-12-25T00:00:00Z' };
        const refreshStatus = vi.fn().mockResolvedValue({ kind: 'known', status });
        m.availability = { status, failed: false, checking: false, canStart: true, refresh: m.availabilityRefresh, refreshStatus };
        render(<ThesisGenerateButton ticker="TEST" />);
        const button = await screen.findByRole('button', { name: 'Generar tesis' });
        await waitFor(() => expect(button).toBeEnabled());
        expect(m.start).not.toHaveBeenCalled();
        fireEvent.click(button);
        await waitFor(() => expect(m.start).toHaveBeenCalledExactlyOnceWith('TEST', true, expect.any(String)));
        expect(refreshStatus).toHaveBeenCalledOnce();
    });

    it('el aviso de recuperación cambia de idioma si el locale cambia con el componente montado', async () => {
        m.latest.mockRejectedValue(new Error('offline'));
        const { rerender } = render(
            <LocaleProvider locale="es"><ThesisGenerateButton ticker="TEST" /></LocaleProvider>,
        );
        expect(await screen.findByText('No se pudo recuperar la generación. Reintentando…')).toBeInTheDocument();

        rerender(
            <LocaleProvider locale="en"><ThesisGenerateButton ticker="TEST" /></LocaleProvider>,
        );
        await waitFor(() => expect(screen.getByText('The generation could not be recovered. Retrying…')).toBeInTheDocument());
    }, 20000);
});
