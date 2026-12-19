import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/market/extended-quotes-fetch', () => ({
    fetchExtendedQuotes: vi.fn(),
}));

import { fetchExtendedQuotes } from '@/lib/market/extended-quotes-fetch';
import { resetBatchedSymbolsForTests } from '@/lib/cache/batch-symbols';
import { requestCache } from '@/lib/cache/requestCache';
import ExtendedHoursLine from '@/components/common/ExtendedHoursLine';

const mocked = vi.mocked(fetchExtendedQuotes);

// 21-sep-2026 10:13 ET: post-cierre contra el cierre regular del mismo
// día (101,10 -> +0,40 %); la base viaja fechada y reconcilia.
const POST_QUOTE = {
    symbol: 'ASTS', ticker: 'ASTS', listing_symbol: 'ASTS', price: 101.5, currency: 'USD',
    change: 0.4, change_percent: 0.4,
    price_session: 'post', session: 'post', source: 'yahoo', status: 'ok',
    timestamp: 1_790_000_000, trading_date: '2026-09-21',
    regular_close: 101.1, regular_close_date: '2026-09-21',
    regular_close_timestamp: 1_789_990_000,
} as const;

beforeEach(() => {
    requestCache.clear();
    // El planificador de lotes es estado de módulo: un temporizador vivo de
    // un test (p. ej. el falso del sondeo) dejaría su ventana «abierta» para
    // siempre y los montajes siguientes nunca llegarían a pedir el dato.
    resetBatchedSymbolsForTests();
});

describe('ExtendedHoursLine: deduplicación de lecturas por símbolo', () => {
    it('dos instancias montadas a la vez (tarjetas + tabla) hacen UNA sola lectura', async () => {
        mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(keys.map((k) => [k, POST_QUOTE])) as never);
        render(
            <>
                <ExtendedHoursLine symbol="ASTS" currency="USD" />
                <ExtendedHoursLine symbol="ASTS" currency="USD" />
            </>,
        );
        await waitFor(() => expect(screen.getAllByText(/Post-cierre/).length).toBe(2));
        expect(mocked).toHaveBeenCalledTimes(1);
    });

    it('símbolos distintos viajan en la MISMA llamada batch como claves separadas', async () => {
        // 31-oct-2026: antes cada símbolo era una invocación serverless (12
        // filas = 12 POSTs medidos en prod). Ahora una ventana = UNA llamada
        // con todas las claves; la protección es que cada fila pide su clave.
        mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(keys.map((k) => [k, null])) as never);
        render(
            <>
                <ExtendedHoursLine symbol="ASTS" currency="USD" />
                <ExtendedHoursLine symbol="AAPL" currency="USD" />
            </>,
        );
        await waitFor(() => expect(mocked).toHaveBeenCalledTimes(1));
        expect(mocked).toHaveBeenCalledWith(['ASTS', 'AAPL']);
    });

    it('un remontaje dentro del TTL no repite la lectura', async () => {
        mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(keys.map((k) => [k, POST_QUOTE])) as never);
        const first = render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
        await waitFor(() => expect(screen.getByText(/Post-cierre/)).toBeInTheDocument());
        first.unmount();
        render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
        await waitFor(() => expect(screen.getByText(/Post-cierre/)).toBeInTheDocument());
        expect(mocked).toHaveBeenCalledTimes(1);
    });

    it('una lectura fallida no queda fijada: el siguiente montaje reintenta', async () => {
        mocked.mockRejectedValueOnce(new Error('red'));
        const first = render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
        await waitFor(() => expect(mocked).toHaveBeenCalledTimes(1));
        first.unmount();
        mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(keys.map((k) => [k, POST_QUOTE])) as never);
        render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
        await waitFor(() => expect(screen.getByText(/Post-cierre/)).toBeInTheDocument());
        expect(mocked).toHaveBeenCalledTimes(2);
    });
});


describe('ExtendedHoursLine: sondeo al ritmo de la cabecera', () => {
    it('refresca la foto extendida cada 30 s con la pestaña visible', async () => {
        vi.useFakeTimers();
        // Reloj fijado en el instante de la foto (timestamp de POST_QUOTE):
        // el TTL de requestCache y el sondeo cuentan desde ahí, no desde la
        // hora real en que corra la suite.
        vi.setSystemTime(POST_QUOTE.timestamp * 1000);
        Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
        try {
            let price = 101.5;
            mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(
                keys.map((k) => [k, { ...POST_QUOTE, price }]),
            ) as never);
            render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
            // La lectura viaja por la ventana de lote de batchedSymbol
            // (60 ms): sin avanzar ese tramo la foto aún no ha llegado.
            await act(async () => { await vi.advanceTimersByTimeAsync(60); });
            expect(screen.getByText(/101,50/)).toBeInTheDocument();
            expect(mocked).toHaveBeenCalledTimes(1);
            price = 102.5;
            // Un ms antes de los 30 s del sondeo no hay segunda lectura.
            await act(async () => { await vi.advanceTimersByTimeAsync(29_939); });
            expect(mocked).toHaveBeenCalledTimes(1);
            expect(screen.getByText(/101,50/)).toBeInTheDocument();
            // Sondeo a los 30 s + ventana de lote de 60 ms: segunda foto.
            await act(async () => { await vi.advanceTimersByTimeAsync(61); });
            expect(mocked).toHaveBeenCalledTimes(2);
            expect(screen.getByText(/102,50/)).toBeInTheDocument();
        } finally {
            vi.useRealTimers();
        }
    });
});

describe('ExtendedHoursLine: base del % fechada y reconciliada', () => {
    it('pinta el % con la fecha del cierre base en es-ES', async () => {
        mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(keys.map((k) => [k, POST_QUOTE])) as never);
        render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
        await waitFor(() => expect(screen.getByText(/Post-cierre/)).toBeInTheDocument());
        expect(screen.getByText(/21 sept 2026/)).toBeInTheDocument();
    });

    it('oculta el % si la base es de otra sesión (premercado contra cierre viejo)', async () => {
        const staleBase = { ...POST_QUOTE, regular_close_date: '2026-09-18' };
        mocked.mockImplementation(async (keys: string[]) => Object.fromEntries(keys.map((k) => [k, staleBase])) as never);
        render(<ExtendedHoursLine symbol="ASTS" currency="USD" />);
        await waitFor(() => expect(screen.getByText(/Post-cierre/)).toBeInTheDocument());
        expect(screen.queryByText(/0,40/)).not.toBeInTheDocument();
    });
});
