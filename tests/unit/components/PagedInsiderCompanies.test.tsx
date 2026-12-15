import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { dedupeInsiderCompanies, PagedInsiderCompanies } from '@/components/insider/PagedInsiderCompanies';
import type { InsiderOperationsCompany, InsiderOperationsSide } from '@/lib/actions/insider.actions';

// El paginador separa «Página x de y» en su propio span (NBSP/huérfanos 390px):
// hay que casar por textContent normalizado, no por texto plano.
const byTextContent = (text: string) => (_: string, el?: Element | null) =>
    (el?.textContent ?? '').replace(/\s+/g, ' ').trim() === text;

const none: InsiderOperationsSide = {
    trades: 0, shares: 0, value: 0, avg_price: null, shares_without_value: 0, rows_without_value: 0,
} as InsiderOperationsSide;

const company = (ticker: string): InsiderOperationsCompany => ({
    ticker,
    company: `${ticker} Inc`,
    origin: 'cartera',
    period: { from: '2026-01-05', to: '2026-10-01' },
    filings: 1,
    amended_filings: 0,
    totals: { buy: none, sell: none },
    insiders: [],
    excluded_codes: 0,
    excluded_derivative: 0,
    rows_without_date: 0,
} as unknown as InsiderOperationsCompany);

const companies = (n: number) => Array.from({ length: n }, (_, i) => company(`T${String(i + 1).padStart(2, '0')}`));

describe('PagedInsiderCompanies', () => {
    it('pagina la lista de empresas (10 por página, arriba y abajo)', () => {
        render(<PagedInsiderCompanies companies={companies(25)} />);
        expect(screen.getByText('T10')).toBeInTheDocument();
        expect(screen.queryByText('T11')).not.toBeInTheDocument();
        expect(screen.getAllByRole('navigation', { name: 'Paginación de empresas' })).toHaveLength(2);
        expect(screen.getAllByText(byTextContent('Página 1 de 3 · 25 empresas'))).toHaveLength(2);
        fireEvent.click(screen.getAllByRole('button', { name: 'Siguiente' })[0]);
        expect(screen.getByText('T11')).toBeInTheDocument();
        expect(screen.queryByText('T10')).not.toBeInTheDocument();
    });
    it('REPX duplicado (cartera + watchlist) pinta una sola tarjeta fusionada', () => {
        const repx = (origin: 'cartera' | 'watchlist', filings: number) => ({ ...company('REPX'), origin, filings });
        const merged = dedupeInsiderCompanies([repx('watchlist', 2), company('AAPL'), repx('cartera', 3)]);
        expect(merged.map((c) => c.ticker)).toEqual(['REPX', 'AAPL']);
        expect(merged[0]).toMatchObject({ origin: 'cartera', filings: 5 });
        render(<PagedInsiderCompanies companies={[repx('watchlist', 2), repx('cartera', 3)]} />);
        expect(screen.getAllByText('REPX')).toHaveLength(1);
    });
    it('REPX duplicado exacto no se suma dos veces', () => {
        const repx = (origin: 'cartera' | 'watchlist') => ({ ...company('REPX'), origin, filings: 2 });
        const merged = dedupeInsiderCompanies([repx('watchlist'), repx('cartera')]);
        expect(merged).toHaveLength(1);
        expect(merged[0]).toMatchObject({ origin: 'cartera', filings: 2 });
    });
    it('duplicado exacto con insiders en otro orden no se suma dos veces', () => {
        const side = { ...none, trades: 1, shares: 10, value: 100, avg_price: 10 };
        const row = (insider: string) => ({
            insider, role: 'Officer', officer_title: 'CEO', buy: side, sell: none, last_tx: '2026-09-01',
        });
        const base = { ...company('REPX'), filings: 2, insiders: [row('Doe John'), row('Roe Jane')] };
        const reordered = { ...base, origin: 'watchlist' as const, insiders: [row('Roe Jane'), row('Doe John')] };
        const merged = dedupeInsiderCompanies([base as never, reordered as never]);
        expect(merged).toHaveLength(1);
        expect(merged[0].filings).toBe(2);
        expect(merged[0].insiders).toHaveLength(2);
    });
    it('empresa única: fila de insider exacta repetida se pinta una vez y la misma persona visible se fusiona', () => {
        const side = { ...none, trades: 1, shares: 10, value: 100, avg_price: 10 };
        const row = {
            insider: 'DOE JOHN', role: 'Officer', officer_title: 'CEO', buy: side, sell: none, last_tx: '2026-09-01',
        };
        // Misma persona/cargo visible con role ausente: no es otra fila.
        const twin = { ...row, insider: 'Doe John', role: null, buy: { ...side, shares: 5, value: 50 } };
        const merged = dedupeInsiderCompanies([{ ...company('REPX'), insiders: [row, { ...row }, twin] } as never]);
        expect(merged[0].insiders).toHaveLength(1);
        expect(merged[0].insiders[0].buy).toMatchObject({ trades: 2, shares: 15, value: 150 });
    });
    it('sin más de una página no pinta paginador', () => {
        render(<PagedInsiderCompanies companies={companies(3)} />);
        expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
        expect(screen.getByText('T03')).toBeInTheDocument();
    });
});
