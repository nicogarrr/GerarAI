import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
const get = vi.fn();
vi.mock('@/lib/home/home-attention-fetch', () => ({ fetchHomeAttention: () => get() }));
import HomeAttention from '@/components/HomeAttention';
const empty = { thesis: { unavailable: false, items: [] }, dca: { unavailable: false, items: [] } };
beforeEach(() => { get.mockReset(); });
describe('HomeAttention', () => {
    it('defers its action until the next task so sibling effects can enqueue first', async () => {
        vi.useFakeTimers();
        try {
            get.mockResolvedValue(empty);
            render(<HomeAttention />);
            expect(get).not.toHaveBeenCalled();
            await act(async () => { await vi.runAllTimersAsync(); });
            expect(get).toHaveBeenCalledTimes(1);
        } finally { vi.useRealTimers(); }
    });
    it('cancels the deferred action when unmounted before the next task', async () => {
        vi.useFakeTimers();
        try {
            get.mockResolvedValue(empty);
            const view = render(<HomeAttention />);
            view.unmount();
            await act(async () => { await vi.runAllTimersAsync(); });
            expect(get).not.toHaveBeenCalled();
        } finally { vi.useRealTimers(); }
    });
    it('honest empty, no invented signals', async () => {
        get.mockResolvedValue(empty); render(<HomeAttention />);
        expect(await screen.findByText(/Sin cambios de tesis pendientes/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Lista completa/ })).toHaveAttribute('href', '/watchlist');
    });
    it('shows thesis and DCA as separate facts with direct destinations', async () => {
        get.mockResolvedValue({ thesis: { unavailable: false, items: [{ id: 17, symbol: 'ASTS', summary: 'Contrato nuevo', direction: 'negative', createdAt: '2026-10-28' }] }, dca: { unavailable: false, items: [{ id: 'dca-UBER', symbol: 'UBER', level: 4, threshold: 3, signalDate: '2026-10-27', forming: true }] } });
        render(<HomeAttention />);
        expect(await screen.findByText('Deterioro de tesis')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Revisar cambio de ASTS/ })).toHaveAttribute('href', '/research/ASTS?view=fuentes#thesis-change-17');
        expect(screen.getByText('Nivel DCA 4X')).toBeInTheDocument();
        expect(screen.getByText(/Mes en formación/)).toBeInTheDocument();
    });
    it('el CTA muestra el símbolo visible («Revisar cambio de ASTS»), no solo en sr-only', async () => {
        get.mockResolvedValue({ thesis: { unavailable: false, items: [{ id: 17, symbol: 'ASTS', summary: 'Contrato nuevo', direction: 'negative', createdAt: '2026-10-28' }] }, dca: { unavailable: false, items: [] } });
        render(<HomeAttention />);
        const link = await screen.findByRole('link', { name: /Revisar cambio de ASTS/ });
        expect(link.textContent).toMatch(/Revisar cambio de ASTS/);
    });
    it('shows the per-company pending count only when it is more than one', async () => {
        // El endpoint agrupa por empresa (#6750): sin el contador, 605 cambios
        // de una empresa parecían uno solo.
        get.mockResolvedValue({ ...empty, thesis: { unavailable: false, items: [
            { id: 1, symbol: 'ASTS', summary: 'Noticia material', direction: 'negative', createdAt: '2026-10-28', count: 605 },
            { id: 2, symbol: 'NVDA', summary: 'Resultados', direction: 'positive', createdAt: '2026-10-27', count: 1 },
        ] } });
        render(<HomeAttention />);
        expect(await screen.findByText('605 cambios pendientes')).toBeInTheDocument();
        expect(screen.queryByText('1 cambios pendientes')).not.toBeInTheDocument();
    });
    it('partial failure remains visible and can retry', async () => {
        get.mockResolvedValueOnce({ ...empty, thesis: { unavailable: true, items: [] } }).mockResolvedValue(empty);
        render(<HomeAttention />); fireEvent.click(await screen.findByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
        expect(await screen.findByText(/Sin cambios de tesis pendientes/)).toBeInTheDocument();
    });
    it('rejects total failure as empty and recovers', async () => {
        get.mockRejectedValue(new Error('offline')); render(<HomeAttention />);
        expect(await screen.findByText(/los cambios de tesis ni los niveles DCA/)).toBeInTheDocument();
        expect(screen.queryByText(/^Sin cambios de tesis pendientes/)).not.toBeInTheDocument();
    });
    it('el aviso de truncado cuenta solo los cambios de tesis (no tesis + DCA)', async () => {
        get.mockResolvedValue({
            thesis: { unavailable: false, truncated: true, items: Array.from({ length: 99 }, (_, i) => ({ id: i, symbol: `T${i}`, summary: 'Cambio', direction: 'neutral', createdAt: '2026-10-28' })) },
            dca: { unavailable: false, items: [{ id: 'dca-UBER', symbol: 'UBER', level: 4, threshold: 3, signalDate: '2026-10-27', forming: true }] },
        });
        render(<HomeAttention />);
        expect(await screen.findByText(/Se muestran los 99 elementos de tesis pendientes más recientes/)).toBeInTheDocument();
        // El paginador cuenta la lista combinada (tesis + DCA) sin contradicción.
        expect(screen.getByText(/100 elementos/)).toBeInTheDocument();
    });
    it('shows an overdue scheduled review as a review, not an invalidation', async () => {
        // Revisión programada vencida: título propio, destino a la ficha de
        // la tesis (no al ancla de un cambio) y texto que niega la invalidación.
        get.mockResolvedValue({ ...empty, thesis: { unavailable: false, items: [{
            id: 42, symbol: 'ASTS', kind: 'review_due', thesisVersionId: 42,
            summary: 'Tesis sin revisar desde el 01/11/2025: han pasado 13 meses sin revisión (cadencia de 12 meses). No es una invalidación: solo ha vencido el plazo de revisión programada.',
            direction: 'neutral', createdAt: '2026-11-01', severity: 'medium', score: 5, count: 1,
            earningsSinceReview: 0, lastReviewedAt: '2025-11-01T00:00:00+00:00',
        }] } });
        render(<HomeAttention />);
        expect(await screen.findByText('Revisión programada pendiente')).toBeInTheDocument();
        expect(screen.getByText(/No es una invalidación/)).toBeInTheDocument();
        expect(screen.getByText(/Plazo de revisión vencido el/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Revisar tesis de ASTS/ })).toHaveAttribute('href', '/research/ASTS?view=thesis');
        expect(screen.queryByText(/Deterioro de tesis|Mejora de tesis|Cambio de tesis/)).not.toBeInTheDocument();
    });
    it('paginates with no hidden remainder', async () => {
        get.mockResolvedValue({ ...empty, thesis: { unavailable: false, items: Array.from({length: 7}, (_,i) => ({ id:i, symbol:`TEST${i}`, summary:`Cambio ${i}`, direction:'neutral', createdAt:'2026-10-28' })) } });
        render(<HomeAttention />); await screen.findByText('TEST0');
        expect(screen.queryByText('TEST6')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name:'Siguiente' }));
        expect(screen.getByText('TEST6')).toBeInTheDocument();
        expect(screen.getByText('2 / 2 · 7 elementos')).toBeInTheDocument();
    });
});
