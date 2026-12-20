import React from 'react';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/market/analyst-targets-fetch', () => ({
    fetchListingAnalystTargetsBatch: vi.fn(),
}));

import { fetchListingAnalystTargetsBatch } from '@/lib/market/analyst-targets-fetch';
import { requestCache } from '@/lib/cache/requestCache';
import AnalystTargetLine from '@/components/common/AnalystTargetLine';

const mocked = vi.mocked(fetchListingAnalystTargetsBatch);

const value = {
    status: 'available' as const, mean: 1000, currency: 'USD', firms: 20,
    fetchedAt: null, source: 'Yahoo Finance', note: null,
};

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

describe('AnalystTargetLine: reintento tras timeout o error (A11, cartera)', () => {
    it('tras el timeout aparece Reintentar y al pulsarlo vuelve a pedir el consenso', async () => {
        // Primera lectura colgada: el temporizador de 16 s cierra la línea.
        mocked.mockImplementationOnce(() => new Promise(() => {}));
        mocked.mockImplementationOnce(async () => ({ 'ASTS:ASTS': value }));
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(16_000);
        });
        expect(container.textContent).toContain('N/D');
        const retry = screen.getByRole('button', { name: 'Reintentar' });
        expect(retry).toHaveClass('min-h-11', 'min-w-11');
        retry.focus();
        expect(retry).toHaveFocus();
        await act(async () => {
            fireEvent.click(retry);
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(mocked).toHaveBeenCalledTimes(2);
        expect(container.textContent).toContain('1.000,00');
        expect(container.textContent).not.toContain('N/D');
    });

    it('tras un error de red aparece Reintentar y recupera el dato', async () => {
        mocked.mockRejectedValueOnce(new Error('boom'));
        mocked.mockResolvedValueOnce({ 'ASTS:ASTS': value });
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('N/D');
        expect(screen.getByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('1.000,00');
    });

    it('transitorio del lote (no disponible/fetch_failed): motivo visible y Reintentar recupera el consenso', async () => {
        // El lote resuelve «no disponible» por presupuesto como DATO:
        // antes era un N/D mudo (motivo solo en el title) sin reintento,
        // mientras la ficha enseñaba el consenso de la misma empresa.
        mocked.mockResolvedValueOnce({
            'ASTS:': {
                status: 'unavailable', mean: null, currency: null, firms: 0,
                fetchedAt: null, source: 'Yahoo Finance', note: null, noteCode: 'fetch_failed',
            },
        });
        mocked.mockResolvedValueOnce({ 'ASTS:': value });
        const { container } = render(<AnalystTargetLine symbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('N/D');
        expect(container.textContent).toContain('No se pudo consultar el consenso ahora');
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(mocked).toHaveBeenCalledTimes(2);
        expect(container.textContent).toContain('1.000,00');
        expect(container.textContent).not.toContain('N/D');
    });

    it('un transitorio no queda cacheado: el siguiente montaje vuelve a pedir el consenso', async () => {
        mocked.mockResolvedValueOnce({ 'ASTS:ASTS': null });
        const first = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(first.container.textContent).toContain('N/D');
        first.unmount();
        mocked.mockResolvedValueOnce({ 'ASTS:ASTS': value });
        const second = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(mocked).toHaveBeenCalledTimes(2);
        expect(second.container.textContent).toContain('1.000,00');
    });

    it('sin cobertura: N/D con motivo visible en cartera y sin reintento', async () => {
        // El motivo solo vivía en el title (invisible en móvil): sin
        // cobertura, no-equity y sin listado se leían como el mismo N/D.
        mocked.mockResolvedValueOnce({
            'ASTS:ASTS': { ...value, status: 'empty', mean: null, noteCode: 'no_targets' },
        });
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('N/D');
        expect(container.textContent).toContain('No hay precios objetivo por analista para este valor.');
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
    });

    it('sin listado verificado: motivo distinguible y sin reintento', async () => {
        mocked.mockResolvedValueOnce({
            'ASTS:ASTS': { ...value, status: 'empty', mean: null, noteCode: 'no_listing' },
        });
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('Sin listado verificado');
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
    });

    it('sin dato (no hay consenso) sigue siendo N/D sin botón de reintento', async () => {
        // Sin consenso no hay nada que reintentar: el N/D es el dato.
        mocked.mockResolvedValueOnce({ 'ASTS:ASTS': { ...value, mean: null } });
        const { container } = render(<AnalystTargetLine symbol="ASTS" quoteSymbol="ASTS" currency="USD" referencePrice={800} />);
        await act(async () => {
            await vi.advanceTimersByTimeAsync(100);
        });
        expect(container.textContent).toContain('N/D');
        expect(screen.queryByRole('button', { name: 'Reintentar' })).not.toBeInTheDocument();
    });
});
