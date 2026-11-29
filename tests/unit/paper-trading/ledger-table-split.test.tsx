import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { LedgerTable } from '@/components/paper-trading/LedgerTable';
import type { HistoryRow } from '@/components/paper-trading/submit';

const split = (patch: Partial<HistoryRow> = {}): HistoryRow => ({
    clientOrderId: 'split-0001', kind: 'split', symbol: 'SAN', name: 'SAN', side: 'buy', openClose: 'open',
    quantity: 2, status: 'filled', fillPrice: null, currency: 'EUR', fee: 0, splitNew: 2, splitOld: 1,
    executedAt: Date.UTC(2026, 0, 1), rejectReason: null, createdAt: 1, simulated: true, ...patch,
});
const view = (locale: 'es' | 'en', rows: HistoryRow[]) => render(<LocaleProvider locale={locale}><LedgerTable entries={rows} /></LocaleProvider>);

describe('LedgerTable split rows', () => {
    it('muestra razón, sin precio y sin etiqueta de compra, en español', () => {
        view('es', [split()]);
        expect(screen.getByText('SAN')).toBeTruthy();
        expect(screen.getByText('split 2:1 (sin movimiento de efectivo)')).toBeTruthy();
        expect(screen.queryByText('Compra')).toBeNull();
        expect(screen.getByText('N/D')).toBeTruthy();
    });
    it('en inglés usa el texto en inglés', () => {
        view('en', [split({ splitNew: 1, splitOld: 10, quantity: 1 })]);
        expect(screen.getByText('split 1:10 (no cash movement)')).toBeTruthy();
        expect(screen.queryByText('Buy')).toBeNull();
    });
    it('una fila antigua sin splitOld no rompe la tabla', () => {
        view('en', [split({ splitOld: undefined })]);
        expect(screen.getByText('split 2:? (no cash movement)')).toBeTruthy();
    });
});
