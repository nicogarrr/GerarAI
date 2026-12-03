import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    refresh: vi.fn(), routerRefresh: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: m.routerRefresh }) }));
vi.mock('sonner', () => ({ toast: { success: (...a: unknown[]) => m.success(...a), warning: (...a: unknown[]) => m.warning(...a) } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: (...a: unknown[]) => m.error(...a) }));
vi.mock('@/lib/actions/research.actions', () => ({ refreshCompanyWacc: (...a: unknown[]) => m.refresh(...a) }));
import WaccRefreshButton from '@/components/research/WaccRefreshButton';

const COMPLETE = { missing: [] as string[], riskFreeUnavailableForCurrency: null as string | null };

beforeEach(() => {
    Object.values(m).forEach((fn) => { fn.mockReset(); });
});

describe('WaccRefreshButton', () => {
    it('ok: llama a la acción con el ticker, avisa del éxito y refresca la ruta', async () => {
        m.refresh.mockResolvedValue(COMPLETE);
        render(<WaccRefreshButton ticker="AAPL" />);
        const button = screen.getByRole('button', { name: 'Calcular WACC con fuentes' });
        expect(button).toBeEnabled();
        expect(button).toHaveAttribute('aria-busy', 'false');
        fireEvent.click(button);
        await waitFor(() => expect(m.routerRefresh).toHaveBeenCalledTimes(1));
        expect(m.refresh).toHaveBeenCalledWith('AAPL');
        expect(m.success).toHaveBeenCalledWith('WACC actualizado. Regenera la tesis para aplicarlo.');
        expect(m.warning).not.toHaveBeenCalled();
        expect(screen.queryByRole('status')).toBeNull();
        expect(m.error).not.toHaveBeenCalled();
    });

    it('error: enseña el error y NO dice éxito ni refresca', async () => {
        const failure = new Error('backend caído');
        m.refresh.mockImplementation(() => Promise.reject(failure));
        render(<WaccRefreshButton ticker="AAPL" />);
        fireEvent.click(screen.getByRole('button'));
        await waitFor(() => expect(m.error).toHaveBeenCalledWith(failure, expect.objectContaining({ onRetry: expect.any(Function) })));
        expect(m.success).not.toHaveBeenCalled();
        expect(m.warning).not.toHaveBeenCalled();
        expect(m.routerRefresh).not.toHaveBeenCalled();
        await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
    });

    it('pending: mientras calcula está deshabilitado, aria-busy y con la etiqueta «Calculando»', async () => {
        let resolve!: (v: typeof COMPLETE) => void;
        m.refresh.mockImplementation(() => new Promise<typeof COMPLETE>((r) => { resolve = r; }));
        render(<WaccRefreshButton ticker="AAPL" />);
        fireEvent.click(screen.getByRole('button'));
        const busy = await screen.findByRole('button', { name: 'Calculando WACC…' });
        expect(busy).toBeDisabled();
        expect(busy).toHaveAttribute('aria-busy', 'true');
        expect(busy.querySelector('svg')).toHaveClass('animate-spin');
        fireEvent.click(busy);
        expect(m.refresh).toHaveBeenCalledTimes(1);
        await act(async () => { resolve(COMPLETE); });
        const idle = await screen.findByRole('button', { name: 'Calcular WACC con fuentes' });
        expect(idle).toBeEnabled();
        expect(idle.querySelector('svg')).not.toHaveClass('animate-spin');
    });

    describe('missing no vacío: avisa de lo que falta y no celebra', () => {
        const run = async (result: { missing: string[]; riskFreeUnavailableForCurrency: string | null }) => {
            m.refresh.mockResolvedValue(result);
            render(<WaccRefreshButton ticker="AAPL" />);
            fireEvent.click(screen.getByRole('button'));
            return screen.findByRole('status');
        };

        it('beta y capitalización con sus nombres, toast.warning y refresco de la ruta', async () => {
            const note = await run({ missing: ['beta', 'market_cap'], riskFreeUnavailableForCurrency: null });
            expect(note).toHaveTextContent('beta, capitalización bursátil');
            expect(note).toHaveTextContent('La tesis seguirá bloqueada');
            expect(m.warning).toHaveBeenCalledWith(note.textContent);
            expect(m.success).not.toHaveBeenCalled();
            expect(m.routerRefresh).toHaveBeenCalledTimes(1);
        });

        it('tipo libre de riesgo sin divisa', async () => {
            const note = await run({ missing: ['risk_free_rate'], riskFreeUnavailableForCurrency: null });
            expect(note).toHaveTextContent(/tipo libre de riesgo(?! para)/);
        });

        it('tipo libre de riesgo con la divisa que no tiene serie', async () => {
            const note = await run({ missing: ['risk_free_rate'], riskFreeUnavailableForCurrency: 'JPY' });
            expect(note).toHaveTextContent('tipo libre de riesgo para JPY');
        });

        it('una métrica desconocida se muestra tal cual en vez de ocultarse', async () => {
            const note = await run({ missing: ['cost_of_debt_x'], riskFreeUnavailableForCurrency: null });
            expect(note).toHaveTextContent('cost_of_debt_x');
        });

        it('un reintento completo retira el aviso anterior y celebra', async () => {
            const note = await run({ missing: ['beta'], riskFreeUnavailableForCurrency: null });
            expect(note).toBeInTheDocument();
            m.refresh.mockResolvedValue(COMPLETE);
            await waitFor(() => expect(screen.getByRole('button')).toBeEnabled());
            fireEvent.click(screen.getByRole('button'));
            await waitFor(() => expect(m.success).toHaveBeenCalledTimes(1));
            expect(screen.queryByRole('status')).toBeNull();
        });
    });
});
