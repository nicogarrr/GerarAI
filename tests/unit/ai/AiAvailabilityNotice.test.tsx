import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createTranslator } from '@/lib/i18n/translate';
const m = vi.hoisted(() => ({ get: vi.fn(), generate: vi.fn() }));
vi.mock('@/lib/ai/ai-availability-fetch', () => ({ fetchAiAvailability: m.get }));
vi.mock('@/lib/i18n/client', () => ({ useT: () => createTranslator('es'), useLocale: () => 'es' }));
import { AiAvailabilityNotice, useAiAvailability, type AiAvailabilityBlocks } from '@/components/ai/AiAvailabilityNotice';

function Demo({ blocks, failFastQuota, dedupePriority }: { blocks?: AiAvailabilityBlocks; failFastQuota?: boolean; dedupePriority?: number }) {
    const availability = useAiAvailability('chat', blocks);
    return <><AiAvailabilityNotice availability={availability} failFastQuota={failFastQuota} dedupePriority={dedupePriority} /><button disabled={!availability.canStart} onClick={async () => { if (await availability.refresh()) m.generate(); }}>Generate</button></>;
}
const ready = { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null, resets_at: null };
beforeEach(() => { vi.resetAllMocks(); m.get.mockResolvedValue(ready); });

describe('AI readiness before the user sends anything', () => {
    it('shows a caveat and checks only local status, never generates on mount', async () => {
        render(<Demo />);
        expect(await screen.findByText(/IA configurada/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Volver a comprobar' })).toHaveAttribute('title', 'Vuelve a leer el estado sin gastar cuota.');
        expect(m.generate).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
        await waitFor(() => expect(m.generate).toHaveBeenCalledTimes(1));
        expect(m.get).toHaveBeenCalledTimes(2);
    });
    it('en pausa por cuota con fecha de renovación conocida muestra la fecha, no la espera topada a 24 h (A13-H1)', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 86400, resets_at: '2999-12-13T00:00:00Z' });
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.getByText(/La cuota se renueva el/)).toBeInTheDocument();
        expect(screen.getByText(/13 dic/)).toBeInTheDocument();
        expect(screen.queryByText(/24 horas/)).not.toBeInTheDocument();
    });
    it('en degradado: una sola línea clara con la renovación, sin repetir el respaldo (bug 13-dic-2026)', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'degraded', can_start: true, reason: 'fallback', resets_at: '2999-12-13T00:00:00Z' });
        render(<Demo />);
        const state = await screen.findByTestId('ai-availability-state');
        await waitFor(() => expect(state).toHaveTextContent(/IA limitada/));
        // Estado + renovación en un único párrafo; la frase del respaldo y
        // la de respuesta incompleta aparecen una sola vez cada una.
        expect(state.querySelectorAll('p')).toHaveLength(1);
        expect(state.textContent?.match(/respaldo/g)).toHaveLength(1);
        expect(state.textContent?.match(/incompleta/g)).toHaveLength(1);
        expect(state).toHaveTextContent(/La cuota se renueva el/);
        expect(state).toHaveTextContent(/13 dic/);
        expect(screen.queryByText(/Estado comprobado a las/)).toBeNull();
        expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled();
    });
    it('Cerebro: degradado con respaldo activo NO dice pausa; nombra el proveedor, no inventa renovación y deja enviar (bug 2026-12-15)', async () => {
        // Cadena Gemini única: el backend no lee la cuota de Go y devuelve
        // resets_at=null en las cuatro rutas; la UI no debe mostrar fecha.
        m.get.mockResolvedValue({ ...ready, state: 'degraded', can_start: true, reason: 'quota', resets_at: null, provider: 'gemini' });
        render(<Demo failFastQuota />);
        const state = await screen.findByTestId('ai-availability-state');
        await waitFor(() => expect(state).toHaveTextContent(/responderá Gemini como respaldo/));
        expect(state.textContent).not.toMatch(/IA en pausa/);
        expect(state.textContent).not.toMatch(/La cuota se renueva el/);
        expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled();
    });
    it('sin fecha de renovación conocida cae al fallback de espera del breaker', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600, resets_at: null });
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.getByText(/1 hora/)).toBeInTheDocument();
        expect(screen.queryByText(/Se renueva/)).not.toBeInTheDocument();
    });
    it('«Volver a comprobar» dice que lee el estado sin gastar cuota y la espera va en la misma línea', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600 });
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Volver a comprobar' })).toHaveAttribute('title', 'Vuelve a leer el estado sin gastar cuota.');
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent('IA en pausa. Cuota del proveedor de IA agotada. Vuelve en 1 hora.');
    });
    it('la espera del bloqueo se dice en horas o minutos, no en segundos crudos', async () => {
        // El backend devuelve segundos crudos: «espera al menos 70.682 s» (~19,6 h).
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, retry_after_seconds: 70682 });
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.getByText(/20 horas/)).toBeInTheDocument();
        expect(screen.queryByText(/70682/)).not.toBeInTheDocument();
    });
    it('esperas cortas siguen en segundos y medias en minutos', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, retry_after_seconds: 300 });
        const { unmount } = render(<Demo />);
        expect(await screen.findByText(/5 minutos/)).toBeInTheDocument();
        unmount();
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, retry_after_seconds: 45 });
        render(<Demo />);
        expect(await screen.findByText(/45 s/)).toBeInTheDocument();
    });
    it.each([[61, /61 s/], [121, /3 minutos/], [3601, /2 horas/]] as const)('never rounds a mandatory %s-second wait down', async (seconds, copy) => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, retry_after_seconds: seconds });
        render(<Demo />);
        expect(await screen.findByText(copy)).toBeInTheDocument();
    });
    it('sin ruido de «estado comprobado»: ni al montar ni tras volver a comprobar', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600 });
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.queryByText(/Estado comprobado a las/)).toBeNull();
        expect(screen.queryByText(/No se pudo comprobar el estado a las/)).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'Volver a comprobar' }));
        await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
        expect(screen.queryByText(/Estado comprobado a las/)).toBeNull();
        expect(screen.getByTestId('ai-availability-state').querySelectorAll('p')).toHaveLength(1);
    });
    it('does not offer retry or send while breaker is active; refresh never generates', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, retry_after_seconds: 60 });
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
        fireEvent.click(screen.getByRole('button', { name: 'Volver a comprobar' }));
        await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
        expect(m.generate).not.toHaveBeenCalled();
    });
    it('a newly opened breaker on the preflight blocks a previously ready action', async () => {
        m.get.mockResolvedValueOnce(ready).mockResolvedValue({ ...ready, state: 'paused', can_start: false });
        render(<Demo />);
        await screen.findByText(/IA configurada/);
        fireEvent.click(screen.getByRole('button', { name: 'Generate' }));
        await screen.findByText(/IA en pausa/);
        expect(m.generate).not.toHaveBeenCalled();
    });
    it('unknown status fails closed, with a status refresh rather than an AI retry', async () => {
        m.get.mockRejectedValue(new Error('offline'));
        render(<Demo />);
        await screen.findByText(/No se ha podido comprobar/);
        expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
        expect(m.generate).not.toHaveBeenCalled();
    });
    it.each(['off', 'degraded'])('renders %s with no automatic generation', async (state) => {
        m.get.mockResolvedValue({ ...ready, state, can_start: state === 'degraded' });
        render(<Demo />);
        await waitFor(() => expect(screen.getByTestId('ai-availability-state')).not.toHaveTextContent('Comprobando'));
        expect(m.generate).not.toHaveBeenCalled();
    });
});

it('ignores out-of-order replies and does not start from an obsolete preflight', async () => {
    const { renderHook } = await import('@testing-library/react');
    let old!: (value: typeof ready) => void;
    m.get.mockImplementationOnce(() => new Promise(resolve => { old = resolve; })).mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false });
    const { result, unmount } = renderHook(() => useAiAvailability('chat'));
    await act(async () => { expect(await result.current.refresh()).toBe(false); });
    const completed = result.current.completedCheck;
    await act(async () => { old(ready); });
    expect(result.current.completedCheck).toBe(completed);
    expect(result.current.canStart).toBe(false);
    expect(result.current.status?.state).toBe('paused');
    unmount();
});


it('separates an unreachable read from a superseded request', async () => {
    const { renderHook } = await import('@testing-library/react');
    m.get.mockResolvedValueOnce(ready);
    let rejectOld!: (error: Error) => void;
    m.get.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectOld = reject; }));
    m.get.mockRejectedValueOnce(new Error('network'));
    const { result } = renderHook(() => useAiAvailability('chat'));
    await waitFor(() => expect(result.current.canStart).toBe(true));
    await act(async () => {
        const old = result.current.refreshStatus();
        expect(await result.current.refreshStatus()).toEqual({ kind: 'unreachable', lastBlock: null });
        rejectOld(new Error('old network error'));
        expect(await old).toEqual({ kind: 'superseded' });
    });
});


it('retains a confirmed block after a failed refresh, after the wait, and across reopening until a fresh allow', async () => {
    m.get.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 1 });
    m.get.mockRejectedValueOnce(new Error('refresh offline')).mockRejectedValueOnce(new Error('reopen offline'));
    m.get.mockResolvedValue(ready);
    const blocks: AiAvailabilityBlocks = new Map();
    const { unmount } = render(<Demo blocks={blocks} />);
    await screen.findByText(/Cuota del proveedor de IA agotada/);
    await screen.findByText(/1 s\./);
    const time = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 2000);
    try {
        fireEvent.click(screen.getByRole('button', { name: 'Volver a comprobar' }));
        await screen.findByText(/Se mantiene el último bloqueo confirmado/);
        expect(screen.queryByText(/No se pudo comprobar el estado a las/)).toBeNull();
        expect(screen.queryByText(/Estado comprobado a las/)).toBeNull();
        expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
        expect(screen.queryByText(/1 s\./)).not.toBeInTheDocument();
        expect(screen.getByText(/Cuota del proveedor de IA agotada/)).toBeInTheDocument();
        unmount();
        render(<Demo blocks={blocks} />);
        await screen.findByText(/Se mantiene el último bloqueo confirmado/);
        expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
        expect(m.generate).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Volver a comprobar' }));
        await screen.findByText(/IA configurada/);
        expect(screen.getByRole('button', { name: 'Generate' })).toBeEnabled();
        expect(blocks.has('chat')).toBe(false);
        expect(m.generate).not.toHaveBeenCalled();
    } finally { time.mockRestore(); }
});

describe('reanudación automática al renovarse la cuota (A16, H4 de A15)', () => {
    it('una superficie abierta a través del reset relee el estado y se desbloquea sola', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const resetsAt = new Date(Date.now() + 60_000).toISOString();
            m.get.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 60, resets_at: resetsAt })
                .mockResolvedValue(ready);
            render(<Demo />);
            expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
            await act(async () => { await vi.advanceTimersByTimeAsync(63_000); });
            await waitFor(() => expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled());
            expect(m.get).toHaveBeenCalledTimes(2);
            expect(m.generate).not.toHaveBeenCalled();
        } finally {
            vi.useRealTimers();
        }
    });
    it('una fecha de renovación ya pasada no tapa el retry_after', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const resetsAt = new Date(Date.now() - 60_000).toISOString();
            m.get.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 60, resets_at: resetsAt })
                .mockResolvedValue(ready);
            render(<Demo />);
            expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
            await act(async () => { await vi.advanceTimersByTimeAsync(63_000); });
            await waitFor(() => expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled());
            expect(m.get).toHaveBeenCalledTimes(2);
        } finally {
            vi.useRealTimers();
        }
    });
    it('sin espera conocida no programa relecturas', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: null, resets_at: null });
            render(<Demo />);
            expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
            await act(async () => { await vi.advanceTimersByTimeAsync(3600_000); });
            expect(m.get).toHaveBeenCalledTimes(1);
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('«comprobando» honesto: ni enmascara la pausa ni se cuelga (14-dic-2026)', () => {
    it('al revalidar una pausa conocida sigue viéndose la pausa, no «comprobando»', async () => {
        m.get.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600 });
        // La relectura queda en vuelo: el aviso no debe degradarse.
        m.get.mockImplementationOnce(() => new Promise(() => undefined));
        render(<Demo />);
        expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Volver a comprobar' }));
        await waitFor(() => expect(m.get).toHaveBeenCalledTimes(2));
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/IA en pausa/);
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/Cuota del proveedor de IA agotada/);
        expect(screen.queryByText(/Comprobando disponibilidad/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Volver a comprobar' })).toBeDisabled();
    });

    it('si la lectura nunca se resuelve, a los 12 s deja de «comprobar» y ofrece reintentar', async () => {
        vi.useFakeTimers();
        try {
            m.get.mockImplementation(() => new Promise(() => undefined));
            const { renderHook } = await import('@testing-library/react');
            const { result } = renderHook(() => useAiAvailability('chat'));
            expect(result.current.checking).toBe(true);
            await act(async () => { await vi.advanceTimersByTimeAsync(12_000); });
            expect(result.current.checking).toBe(false);
            expect(result.current.failed).toBe(true);
            expect(result.current.canStart).toBe(false);
            expect(result.current.completedCheck?.result).toBe('unreachable');
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('aviso idéntico una sola vez por pantalla (duplicados 13-dic-2026)', () => {
    function PriorityDemo() {
        const availability = useAiAvailability('chat');
        return <div data-testid="priority-slot"><AiAvailabilityNotice availability={availability} dedupePriority={1} /></div>;
    }
    it('dos avisos con el mismo estado y motivo pintan uno; el de mayor prioridad gana', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600, resets_at: null });
        const { unmount } = render(<><Demo /><Demo /></>);
        await waitFor(() => expect(screen.getAllByText(/IA en pausa/)).toHaveLength(1));
        unmount();
        render(<><Demo /><PriorityDemo /></>);
        await waitFor(() => expect(screen.getAllByText(/IA en pausa/)).toHaveLength(1));
        expect(screen.getByTestId('priority-slot')).toHaveTextContent(/IA en pausa/);
    });
});

describe('cuota larga y avisos no idénticos (14-dic-2026)', () => {
    it('una espera de 11 días se dice en días, no en 264 horas', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 11 * 86400, resets_at: null });
        render(<Demo />);
        expect(await screen.findByText(/Vuelve en 11 días/)).toBeInTheDocument();
        expect(screen.queryByText(/264 horas/)).not.toBeInTheDocument();
    });
    it('una renovación a 11 días programa la relectura automática', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const resetsAt = new Date(Date.now() + 11 * 86400_000).toISOString();
            m.get.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 86400, resets_at: resetsAt })
                .mockResolvedValue(ready);
            render(<Demo />);
            expect(await screen.findByText(/IA en pausa/)).toBeInTheDocument();
            await act(async () => { await vi.advanceTimersByTimeAsync(11 * 86400_000 + 3000); });
            await waitFor(() => expect(screen.getByRole('button', { name: 'Generate' })).not.toBeDisabled());
            expect(m.get).toHaveBeenCalledTimes(2);
        } finally { vi.useRealTimers(); }
    });
    it('el mismo degradado en dos superficies: un solo aviso, sin pausa ni renovación inventada', async () => {
        m.get.mockResolvedValue({ ...ready, state: 'degraded', can_start: true, reason: 'quota', resets_at: null, provider: 'gemini' });
        render(<><Demo /><Demo failFastQuota dedupePriority={1} /></>);
        await waitFor(() => expect(screen.getAllByText(/IA limitada/)).toHaveLength(1));
        expect(screen.queryByText(/IA en pausa/)).not.toBeInTheDocument();
        expect(screen.queryByText(/La cuota se renueva el/)).not.toBeInTheDocument();
    });
    it('dos pausas con distinta espera visible no se tapan entre sí', async () => {
        m.get.mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 3600, resets_at: null })
            .mockResolvedValueOnce({ ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 7200, resets_at: null });
        render(<><Demo /><Demo /></>);
        await waitFor(() => expect(screen.getAllByText(/IA en pausa/)).toHaveLength(2));
        expect(screen.getByText(/Vuelve en 1 hora/)).toBeInTheDocument();
        expect(screen.getByText(/Vuelve en 2 horas/)).toBeInTheDocument();
    });
    it('reapertura con pausa ya conocida: se pinta al instante, sin «comprobando»', () => {
        m.get.mockReturnValue(new Promise(() => undefined));
        const blocks: AiAvailabilityBlocks = new Map([['chat', { ...ready, state: 'paused', can_start: false, reason: 'quota', retry_after_seconds: 86400, resets_at: '2999-12-25T00:00:00Z' } as never]]);
        render(<Demo blocks={blocks} failFastQuota />);
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/IA en pausa/);
        expect(screen.getByTestId('ai-availability-state')).toHaveTextContent(/25 dic/);
        expect(screen.queryByText(/Comprobando/)).toBeNull();
        expect(screen.getByRole('button', { name: 'Generate' })).toBeDisabled();
    });
});
