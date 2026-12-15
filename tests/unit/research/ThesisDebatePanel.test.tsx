// Preflight behavior is covered in ai/AiAvailabilityNotice.test.tsx.
vi.mock('@/components/ai/AiAvailabilityNotice', () => ({
    useAiAvailability: () => ({ canStart: true, refresh: mocks.refresh }),
    AiAvailabilityNotice: () => null,
}));
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ThesisDebateResult } from '@/lib/actions/thesis-jobs.actions';
const mocks = vi.hoisted(() => ({ run: vi.fn(), refresh: vi.fn() }));
vi.mock('@/lib/actions/thesis-jobs.actions', () => ({ runThesisDebate: mocks.run }));
import ThesisDebatePanel from '@/components/research/ThesisDebatePanel';
const outcome = (over: Partial<ThesisDebateResult> = {}) => ({ ok: true, debate: {
    ticker: 'TEST', bull_case: 'Caso alcista sintético', bear_case: 'Caso bajista sintético', verdict: 'bullish',
    verdict_rationale: 'Razón sintética', degraded: false, llm_calls: 2, model: 'fixture', persisted: true, ...over,
} });
beforeEach(() => {
    mocks.run.mockReset();
    mocks.refresh.mockReset().mockResolvedValue(true);
});

describe('Thesis bull bear panel with mocked generation', () => {
    it('does not generate on mount and explains missing persisted debate', () => {
        render(<ThesisDebatePanel thesisVersionId={70} ticker="TEST" />);
        expect(screen.getByText(/Sin debate persistido/)).toBeVisible(); expect(mocks.run).not.toHaveBeenCalled();
        expect(screen.queryByText('juez LLM')).not.toBeInTheDocument();
    });
    it('preserves an initial verdict until a new result and blocks duplicate runs', async () => {
        let finish!: (result: ReturnType<typeof outcome>) => void;
        mocks.run.mockReturnValue(new Promise(resolve => { finish = resolve; }));
        render(<ThesisDebatePanel thesisVersionId={70} ticker="TEST" initialVerdict="Veredicto previo local" />);
        fireEvent.click(screen.getByRole('button'));
        expect(screen.getByText('Veredicto previo local')).toBeVisible();
        const busy = await screen.findByRole('button', { name: 'Debatiendo…' });
        expect(busy).toBeDisabled(); expect(busy).toHaveAttribute('aria-busy', 'true');
        fireEvent.click(busy); expect(mocks.run).toHaveBeenCalledOnce(); expect(mocks.run).toHaveBeenCalledWith('TEST', 70);
        await act(async () => finish(outcome()));
        expect(screen.queryByText('Veredicto previo local')).not.toBeInTheDocument();
        expect(screen.getByText('juez LLM')).toBeVisible();
        expect(screen.getByText('2 llamadas LLM · modelo fixture')).toBeVisible();
        expect(screen.getByText('Caso alcista sintético')).toBeVisible();
        expect(screen.getByText('Caso bajista sintético')).toBeVisible();
        expect(screen.getByText('veredicto: alcista')).toBeVisible();
        expect(screen.getByText('Razón sintética')).toBeVisible();
        expect(screen.getByRole('button', { name: 'Reintentar debate' })).toBeEnabled();
    });
    it('labels degraded fallback and nonpersisted verdict without inventing missing arguments', async () => {
        mocks.run.mockResolvedValue(outcome({ degraded: true, model: null, llm_calls: 0, persisted: false, verdict: 'bearish', bull_case: '', bear_case: '' }));
        render(<ThesisDebatePanel thesisVersionId={70} ticker="TEST" />); fireEvent.click(screen.getByRole('button'));
        expect(await screen.findByText('degradado · veredicto determinista')).toBeVisible();
        expect(screen.getByText('0 llamadas LLM · modelo determinista')).toBeVisible();
        expect(screen.getByText('Sin caso alcista registrado.')).toBeVisible();
        expect(screen.getByText('Sin caso bajista registrado.')).toBeVisible();
        expect(screen.getByText('veredicto no persistido (se muestra igual)')).toBeVisible();
        expect(screen.getByText('veredicto: bajista')).toBeVisible();
    });
    it.each(['returned', 'error', 'unknown'])('shows %s failure and recovers with an explicit retry', async mode => {
        if (mode === 'returned') mocks.run.mockResolvedValueOnce({ ok: false, error: 'Fuera de servicio' });
        else mocks.run.mockRejectedValueOnce(mode === 'error' ? new Error('Fuera de servicio') : 'offline');
        mocks.run.mockResolvedValueOnce(outcome());
        render(<ThesisDebatePanel thesisVersionId={70} ticker="TEST" />); fireEvent.click(screen.getByRole('button'));
        expect(await screen.findByRole('alert')).toHaveTextContent(mode === 'unknown' ? 'No se pudo generar el debate' : 'Fuera de servicio');
        expect(screen.getByRole('button', { name: 'Generar debate bull/bear' })).toBeEnabled();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText('juez LLM')).toBeVisible();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(mocks.run).toHaveBeenCalledTimes(2);
    });
    it.each(['ticker', 'version', 'unmount'] as const)('does not launch after preflight resolves following %s', async change => {
        let finish!: (ready: boolean) => void;
        mocks.refresh.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
        mocks.run.mockResolvedValue(outcome());
        const view = render(<ThesisDebatePanel ticker="TEST" thesisVersionId={70} />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar debate bull/bear' }));
        expect(mocks.refresh).toHaveBeenCalledOnce();
        if (change === 'unmount') view.unmount();
        else if (change === 'ticker') view.rerender(<ThesisDebatePanel ticker="OTHER" thesisVersionId={70} />);
        else view.rerender(<ThesisDebatePanel ticker="TEST" thesisVersionId={71} />);
        await act(async () => finish(true));
        expect(mocks.run).not.toHaveBeenCalled();
    });

    it('single-flights two clicks during the availability read; denied preflight stays read-only', async () => {
        let finish!: (ready: boolean) => void;
        mocks.refresh.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
        render(<ThesisDebatePanel ticker="TEST" thesisVersionId={70} />);
        const start = screen.getByRole('button', { name: 'Generar debate bull/bear' });
        fireEvent.click(start);
        fireEvent.click(start);
        expect(mocks.refresh).toHaveBeenCalledOnce();
        expect(mocks.run).not.toHaveBeenCalled();
        await act(async () => finish(false));
        expect(start).toBeEnabled();
        expect(mocks.run).not.toHaveBeenCalled();
    });

    it.each(['success','failure'] as const)('does not display deferred %s on a different version', async mode => {
        const result = mode === 'success' ? outcome() : { ok: false, error: 'Error de otra versión' };
        let finish!: (value: typeof result) => void;
        mocks.run.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
        const view = render(<ThesisDebatePanel ticker="TEST" thesisVersionId={70} initialVerdict="Veredicto v3" />);
        fireEvent.click(screen.getByRole('button', { name: 'Generar debate bull/bear' }));
        await waitFor(() => expect(mocks.run).toHaveBeenCalledExactlyOnceWith('TEST', 70));
        view.rerender(<ThesisDebatePanel ticker="TEST" thesisVersionId={71} initialVerdict="Veredicto v4" />);
        await act(async () => finish(result));
        expect(screen.getByText('Veredicto v4')).toBeVisible();
        expect(screen.queryByText('Caso alcista sintético')).not.toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Generar debate bull/bear' })).toBeEnabled();
    });

    it('requires a fresh page when the selected version is stale, without offering another submit', async () => {
        mocks.run.mockResolvedValue({ ok: false, error: 'El debate no está disponible.', needsReload: true });
        render(<ThesisDebatePanel ticker="TEST" thesisVersionId={70} initialVerdict="Veredicto de v3" />);
        const start = screen.getByRole('button', { name: 'Generar debate bull/bear' });
        fireEvent.click(start);
        const warning = await screen.findByRole('alert');
        expect(warning).toHaveTextContent('El debate no está disponible.');
        expect(screen.getByRole('button', { name: 'Recargar página' })).toBeEnabled();
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
        expect(screen.getByText('Veredicto de v3')).toBeVisible();
        expect(start).toBeDisabled();
        fireEvent.click(start);
        expect(mocks.run).toHaveBeenCalledExactlyOnceWith('TEST', 70);
    });

});
