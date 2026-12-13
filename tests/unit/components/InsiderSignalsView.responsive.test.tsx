import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn(), replace: vi.fn() }) }));
vi.mock('@/lib/actions/insider.actions', () => ({ loadMoreInsiderFilings: vi.fn() }));
vi.mock('@/components/search/TickerSearchInput', () => ({ TickerSearchInput: () => null }));

import InsiderSignalsView from '@/components/insider/InsiderSignalsView';
import type { InsiderFilingsResult, InsiderSignalsResult } from '@/lib/actions/insider.actions';

// Una sola vista (Nicolás, 2026-12-13): las señales viven en la misma lista
// que los filings (insignia sobre su filing); sin filing cargado, una fila
// por señal. Nunca dos árboles ni dos listas con las mismas operaciones.
const result = (): InsiderSignalsResult =>
    ({
        ticker: 'ASTS', status: 'ok', filings_scanned: 10, filings_parsed: 10, filings_failed: 0, buy_count: 2,
        signals: [
            { signal: 'cluster_buy', insiders: ['A', 'B'], ticker: 'ASTS', window_start: '2026-09-01', total_value: 500000, detail: 'Dos insiders', form: '4/A', multi_reporter: true, source_url: 'https://sec.gov/f1' },
            { signal: 'big_buy', insider: 'Jane', role: 'Officer', officer_title: 'CEO', date: '2026-10-01', value: 2_000_000, detail: 'Compra grande', form: '4', source_url: 'http://insecure' },
        ],
        provenance: { fetched_at: '2026-10-02T10:00:00Z' },
    }) as unknown as InsiderSignalsResult;

const filings = (): InsiderFilingsResult => ({ ticker: 'ASTS', status: 'ok', count: 0, total: 0, filings: [] }) as InsiderFilingsResult;

describe('InsiderSignalsView responsiva (una fila por señal)', () => {
    it('una señal = una fila (sin árbol duplicado móvil/escritorio ni tabla aparte)', () => {
        render(<InsiderSignalsView initialTicker="ASTS" initialResult={result()} initialFilings={filings()} />);
        expect(screen.queryAllByRole('article')).toHaveLength(0);
        expect(screen.queryByRole('table')).not.toBeInTheDocument();
        expect(screen.getAllByRole('listitem')).toHaveLength(2);
        // Cada detalle aparece UNA vez.
        expect(screen.getAllByText('Compra grande')).toHaveLength(1);
    });

    it('la fila única conserva badge, importe y enlace SEC', () => {
        render(<InsiderSignalsView initialTicker="ASTS" initialResult={result()} initialFilings={filings()} />);
        const rows = screen.getAllByRole('listitem');
        expect(within(rows[0]).getByText(/500\.000\sUS\$/)).toBeInTheDocument();
        expect(within(rows[0]).getByRole('link', { name: /Ver filing SEC/ })).toHaveAttribute('href', 'https://sec.gov/f1');
        // http:// no se enlaza.
        expect(within(rows[1]).queryByRole('link')).not.toBeInTheDocument();
    });

    it('el orden DOM de la fila coincide con el orden visual (WCAG 1.3.2)', () => {
        render(<InsiderSignalsView initialTicker="ASTS" initialResult={result()} initialFilings={filings()} />);
        const row = screen.getAllByRole('listitem')[1];
        const text = row.textContent ?? '';
        // Señal, fecha, insider, importe, detalle: misma secuencia en DOM y visual.
        expect(text.indexOf('Gran compra')).toBeLessThan(text.indexOf('Jane'));
        expect(text.indexOf('Jane')).toBeLessThan(text.indexOf('Compra grande'));
        expect(row.className).not.toMatch(/\border-\d/);
    });
});
