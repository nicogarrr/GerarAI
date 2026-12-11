import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { getDcaBacktest } = vi.hoisted(() => ({ getDcaBacktest: vi.fn() }));
vi.mock('@/lib/actions/dca-signals.actions', () => ({ getDcaBacktest }));
vi.mock('@/components/watchlist/DcaHitRatesCard', () => ({ default: () => null }));

import DcaBacktestPanel from '@/components/proPicks/DcaBacktestPanel';

describe('DcaBacktestPanel aportación base', () => {
    beforeEach(() => getDcaBacktest.mockReset().mockResolvedValue({ data: null, error: null }));

    it('explains why execution is unavailable without dispatching the action', () => {
        render(<DcaBacktestPanel unavailable unavailableNote="Hay que recargar la página." />);
        const run = screen.getByRole('button', { name: /ejecutar/i });
        expect(run).toBeDisabled();
        expect(run).toHaveAccessibleDescription('Hay que recargar la página.');
        fireEvent.submit(run.closest('form')!);
        expect(getDcaBacktest).not.toHaveBeenCalled();
    });

    it('acepta la coma es-ES y envía el número correcto', async () => {
        render(<DcaBacktestPanel />);
        const input = screen.getByLabelText(/aportación base/i);
        fireEvent.change(input, { target: { value: '50,5' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        await waitFor(() => expect(getDcaBacktest).toHaveBeenCalledTimes(1));
        expect(getDcaBacktest.mock.calls[0][0].base).toBe(50.5);
    });

    it('entrada inválida: aviso visible y NUNCA reinterpreta a 100 en silencio', async () => {
        render(<DcaBacktestPanel />);
        const input = screen.getByLabelText(/aportación base/i);
        fireEvent.change(input, { target: { value: 'abc' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        expect(await screen.findByRole('alert')).toHaveTextContent('Introduce una aportación base mayor que 0.');
        expect(getDcaBacktest).not.toHaveBeenCalled();
    });

    it('cero o negativo: aviso visible y no ejecuta', async () => {
        render(<DcaBacktestPanel />);
        const input = screen.getByLabelText(/aportación base/i);
        fireEvent.change(input, { target: { value: '-50' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        expect(await screen.findByRole('alert')).toHaveTextContent('Introduce una aportación base mayor que 0.');
        expect(getDcaBacktest).not.toHaveBeenCalled();
    });

    it('formato ambiguo: explica la gramática esperada y no ejecuta', async () => {
        render(<DcaBacktestPanel />);
        const input = screen.getByLabelText(/aportación base/i);
        fireEvent.change(input, { target: { value: '1,234' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        expect(await screen.findByRole('alert')).toHaveTextContent(/Formato de número ambiguo/);
        expect(getDcaBacktest).not.toHaveBeenCalled();
    });

    it('corregir el valor limpia el aviso y ejecuta', async () => {
        render(<DcaBacktestPanel />);
        const input = screen.getByLabelText(/aportación base/i);
        fireEvent.change(input, { target: { value: 'abc' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        fireEvent.change(input, { target: { value: '250' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        await waitFor(() => expect(getDcaBacktest).toHaveBeenCalledTimes(1));
        expect(getDcaBacktest.mock.calls[0][0].base).toBe(250);
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
});

describe('DcaBacktestPanel rango de meses', () => {
    beforeEach(() => getDcaBacktest.mockReset().mockResolvedValue({ data: null, error: null }));

    it('inicio posterior al final: aviso visible y no ejecuta', async () => {
        render(<DcaBacktestPanel />);
        fireEvent.change(screen.getByLabelText(/desde \(mes\)/i), { target: { value: '2022-06' } });
        fireEvent.change(screen.getByLabelText(/hasta \(mes\)/i), { target: { value: '2020-01' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        expect(await screen.findByRole('alert')).toHaveTextContent('«Hasta» debe ser igual o posterior a «Desde».');
        expect(getDcaBacktest).not.toHaveBeenCalled();
    });

    it('mismo mes o rango corregido: ejecuta y limpia el aviso', async () => {
        render(<DcaBacktestPanel />);
        fireEvent.change(screen.getByLabelText(/desde \(mes\)/i), { target: { value: '2022-06' } });
        fireEvent.change(screen.getByLabelText(/hasta \(mes\)/i), { target: { value: '2020-01' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        expect(await screen.findByRole('alert')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText(/hasta \(mes\)/i), { target: { value: '2022-06' } });
        fireEvent.submit(screen.getByRole('button', { name: /ejecutar/i }).closest('form')!);
        await waitFor(() => expect(getDcaBacktest).toHaveBeenCalledTimes(1));
        expect(getDcaBacktest.mock.calls[0][0]).toMatchObject({ start: '2022-06', end: '2022-06' });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('«Hasta (mes)» trae el mes actual por defecto, nunca vacío', async () => {
        render(<DcaBacktestPanel />);
        const now = new Date();
        const expected = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
        expect((screen.getByLabelText(/hasta \(mes\)/i) as HTMLInputElement).value).toBe(expected);
    });
});

describe('DcaBacktestPanel timeout (a9-ux P1)', () => {
    it('45 s sin respuesta deja solo navegación completa y descarta el resultado tardío', async () => {
        vi.useFakeTimers();
        try {
            let resolve!: (result: unknown) => void;
            getDcaBacktest.mockReset().mockReturnValue(new Promise(r => { resolve = r; }));
            render(<DcaBacktestPanel />);
            const form = screen.getByRole('button', { name: /ejecutar/i }).closest('form')!;
            fireEvent.submit(form);
            await act(() => vi.advanceTimersByTimeAsync(44_999));
            expect(screen.getByRole('button', { name: /calculando/i })).toBeDisabled();
            await act(() => vi.advanceTimersByTimeAsync(1));
            expect(screen.getByRole('alert')).toHaveTextContent('El backtest DCA no respondió en 45 segundos.');
            expect(screen.getByRole('link', { name: 'Recargar la página' })).toHaveAttribute('href', '/propicks?tab=backtest');
            expect(screen.getByRole('button', { name: /ejecutar/i })).toBeDisabled();
            fireEvent.submit(form);
            await act(async () => resolve({ data: null, error: 'respuesta tardía' }));
            expect(getDcaBacktest).toHaveBeenCalledTimes(1);
            expect(screen.queryByText(/respuesta tardía/i)).not.toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });

    it('fallo de transporte liberado: permite una nueva ejecución', async () => {
        getDcaBacktest.mockReset().mockRejectedValueOnce(new Error('fallo de transporte')).mockResolvedValueOnce({ data: null, error: null });
        render(<DcaBacktestPanel />);
        const button = screen.getByRole('button', { name: /ejecutar/i });
        fireEvent.submit(button.closest('form')!);
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo completar el backtest DCA.');
        expect(button).toBeEnabled();
        fireEvent.submit(button.closest('form')!);
        await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
        expect(getDcaBacktest).toHaveBeenCalledTimes(2);
    });
});
