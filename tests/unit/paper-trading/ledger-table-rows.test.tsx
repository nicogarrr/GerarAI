import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { LedgerTable } from '@/components/paper-trading/LedgerTable';
import type { HistoryRow } from '@/components/paper-trading/submit';

const row = (patch: Partial<HistoryRow> = {}): HistoryRow => ({
    clientOrderId: 'ord-1', kind: 'accion', symbol: 'SAN', name: 'Sanofi', side: 'buy', openClose: 'open',
    quantity: 2, status: 'filled', fillPrice: 10, currency: 'EUR', fee: 0,
    executedAt: Date.UTC(2026, 0, 2), rejectReason: null, createdAt: Date.UTC(2026, 0, 1), simulated: true, ...patch,
});
const view = (locale: 'es' | 'en', rows: HistoryRow[]) => render(<LocaleProvider locale={locale}><LedgerTable entries={rows} /></LocaleProvider>);

describe('LedgerTable: filas más allá del split', () => {
    it('sin operaciones declara el estado vacío', () => {
        view('es', []);
        expect(screen.getByText('Sin operaciones registradas')).toBeTruthy();
        expect(screen.getByText('Usa el formulario de arriba para registrar tu primera operación simulada.')).toBeTruthy();
    });

    it('cambio de divisa: nombre del par, tipo con decimales y precio N/D solo para el tipo', () => {
        view('es', [row({ kind: 'fx', symbol: '', name: 'EUR→USD', quantity: 500, fillPrice: 1.08 })]);
        expect(screen.getByText('EUR→USD')).toBeTruthy();
        expect(screen.getByText(/cambio a 1,08/)).toBeTruthy();
    });

    it('rechazada: precio N/D, motivo visible y sin comisión aunque la hubiera', () => {
        view('es', [row({ status: 'rejected', fillPrice: null, executedAt: null, fee: 2, rejectReason: 'Saldo EUR insuficiente: la compra cuesta 100 € y hay 10 €.' })]);
        expect(screen.getByText(/Saldo EUR insuficiente: la compra cuesta 100 € y hay 10 €\./)).toBeTruthy();
        expect(screen.getByText('N/D')).toBeTruthy();
        expect(screen.queryByText(/comisión/)).toBeNull();
    });

    it('compra de opción para abrir: (abrir) junto al lado', () => {
        view('es', [row({ kind: 'opcion', symbol: 'O:SAN 2026-06-18 C 10', side: 'buy', openClose: 'open' })]);
        expect(screen.getByText(/Compra \(abrir\)/)).toBeTruthy();
    });

    it('venta de opción para cerrar con comisión: lado, (cerrar) y parte de comisión', () => {
        view('es', [row({ kind: 'opcion', symbol: 'O:SAN 2026-06-18 C 10', side: 'sell', openClose: 'close', fee: 1.5, fillPrice: 2 })]);
        expect(screen.getByText(/Venta \(cerrar\)/)).toBeTruthy();
        expect(screen.getByText(/comisión/)).toBeTruthy();
    });

    it('una rechazada (executedAt null) se ordena por su fecha de alta, no cae al fondo', () => {
        view('es', [
            row({ clientOrderId: 'old', symbol: 'OLD', executedAt: Date.UTC(2026, 0, 1), createdAt: Date.UTC(2026, 0, 1) }),
            row({ clientOrderId: 'mid', symbol: 'MID', status: 'rejected', fillPrice: null, executedAt: null, createdAt: Date.UTC(2026, 2, 1), rejectReason: 'motivo' }),
            row({ clientOrderId: 'new', symbol: 'NEW', executedAt: Date.UTC(2026, 5, 2), createdAt: Date.UTC(2026, 5, 2) }),
        ]);
        const rows = document.querySelectorAll('tbody tr');
        expect(rows[0].textContent).toContain('NEW');
        expect(rows[1].textContent).toContain('MID');
        expect(rows[2].textContent).toContain('OLD');
    });

    it('fila split antigua sin splitNew usa la cantidad como razón', () => {
        view('es', [row({ kind: 'split', splitNew: undefined, splitOld: 1, quantity: 4 })]);
        expect(screen.getAllByText(/4:1/).length).toBeGreaterThan(0);
    });

    it('split sin splitNew: la razón va también en la celda de cantidad, no solo en el subtítulo', () => {
        view('es', [row({ kind: 'split', splitNew: undefined, splitOld: 1, quantity: 4 })]);
        const tr = screen.getByText('SAN').closest('tr')!;
        const cells = tr.querySelectorAll('td');
        expect(cells[2].textContent).toContain('4:1');
    });

    it('un split nunca muestra precio aunque traiga uno: N/D con tono atenuado', () => {
        view('es', [row({ kind: 'split', splitNew: 2, splitOld: 1, fillPrice: 10 })]);
        const tr = screen.getByText('SAN').closest('tr')!;
        const price = tr.querySelectorAll('td')[3];
        expect(price.textContent).toContain('N/D');
        expect(price.querySelector('.text-gray-500')!.textContent).toBe('N/D');
    });

    it('fila ejecutada sin precio de fill: N/D atenuado, nunca un precio inventado', () => {
        view('es', [row({ status: 'filled', fillPrice: null })]);
        const tr = screen.getByText('SAN').closest('tr')!;
        const price = tr.querySelectorAll('td')[3];
        expect(price.textContent).toContain('N/D');
        expect(price.querySelector('.text-gray-500')!.textContent).toBe('N/D');
    });

    it('fx: la celda de precio muestra el importe cambiado, no el tipo de cambio', () => {
        view('es', [row({ kind: 'fx', symbol: '', name: 'EUR→USD', quantity: 500, fillPrice: 1.08 })]);
        const tr = screen.getByText('EUR→USD').closest('tr')!;
        const price = tr.querySelectorAll('td')[3];
        expect(price.textContent).toContain('500');
        expect(price.textContent).not.toContain('1,08');
    });

    it('rechazada con precio en la fila: N/D, nunca el precio de una orden que no se ejecutó', () => {
        view('es', [row({ status: 'rejected', fillPrice: 10, executedAt: null, rejectReason: 'motivo' })]);
        const tr = screen.getByText('SAN').closest('tr')!;
        const price = tr.querySelectorAll('td')[3];
        expect(price.textContent).toContain('N/D');
        expect(price.textContent).not.toContain('10');
    });

    it('split sin splitOld: la celda de cantidad declara la razón desconocida (N:?), no inventa N:1', () => {
        view('es', [row({ kind: 'split', splitNew: 2, splitOld: undefined, quantity: 2 })]);
        const tr = screen.getByText('SAN').closest('tr')!;
        expect(tr.querySelectorAll('td')[2].textContent).toContain('2:?');
    });

    it('split sin splitNew: el subtítulo declara la razón con la cantidad (split 4:1)', () => {
        view('es', [row({ kind: 'split', splitNew: undefined, splitOld: 1, quantity: 4 })]);
        expect(screen.getByText('split 4:1 (sin movimiento de efectivo)')).toBeTruthy();
    });

    it('compra de opción: precio por acción y prima total x100 (0,50 x 100 x 2 = 100)', () => {
        view('es', [row({ kind: 'opcion', symbol: 'O:ASTS:2026-12-18:call:10:100', quantity: 2, fillPrice: 0.5, currency: 'USD' })]);
        expect(screen.getByText(/Prima por acción · total .*100,00.* \(×100\)/)).toBeTruthy();
    });

    it('compra de acción: sin leyenda de prima', () => {
        view('es', [row()]);
        expect(screen.queryByText(/Prima por acción/)).toBeNull();
    });
});
