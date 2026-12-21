import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { LiveMarketsPanel } from '@/components/markets/LiveMarketsPanel';
import { LocaleProvider } from '@/lib/i18n/client';
import {
    LIVE_QUOTE_GROUPS,
    ecbReferenceQuote,
    type LiveMarketsResult,
    type LiveQuote,
} from '@/lib/market/live-quotes';

const read = vi.hoisted(() => vi.fn<() => Promise<LiveMarketsResult>>());
vi.mock('@/lib/actions/live-quotes.actions', () => ({ getLiveMarketGroup: read }));

const now = Date.parse('2026-12-15T12:00:00Z');
const fxSpecs = LIVE_QUOTE_GROUPS.find((g) => g.key === 'divisa')!.specs;
const indexSpec = LIVE_QUOTE_GROUPS.find((g) => g.key === 'indice')!.specs[0];

function snapshot(eurUsd: LiveQuote | null): LiveMarketsResult {
    return {
        fetchedAt: now,
        groups: [
            {
                key: 'indice',
                quotes: [{
                    ...indexSpec, price: 6000, change: null, changePercent: null,
                    currency: null, timestamp: now / 1000 - 60, session: 'regular',
                    exchangeName: null, instrumentType: null,
                }],
            },
            { key: 'divisa', quotes: fxSpecs.map((spec) => (spec.symbol === 'EURUSD=X' ? eurUsd : null)) },
        ],
    };
}

beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(now);
    read.mockReset();
});
afterEach(() => {
    cleanup();
    vi.useRealTimers();
});

describe('EUR/USD fuente única BCE en Divisas', () => {
    it('el texto en lenguaje llano usa la cifra BCE de la fila, con fecha y fuente', () => {
        const eurUsd = ecbReferenceQuote(fxSpecs[0], { value: 1.0733, date: '2026-12-15' });
        render(
            <LocaleProvider locale="es">
                <LiveMarketsPanel initial={snapshot(eurUsd)} />
            </LocaleProvider>,
        );
        fireEvent.mouseDown(screen.getByRole('tab', { name: 'Divisas' }));
        const panel = screen.getByRole('tabpanel');
        // Anclajes vigentes: la fila declara fuente (tipos BCE), fecha de la
        // referencia y cifra. La frase «1 euro vale…» se retiró del copy.
        expect(panel).toHaveTextContent('Frankfurter · tipos BCE');
        expect(panel).toHaveTextContent('15/12/2026');
        expect(panel).toHaveTextContent('1,0733 USD');
        expect(panel).not.toHaveTextContent('1,1734');
    });

    it('sin referencia BCE no se pinta ninguna cifra de ejemplo', async () => {
        read.mockRejectedValue(new Error('live_quotes_unavailable'));
        render(
            <LocaleProvider locale="es">
                <LiveMarketsPanel initial={snapshot(null)} />
            </LocaleProvider>,
        );
        await act(async () => { fireEvent.mouseDown(screen.getByRole('tab', { name: 'Divisas' })); });
        const panel = screen.getByRole('tabpanel');
        expect(read).toHaveBeenCalledWith('divisa', true);
        expect(panel).toHaveTextContent('No hay datos disponibles ahora');
        // Sin BCE la fila declara la ausencia (N/D), nunca una cifra de
        // ejemplo ni una frase que la disimule.
        expect(panel).toHaveTextContent('N/D');
        expect(panel).not.toHaveTextContent(/1,0733|1,1734/);
        expect(panel).not.toHaveTextContent(/1 euro vale \d/);
    });

    it('ecbReferenceQuote rechaza otra divisa, cifra inválida y fecha imposible', () => {
        expect(ecbReferenceQuote(fxSpecs[1], { value: 0.85, date: '2026-12-15' })).toBeNull();
        expect(ecbReferenceQuote(fxSpecs[0], { value: 0, date: '2026-12-15' })).toBeNull();
        expect(ecbReferenceQuote(fxSpecs[0], { value: 1.0733, date: '2026-02-30' })).toBeNull();
        expect(ecbReferenceQuote(fxSpecs[0], null)).toBeNull();
    });
});
