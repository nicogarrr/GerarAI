import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// Server component: getT/getFormat leen la cookie de locale via next/headers;
// sin cookie, «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => new Headers() }));

import { MoversTable, type TickerSets } from '@/components/market/MoversTable';
import type { MarketMover } from '@/lib/actions/market.actions';

const sets: TickerSets = { portfolioTickers: new Set<string>(), watchlistTickers: new Set<string>() };

const mover = (ticker: string, over: Partial<MarketMover> = {}): MarketMover => ({
    ticker,
    name: `${ticker} Corp`,
    sector: 'Tecnología',
    currency: 'USD',
    price: 10,
    change_pct: 1,
    volume: null,
    date: null,
    registered_at: null,
    ...over,
} as MarketMover);

const table = (rows: MarketMover[], over: Partial<Parameters<typeof MoversTable>[0]> = {}) =>
    MoversTable({ rows, caption: 'Movimientos', tickerSets: sets, ...over });

describe('MoversTable', () => {
    it('sin filas: aviso de vacío, no una tabla rota', async () => {
        render(await table([]));
        expect(screen.getByText(/Sin datos todavía/)).toBeInTheDocument();
        expect(screen.queryByRole('region')).not.toBeInTheDocument();
    });

    it('tono por regla redondeada: lo que se ve «0,00 %» va neutro; sin dato, N/D', async () => {
        const { container } = render(await table([
            mover('PLANO', { change_pct: 0.004 }),
            mover('SUBE', { change_pct: 0.005 }),
            mover('BAJA', { change_pct: -0.005 }),
            mover('NADA', { change_pct: null }),
        ]));
        // La celda de variación es la única td con esos tonos (precio es gray-300, volumen gray-400).
        expect(container.querySelectorAll('td.text-gray-500')).toHaveLength(2);
        expect(container.querySelectorAll('td.text-good')).toHaveLength(1);
        expect(container.querySelectorAll('td.text-bad')).toHaveLength(1);
        expect(screen.getByText('N/D')).toBeInTheDocument();
        expect(screen.getByText('+0,01 %')).toBeInTheDocument();
        expect(screen.getByText('-0,01 %')).toBeInTheDocument();
    });

    it('volumen: cabecera y celdas solo con showVolume; sin dato, N/D', async () => {
        const { container, unmount } = render(await table([mover('CON', { volume: 1_500_000 }), mover('SIN', { volume: null })], { showVolume: true }));
        expect(container.querySelectorAll('thead th')).toHaveLength(4);
        expect(screen.getByText('1,5 M')).toBeInTheDocument();
        // La celda de volumen de SIN es N/D; su «Vol.» móvil concatena etiqueta y N/D.
        expect(screen.getAllByText('N/D')).toHaveLength(1);
        expect(screen.getByText(/Vol\. N\/D/)).toBeInTheDocument();
        unmount();

        const sinVolumen = render(await table([mover('CON', { volume: 1_500_000 })]));
        expect(sinVolumen.container.querySelectorAll('thead th')).toHaveLength(3);
    });

    it('nombre igual al ticker no se repite; distinto sí se muestra', async () => {
        render(await table([mover('AAA', { name: 'aaa' }), mover('BBB', { name: 'Beta Corp' })]));
        expect(screen.queryByTitle('aaa')).not.toBeInTheDocument();
        expect(screen.getByTitle('Beta Corp')).toBeInTheDocument();
    });

    it('fecha de la cifra y registro se muestran; sin fecha no se inventa', async () => {
        render(await table([
            mover('CON', { date: '2026-11-28', registered_at: '2026-11-28T15:30:00Z' }),
            mover('SIN', { date: null, registered_at: null }),
        ]));
        expect(screen.getByText(/del 28 nov 2026/)).toBeInTheDocument();
        expect(screen.getByText(/Registro: /)).toBeInTheDocument();
        // La fila SIN no tiene bloque de fecha.
        expect(screen.getAllByText(/del 28 nov 2026/)).toHaveLength(1);
    });

    it('divisa inválida: precio como número plano, nunca con $ inventado', async () => {
        const { container } = render(await table([mover('RARA', { currency: 'no-es-iso' })]));
        expect(container.textContent).not.toContain('US$');
    });

    it('precio null con divisa no declarada: N/D con motivo, sin NaN, undefined ni símbolo vacío', async () => {
        const { container } = render(await table([
            mover('SINDIV', { currency: null, price: null, price_note: 'divisa no declarada', change_pct: 2 }),
            mover('OK', { currency: 'USD', price: 10 }),
        ]));
        const row = screen.getByRole('row', { name: /SINDIV/ });
        expect(row).toHaveTextContent('N/D');
        expect(row).toHaveTextContent('divisa no declarada');
        expect(container.textContent).not.toMatch(/NaN|undefined|null/);
        expect(screen.getByRole('row', { name: /^OK/ })).not.toHaveTextContent('divisa no declarada');
    });

    it('cifras imposibles: precio 0, caída < -100 % y volumen negativo son N/D, no datos', async () => {
        const { container } = render(await table([
            mover('ROTO', { price: 0, change_pct: -150, volume: -5 }),
        ], { showVolume: true }));
        expect(container.textContent).not.toContain('0,00');
        expect(container.textContent).not.toContain('-150');
        expect(screen.getAllByText('N/D').length).toBeGreaterThanOrEqual(3);
    });

    it('precio null sin nota: N/D sin inventar motivo', async () => {
        render(await table([mover('X', { currency: null, price: null })]));
        expect(screen.getByRole('row', { name: /^X/ })).not.toHaveTextContent('divisa no declarada');
    });
});
