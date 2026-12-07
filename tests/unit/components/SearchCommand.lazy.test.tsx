import { readFileSync } from 'node:fs';
import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), prefetch: vi.fn() }) }));
vi.mock('@/lib/actions/finnhub.actions', () => ({
    searchStocksWithStatus: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));
vi.mock('@/lib/search/popular-stocks-fetch', () => ({
    fetchPopularStocks: vi.fn().mockResolvedValue({ status: 'ok', stocks: [] }),
}));

import SearchCommand from '@/components/SearchCommand';
import { fetchPopularStocks } from '@/lib/search/popular-stocks-fetch';
import { _resetPopularStocksForTests } from '@/lib/popular-stocks-loader';
import { getSearchCommandSnapshot, closeSearchCommand } from '@/lib/search/search-command-store';

describe('SearchCommand: gatillo eager + paleta diferida', () => {
    it('keeps the heavy dialog out of static imports and behind the owning open state', () => {
        const source = readFileSync(`${process.cwd()}/components/SearchCommand.tsx`, 'utf8');
        expect(source).toMatch(/dynamic\(\(\) => import\(['"]@\/components\/SearchCommandDialog['"]\)/);
        expect(source).not.toMatch(/from\s+['"]cmdk['"]/);
        expect(source).not.toMatch(/from\s+['"][^'"]*(?:SearchCommandDialog|ui\/command|finnhub\.actions)['"]/);
        expect(source).toMatch(/ownerId === instanceId\s*&&\s*\(\s*<SearchCommandDialog/);
    });
    it('monta el gatillo sin abrir nada y sin estado de store', () => {
        render(<SearchCommand renderAs="icon" />);
        expect(screen.getByRole('button', { name: 'Abrir buscador' })).toBeInTheDocument();
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(getSearchCommandSnapshot()).toEqual({ open: false, ownerId: null });
    });

    it('al pulsar, el store abre con esta instancia como dueña y la paleta (chunk diferido) llega', async () => {
        render(<SearchCommand renderAs="icon" />);
        fireEvent.pointerDown(screen.getByRole('button', { name: 'Abrir buscador' }));
        fireEvent.click(screen.getByRole('button', { name: 'Abrir buscador' }));
        expect(getSearchCommandSnapshot().open).toBe(true);
        expect(getSearchCommandSnapshot().ownerId).not.toBeNull();
        // El diálogo carga asíncrono (next/dynamic): aparece cuando llega el chunk.
        await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument());
        expect(screen.getByLabelText('Buscar acciones o secciones')).toBeInTheDocument();
        closeSearchCommand();
    });

    it('la intención (pointerdown) calienta las populares además del chunk', async () => {
        _resetPopularStocksForTests();
        vi.mocked(fetchPopularStocks).mockClear();
        render(<SearchCommand renderAs="icon" />);
        fireEvent.pointerDown(screen.getByRole('button', { name: 'Abrir buscador' }));
        // El calentado es ya síncrono (fetcher estático, sin import dinámico), muy
        // por debajo del fallback idle (4 s): el techo de 1,5 s lo distingue de un disparo idle.
        await waitFor(() => expect(vi.mocked(fetchPopularStocks).mock.calls.length).toBe(1), { timeout: 1500 });
        // Segundo pointerdown inmediato: la rafaga esta en vuelo o enfriada, no se duplica.
        fireEvent.pointerDown(screen.getByRole('button', { name: 'Abrir buscador' }));
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(vi.mocked(fetchPopularStocks).mock.calls.length).toBe(1);
    });

    it('Ctrl+K abre la instancia cuyo gatillo está visible (atajo eager, sin paleta cargada)', async () => {
        _resetPopularStocksForTests();
        render(<SearchCommand renderAs="icon" />);
        fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
        expect(getSearchCommandSnapshot().open).toBe(true);
        await waitFor(() => expect(screen.getByRole('dialog')).toBeInTheDocument());
        closeSearchCommand();
    });
});
