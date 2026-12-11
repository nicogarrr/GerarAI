import React from 'react';
import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/market/analyst-targets-fetch', () => ({
    fetchListingAnalystTargetsBatch: vi.fn(),
}));

import { fetchListingAnalystTargetsBatch } from '@/lib/market/analyst-targets-fetch';
import { requestCache } from '@/lib/cache/requestCache';
import AnalystTargetLine from '@/components/common/AnalystTargetLine';

const mocked = vi.mocked(fetchListingAnalystTargetsBatch);

beforeEach(() => {
    // Temporizadores falsos: `waitFor` no avanza con ellos, así que los
    // tests avanzan el reloj a mano y afirman directamente.
    vi.useFakeTimers();
    requestCache.clear();
    mocked.mockReset();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('AnalystTargetLine: timeout de la columna de objetivos (auditoría 6, hallazgo 11)', () => {
    it('sin respuesta en 16 s pasa a N/D con el motivo, nunca «…» para siempre', async () => {
        // La lectura no resuelve jamás: el temporizador debe cerrar la línea.
        mocked.mockImplementation(() => new Promise(() => {}));
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        expect(container.textContent).toContain('…');
        await act(async () => {
            await vi.advanceTimersByTimeAsync(16_000);
        });
        expect(container.textContent).not.toContain('…');
        expect(container.textContent).toContain('N/D');
        expect(screen.getByRole('status')).toHaveTextContent('no llegó a tiempo');
        expect(screen.getByRole('status')).not.toHaveAttribute('title');
    });

    it('una respuesta rápida sigue pintando el objetivo (el timeout no se adelanta)', async () => {
        mocked.mockImplementation(async (items: { symbol: string; quoteSymbol?: string | null }[]) =>
            Object.fromEntries(items.map((it) => [`${it.symbol.toUpperCase()}:${(it.quoteSymbol ?? '').toUpperCase()}`, {
                status: 'available', mean: 1000, currency: 'USD', firms: 20, fetchedAt: null, source: 'Yahoo Finance', note: null,
            }])),
        );
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('1.000,00');
        expect(container.textContent).not.toContain('N/D');
    });

    it('permite una respuesta útil entre los 10 s antiguos y el plazo del transporte', async () => {
        mocked.mockImplementation(async () => {
            await new Promise((resolve) => { setTimeout(resolve, 14_000); });
            return { 'ASTS:ASTS': { status: 'available', mean: 1000, currency: 'USD', firms: 1, fetchedAt: null, source: 'Yahoo', note: null } };
        });
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => { await vi.advanceTimersByTimeAsync(10_001); });
        expect(container.textContent).toContain('…');
        await act(async () => { await vi.advanceTimersByTimeAsync(4_200); });
        expect(container.textContent).toContain('1.000,00');
    });

    it.each(['timeout', 'data'] as const)('cambiar de ticker descarta el estado anterior: %s', async (initial) => {
        const result = (mean: number) => ({ status: 'available' as const, mean, currency: 'USD', firms: 1, fetchedAt: null, source: 'Yahoo', note: null });
        if (initial === 'timeout') mocked.mockImplementationOnce(() => new Promise(() => {}));
        else mocked.mockResolvedValueOnce({ 'ASTS:ASTS': result(1000) });
        mocked.mockResolvedValueOnce({ 'MSFT:MSFT': result(400) });
        const { container, rerender } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => { await vi.advanceTimersByTimeAsync(initial === 'timeout' ? 16_000 : 100); });
        expect(container.textContent).toContain(initial === 'timeout' ? 'N/D' : '1.000,00');
        rerender(<AnalystTargetLine symbol="MSFT" quoteSymbol="MSFT" currency="USD" referencePrice={300} />);
        expect(container.textContent).toBe('…');
        await act(async () => { await vi.advanceTimersByTimeAsync(100); });
        expect(container.textContent).toContain('400,00');
        expect(container.textContent).not.toContain('N/D');
    });

    it('conserva el motivo explícito del timeout de transporte', async () => {
        mocked.mockRejectedValueOnce(new Error('analyst_targets_timeout'));
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => { await vi.advanceTimersByTimeAsync(100); });
        expect(screen.getByRole('status')).toHaveTextContent('no llegó a tiempo');
        expect(container.querySelector('[title]')).toBeNull();
    });

});
